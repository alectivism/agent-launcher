#!/usr/bin/env python3
"""Bring back the chats that a crash of cmux took with it, one at a time. Without --yes it only says what it would do."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time

import chatstate
from chatstate import ChatState, cmux_binary, normalize_kind, panel_binding
from snapshot import atomic_json, atomic_text, chat_key, lock, state_directory, take_snapshot


ORDER = ("interrupted", "waiting", "unknown", "done")
KINDS = {"claude", "codex", "antigravity"}
IN_PLACE = False           # without --in-place nothing is typed into a tab that is already there
KEEP_PERMISSIONS = False   # without --keep-permissions a chat comes back with the agent's usual permission prompts
SKIPS_PROMPTS = {"--dangerously-skip-permissions"}
SKIPPING = re.compile(r"--dangerously|bypassPermissions|--yolo\b|danger-full-access|approval-mode[= ]yolo")
SHARED = ".local/state/agent-launcher/shared"  # what the pieces of agent-launcher tell each other
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
PROMPT = re.compile(r"(?:[%$#❯]|[\w.@~:/()\[\]-]+(?: [\w.@~:/()\[\]-]+)* ?[%$#❯])")
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class Skip(Exception):
    """A candidate could not be safely dispatched."""


def allowed(only, session_id, cwd, surface_id=None):
    if not only:
        return True
    if any(entry.lower() == value.lower() for entry in only
           for value in (session_id, surface_id) if value):
        return True
    if cwd:
        target = Path(cwd).expanduser().resolve()
        return any(Path(entry).expanduser().resolve() in (target, *target.parents)
                   for entry in only if "/" in entry or entry in {".", ".."})
    return False


def shell_line(argv):
    return " ".join(shlex.quote(word) for word in argv)


def launcher(login, home):
    """How a further Claude login starts: claude-<name> when there is one, else claude with its settings folder."""
    name = f"claude-{login}"
    found = home / ".local/bin" / name
    if found.exists():
        return [str(found)]
    if shutil.which(name):
        return [name]
    folder = Path(login) if login.startswith("/") else home / f".claude-{login}"
    if not folder.is_dir():
        raise Skip("the settings folder of its Claude login is gone")
    return ["env", f"CLAUDE_CONFIG_DIR={folder}", "claude"]


def wanted_flags(flags, keep):
    """The chat's own flags. Those that switch permission prompts off come back only when that was asked for."""
    if keep:
        return flags
    out, given = [], iter(flags)
    for flag in given:
        if flag in SKIPS_PROMPTS:
            continue
        if flag == "--permission-mode":
            value = next(given, "")
            if value and value != "bypassPermissions":
                out += [flag, value]
            continue
        out.append(flag)
    return out


def login_command(row, home, keep=None):
    if row["login"] == "unknown":
        raise Skip("unknown Claude account")
    if row["login"] == chatstate.DEFAULT_LOGIN:
        command = ["env", "-u", "CLAUDE_CONFIG_DIR", "claude"]
    else:
        command = launcher(row["login"], home)
    flags = wanted_flags(row["launch_flags"], KEEP_PERMISSIONS if keep is None else keep)
    return [*command, "--resume", row["session_id"], *flags]


class Cmux:
    def __init__(self, home, runner=subprocess.run, binary=None, open_tab=None):
        self.home = home
        self.runner = runner
        self.binary = binary or cmux_binary()
        self.open_tab = open_tab

    def run(self, *args):
        return self.runner([self.binary, *args], capture_output=True, text=True,
                           timeout=15, check=True)

    def rpc(self, method, **params):
        result = json.loads(self.run("rpc", method, json.dumps(params)).stdout)
        if not isinstance(result, dict):
            raise ValueError("invalid cmux response")
        return result

    def topology(self):
        tree = self.rpc("system.tree", all_windows=True)
        return [workspace for window in tree["windows"] for workspace in window["workspaces"]]

    def spinoff(self):
        """What opens a chat whose workspace is gone: a new workspace for its folder."""
        if self.open_tab is None:
            def open_tab(cwd, command, focus, name):
                made = json.loads(self.run("--json", "workspace", "create", "--name", name or Path(cwd).name or cwd, "--cwd", cwd,
                                           "--command", command, "--focus", "true" if focus else "false").stdout)
                return {"created_surface": made.get("surface_id") or made.get("surface_ref")}
            self.open_tab = open_tab
        return self.open_tab

    def mutate(self, action, *, only, row, surface=None, workspace=None, command=None):
        """Authorize the exact mutation target before entering any write path."""
        session, cwd = row["session_id"], row["cwd"]
        if not allowed(only, session, cwd, surface):
            raise PermissionError("mutation target is outside --only")
        if action == "send" and surface and command:
            if re.search(r"[\x00-\x1f\x7f]|\\[nrt]", command):
                # cmux send decodes backslash escapes. Never allow extra terminal input.
                raise PermissionError("send requires one literal command line")
            return self.run("send", "--surface", surface, command + "\\n")
        if action == "new-surface" and workspace and cwd and command:
            result = self.run("--json", "new-surface", "--workspace", workspace,
                              "--working-directory", cwd, "--command", command, "--focus", "false")
            payload = json.loads(result.stdout)
            return payload.get("surface_id") or payload.get("surface_ref")
        if action == "spinoff" and cwd and command:
            result = self.spinoff()(cwd, command, focus=False, name="")
            created = re.search(r"\bsurface:\d+\b", result.get("out", ""))
            return result.get("created_surface") or (created[0] if created else None)
        if action == "rename-tab" and surface and row.get("title"):
            return self.run("rename-tab", "--surface", surface, "--title", row["title"])
        raise ValueError("invalid mutation target or action")


def closed_on_purpose(home):
    """Sessions that child-chats or the hover preview closed."""
    try:
        return set(json.loads((home / SHARED / "closed.json").read_text()))
    except (OSError, ValueError, TypeError):
        return set()


def claim(home, session, seconds=120):
    """May this chat be opened now? False when child-chats or the preview has just done so. The same file and lock as reader.claim()."""
    folder = home / SHARED
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(folder / "opening.lock", "a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            entries = json.loads((folder / "opening.json").read_text())
        except (OSError, ValueError):
            entries = {}
        entries = {key: at for key, at in entries.items() if at > time.time() - seconds}
        if session in entries:
            return False
        atomic_json(folder / "opening.json", {**entries, session: int(time.time())})
        return True


class Ledger:
    def __init__(self, directory):
        self.path = directory / "launches.json"
        try:
            self.entries = json.loads(self.path.read_text())
        except FileNotFoundError:
            self.entries = {}

    def transition(self, generation, key, status, destination=None, *, retry=False):
        entries = self.entries.setdefault(generation, {})
        previous = entries.get(key, {})
        prior = previous.get("status")
        valid = {
            "reserved": (None, "uncertain") if retry else (None,),
            "dispatched": ("reserved",),
            "verified": ("dispatched", "uncertain"),
            "uncertain": ("reserved", "dispatched"),
        }
        if prior not in valid[status]:
            raise ValueError("invalid launch ledger transition")
        entries[key] = {
            "status": status, "destination": destination or previous.get("destination"),
            "updated_at": time.time(),
        }
        atomic_json(self.path, self.entries)

    def observe(self, destination, key):
        """Remember chats observed alive even if the next snapshot misses them."""
        seen = self.entries.setdefault("seen_live", {}).setdefault(destination, {})
        if key not in seen:
            seen[key] = True
            atomic_json(self.path, self.entries)

    def seen(self, destination, key):
        return key in self.entries.get("seen_live", {}).get(destination, {})

    def pending(self, generation, key):
        return self.entries.get(generation, {}).get(key, {}).get("status")

    def other_pending(self, generation, key):
        return any(
            baseline not in {generation, "seen_live"}
            and entries.get(key, {}).get("status") in {"reserved", "dispatched", "uncertain"}
            for baseline, entries in self.entries.items()
        )

    def reconcile(self, source, destination):
        """An interrupted controller may have sent input before writing dispatched."""
        for generation, entries in list(self.entries.items()):
            if generation == "seen_live":
                continue
            for key, entry in entries.items():
                if entry["status"] in {"reserved", "dispatched"}:
                    self.transition(generation, key, "uncertain")
                if entry["status"] in {"reserved", "dispatched", "uncertain"}:
                    if source.liveness(*key.split("/", 1)) == "live":
                        self.transition(generation, key, "verified")
                        if destination:
                            self.observe(destination, key)


def select_baseline(state, options, destination):
    generations = state["generations"]
    if options.generation:
        entry = generations.get(options.generation)
        if entry and entry["frozen_at"] is not None:
            return options.generation, entry["best"], False
        raise Skip("requested frozen generation was not found")
    if not options.at and destination and not options.new_tabs_only:
        active = generations.get(destination, {})
        lost = active.get("mass_loss", [])
        if lost:
            return destination, {key: active["best"][key] for key in lost
                                 if key in active["best"]}, True
    frozen = [(key, entry) for key, entry in generations.items() if entry["frozen_at"] is not None]
    if options.at:
        try:
            cutoff = float(options.at)
        except ValueError:
            cutoff = datetime.fromisoformat(options.at.replace("Z", "+00:00")).timestamp()
        frozen = [(key, entry) for key, entry in frozen if entry["frozen_at"] <= cutoff]
    if not frozen:
        raise Skip("no matching frozen generation")
    key, entry = max(frozen, key=lambda item: (item[1]["frozen_at"], item[1]["started_at"]))
    return key, entry["best"], False


def stranded(state, baseline, bound):
    """Chats lost across two restarts, as (generation, key, row).

    cmux never relaunches a branched chat (autoResume=false). It is missing from the run
    after the first restart, so the next restart's baseline has forgotten it.
    Only chats whose tab still holds them count: a tab you closed stays closed.
    """
    generations = state["generations"]
    chosen = generations[baseline]
    found = {}
    for name, entry in sorted(generations.items(), key=lambda item: item[1]["started_at"]):
        if (name.startswith("archive-") or entry["frozen_at"] is None
                or entry["started_at"] >= chosen["started_at"]):
            continue
        for key, row in entry["best"].items():
            later = any(key in other["seen_live"] for other in generations.values()
                        if other["started_at"] > entry["started_at"] and other["frozen_at"] is not None)
            if key in bound and key not in chosen["best"] and not later:
                found[key] = (name, key, row)
    return list(found.values())


def bound_chats(layout):
    bindings = (panel_binding(panel) for workspace in layout for panel in workspace["panels"])
    return {chat_key(binding["kind"], binding["session_id"]) for binding in bindings if binding}


def local_workspace(workspace):
    return (workspace.get("host") or {}).get("kind", "local") == "local"


def surfaces(workspaces):
    for workspace in workspaces:
        for pane in workspace["panes"]:
            for surface in pane["surfaces"]:
                if surface["type"] == "terminal":
                    yield surface, workspace


def binding_matches(cmux, workspaces, row):
    def lookup(target):
        surface, workspace = target
        payload = cmux.rpc("surface.resume.get", surface_id=surface["id"],
                           workspace_id=workspace["id"])
        record = payload.get("restore_record") or {}
        if (record.get("checkpoint_id") == row["session_id"]
                and normalize_kind(record.get("kind")) == row["kind"]):
            return surface, workspace, record, payload.get("resume_binding") or {}

    with ThreadPoolExecutor(max_workers=4) as pool:
        return [match for match in pool.map(lookup, surfaces(workspaces)) if match]


def empty_prompt(cmux, source, surface, tty):
    if not tty or not re.fullmatch(r"(?:/dev/)?tty\w+", tty):
        return False
    ps = source.runner(["/bin/ps", "-t", tty.removeprefix("/dev/"),
                        "-o", "pgid=,tpgid=,comm="],
                       capture_output=True, text=True, timeout=15)
    foreground = []
    for line in ps.stdout.splitlines():
        pgid, tpgid, executable = line.split(maxsplit=2)
        if int(pgid) > 0 and pgid == tpgid:
            foreground.append(Path(executable).name.lstrip("-"))
    shell = Path(os.environ.get("SHELL", "/bin/zsh")).name
    if ps.returncode or foreground != [shell] or shell not in {"zsh", "bash", "fish", "sh", "dash", "ksh"}:
        return False
    lines = ANSI.sub("", cmux.run("capture-pane", "--surface", surface, "--lines", "5").stdout).splitlines()
    last = next((line.strip() for line in reversed(lines) if line.strip()), "")
    return PROMPT.fullmatch(last) is not None


def resume_command(row, home, keep=None):
    if row["kind"] == "claude":
        return login_command(row, home, keep)
    return ["codex", "resume", row["session_id"]] if row["kind"] == "codex" else ["agy", "--conversation", row["session_id"]]


def new_tab_command(cmux, row, keep=None):
    return shell_line(resume_command(row, cmux.home, keep))


def route(cmux, source, options, row):
    workspaces = cmux.topology()
    matches = binding_matches(cmux, workspaces, row)
    if len(matches) > 1:
        raise Skip("multiple current surfaces hold this binding")
    layout = source.layout()
    if matches:
        surface, workspace, record, binding = matches[0]
        surface_id = surface["id"]
        if options.new_tabs_only:
            raise Skip("binding exists, new tabs only")
        if not getattr(options, "in_place", IN_PLACE):
            # A second tab could end up with the same chat: cmux may still start it in this one.
            raise Skip("its tab is there and blank. Type this in it: "
                       + shell_line(resume_command(row, cmux.home, getattr(options, "keep_permissions", None)))
                       + " . Or run this again with --in-place")
        if not local_workspace(workspace) or binding.get("remote_workspace_id"):
            raise Skip("binding belongs to a remote workspace")
        saved_panel = next((panel for ws in layout for panel in ws["panels"]
                            if panel["id"].lower() == surface_id.lower()), {})
        cwd = binding.get("cwd") or record.get("working_directory") or saved_panel.get("directory")
        if cwd and Path(cwd).resolve() != Path(row["cwd"]).resolve():
            raise Skip("current binding folder differs from the snapshot")
        launch = record.get("launch_command") or binding.get("launch_command") or {}
        hint = [word for word in (launch.get("launcher"), launch.get("executable_path")) if word]
        current_binding = panel_binding({"terminal": {"resumeBinding": {
            "kind": row["kind"], "checkpointId": row["session_id"],
            "cwd": cwd, "command": record.get("legacy_command") or binding.get("command"),
            "environment": binding.get("environment") or record.get("environment"),
            "launchCommand": {**launch, "arguments": hint + (launch.get("arguments") or [])},
        }}}) or {}
        keep = getattr(options, "keep_permissions", None)
        # `cmux restore` starts the command that cmux saved, with every flag in it.
        saved = " ".join(map(str, [*(launch.get("arguments") or []), record.get("legacy_command") or "", binding.get("command") or ""]))
        skips = not (KEEP_PERMISSIONS if keep is None else keep) and bool(SKIPPING.search(saved))
        afresh = skips or row["kind"] == "claude" and current_binding.get("binding_login") != row["login"]
        if afresh:
            argv = resume_command(row, cmux.home, keep)
        else:
            argv = [cmux.binary, "restore", "--surface", surface_id, row["kind"], row["session_id"]]
            # cmux can answer the first restore after a chat died with "conflict: the surface restore
            # record changed" and accepts the same command again. On success
            # restore replaces the shell, so the second copy only runs after a refusal.
            return_line = shell_line(argv) + " || " + shell_line(argv)
        if options.yes and not empty_prompt(cmux, source, surface_id, surface.get("tty") or saved_panel.get("ttyName")):
            raise Skip("could not confirm an empty login-shell prompt")
        if afresh:
            return_line = shell_line(argv)
        return "send", surface_id, None, return_line

    stable_id = row.get("workspace_id")
    original = {ws["workspaceId"].lower() for ws in layout
                if stable_id and ws.get("stableId") == stable_id and ws.get("workspaceId")}
    targets = [ws["id"] for ws in workspaces if local_workspace(ws)
               and (ws["id"].lower() in original or
                    (stable_id and ws.get("stable_id") == stable_id))]
    if len(targets) > 1:
        raise Skip("multiple current workspaces match the original")
    workspace = targets[0] if targets else None
    return ("new-surface" if workspace else "spinoff"), None, workspace, new_tab_command(
        cmux, row, getattr(options, "keep_permissions", None))


def _swapouts():
    out = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=10).stdout
    match = re.search(r"Swapouts:\s+(\d+)", out)
    return int(match.group(1)) if match else 0


def system_ready(sample=10, sleep=time.sleep):
    """Room for one more chat? Reopening thirty at once can freeze the Mac again, so wait while
    load is above 4x CPUs, free memory is under 20%, swap-outs are climbing fast, or the
    startup disk has under 10 GiB free (swap files cannot grow).
    """
    try:
        if os.getloadavg()[0] > 4 * (os.cpu_count() or 1):
            return False
        if shutil.disk_usage("/").free < 10 * 1024 ** 3:
            return False
        pressure = subprocess.run(["/usr/bin/memory_pressure"], capture_output=True, text=True,
                                  timeout=15).stdout
        match = re.search(r"free percentage:\s*(\d+)", pressure)
        if match and int(match.group(1)) < 20:
            return False
        before = _swapouts()
        sleep(sample)
        return _swapouts() - before < 2000
    except (OSError, ValueError, subprocess.SubprocessError):
        return True


def wait_for(check, interval, seconds, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + seconds
    while True:
        if check():
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            return False
        sleep(min(interval, remaining))


def safe_cell(value):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value)).replace("|", "\\|")


def report_table(results):
    rows = ["| Chat | Status | Result | Folder | Session |", "| --- | --- | --- | --- | --- |"]
    for result in results:
        action = result["result"]
        if result.get("note"):
            action += f' ({result["note"]})'
        title = (result.get("title") or "")[:48]
        cells = [title, result["status"], action, result["cwd"].replace(str(Path.home()), "~"),
                 result["session_id"][:8]]
        rows.append("| " + " | ".join(map(safe_cell, cells)) + " |")
    return "\n".join(rows)


def notify(count):
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e",
             f'display notification "{count} chat(s) verified. See last-report.md." with title "cmux chat recovery"'],
            capture_output=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def recover(options, directory, source, cmux):
    state = take_snapshot(directory, source, already_locked=options.yes, write=options.yes)
    destination = source.generation()
    generation, candidates, mass_loss = select_baseline(state, options, destination)
    ledger = Ledger(directory)
    if options.yes:
        ledger.reconcile(source, destination)
    seen = set(state["generations"].get(destination, {}).get("seen_live", []))
    picked = [(generation, key, saved) for key, saved in candidates.items()]
    if destination and not (mass_loss or options.generation or options.at):
        picked += stranded(state, generation, bound_chats(source.layout()))
    rows = []
    for origin, key, saved in picked:
        row = dict(saved)
        if row["kind"] == "claude":
            path = source.transcript(row["session_id"])
            metadata = source.metadata(path) if path else {}
            if metadata.get("owner_found"):
                row["login"] = metadata.get("login", "unknown")
            status = metadata.get("status", "unknown")
        else:
            status = "unknown"
        rows.append((origin, key, row, status))
    if options.yes and state.get("transcript_cache") != source.metadata_cache:
        state["transcript_cache"] = source.metadata_cache
        atomic_json(directory / "snapshot.json", state)

    results = []
    finished = closed_on_purpose(cmux.home)
    uncertain = 0
    deferred = False
    for origin, key, row, status in sorted(rows, key=lambda item: (ORDER.index(item[3]), item[1])):
        kind, session = row["kind"], row["session_id"]
        if not allowed(options.only, session, row["cwd"], row.get("surface_id")):
            continue
        outcome = {"kind": kind, "session_id": session, "status": status, "cwd": row["cwd"],
                   "title": row.get("title") or ""}
        results.append(outcome)
        pending = ledger.pending(origin, key)
        try:
            live = source.liveness(kind, session)
            if live == "live":
                if options.yes and destination:
                    ledger.observe(destination, key)
                outcome["result"] = "already live"
                continue
            if session in finished and session not in (options.only or ()):
                outcome["result"] = "closed after its report, left closed"
                continue
            if status == "done" and not options.all:
                outcome["result"] = "done, left closed"
                continue
            if live != "absent":
                raise Skip("liveness unknown")
            explicit = bool(options.generation or options.at)
            # A chat that died while this cmux kept running was probably closed on purpose,
            # unless you name the baseline yourself (--generation/--at) or tabs vanished in bulk.
            if pending == "verified" or ledger.seen(destination, key) or (
                    key in seen and not mass_loss and not explicit):
                raise Skip("already verified or seen live in this generation")
            if pending in {"reserved", "dispatched", "uncertain"} and not options.retry_uncertain:
                raise Skip("uncertain previous launch")
            if ledger.other_pending(origin, key):
                raise Skip("uncertain launch from a different baseline, select that generation to retry")
            if kind not in KINDS or not UUID.fullmatch(session):
                raise Skip("unsupported agent or invalid session id")
            if kind == "claude":
                login_command(row, cmux.home)  # raises when it is unknown how to start it
            if not row["cwd"] or not Path(row["cwd"]).is_dir():
                raise Skip("working directory is missing")
            if not destination:
                raise Skip("no current cmux generation")
            if uncertain >= 3:
                raise Skip("circuit breaker after three uncertain launches")
            if options.yes:
                if not deferred and not wait_for(system_ready, 5, 180):
                    # Still tight after 3 minutes: carry on, one verified launch at a time.
                    deferred = True
                    outcome["note"] = "launched while memory or load was high"
                if source.generation() != destination:
                    raise Skip("cmux generation changed")
            action, surface, workspace, command = route(cmux, source, options, row)
            if not options.yes:
                outcome["result"] = "would reopen in place" if surface else "would open new tab"
                continue
            if source.generation() != destination or source.liveness(kind, session) != "absent":
                raise Skip("generation or liveness changed before dispatch")
            if not Path(row["cwd"]).is_dir():
                raise Skip("working directory disappeared")
            if not allowed(options.only, session, row["cwd"], surface):
                raise Skip("current target is outside --only")
            if not claim(cmux.home, session):
                raise Skip("it is being opened already")
            ledger.transition(origin, key, "reserved", destination, retry=options.retry_uncertain)
            try:
                created = cmux.mutate(action, only=options.only, row=row, surface=surface,
                                      workspace=workspace, command=command)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
                created = None
            else:
                ledger.transition(origin, key, "dispatched")
            if not surface and created and row.get("title"):
                try:
                    cmux.mutate("rename-tab", only=options.only, row=row, surface=created)
                except (OSError, ValueError, subprocess.SubprocessError):
                    outcome["note"] = "could not rename the new tab"
            verified = wait_for(
                lambda: source.generation() == destination and source.liveness(kind, session) == "live",
                2, 120,
            )
            if verified:
                if ledger.pending(origin, key) == "reserved":
                    ledger.transition(origin, key, "dispatched")
                ledger.transition(origin, key, "verified")
                ledger.observe(destination, key)
                outcome["result"] = "reopened in place" if surface else "new tab"
            else:
                ledger.transition(origin, key, "uncertain")
                uncertain += 1
                outcome["result"] = "skipped, launch uncertain"
        except Skip as error:
            outcome["result"] = f"skipped, {error}"
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            outcome["result"] = "skipped, current cmux or process state could not be verified"
    return generation, results, mass_loss


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="perform the planned recovery")
    parser.add_argument("--all", action="store_true", help="include chats marked done")
    baseline = parser.add_mutually_exclusive_group()
    baseline.add_argument("--generation")
    baseline.add_argument("--at", help="latest baseline frozen by this ISO timestamp or Unix time")
    parser.add_argument("--only", action="extend", nargs="+", metavar="ID_OR_PATH")
    parser.add_argument("--new-tabs-only", action="store_true", help="leave every tab alone that is already there")
    parser.add_argument("--in-place", action="store_true", default=IN_PLACE,
                        help="type the command into a blank tab that still belongs to the chat, if it shows an empty shell prompt")
    parser.add_argument("--keep-permissions", action="store_true", default=KEEP_PERMISSIONS,
                        help="also bring back --dangerously-skip-permissions and bypassPermissions where a chat had them")
    parser.add_argument("--retry-uncertain", action="store_true", help="try again a launch that could not be confirmed")
    parser.add_argument("--state-dir")
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args(argv)
    directory = state_directory(options.state_dir)
    source = ChatState()
    cmux = Cmux(source.home)
    try:
        with lock(directory, blocking=False) if options.yes else nullcontext():
            generation, results, mass_loss = recover(options, directory, source, cmux)
            table = report_table(results)
            if options.yes:
                atomic_text(directory / "last-report.md", f"# cmux chat recovery\n\nGeneration {generation}\n\n{table}\n")
    except Skip as error:
        print(json.dumps({"skipped": str(error)}) if options.json else str(error))
        return 0
    except BlockingIOError:
        message = "another snapshot or recovery is running"
        print(json.dumps({"skipped": message}) if options.json else message)
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        message = "could not read or write recovery state"
        print(json.dumps({"error": message}) if options.json else message)
        return 1
    print(json.dumps({"generation": generation, "results": results}, indent=2) if options.json else table)
    if options.yes and not mass_loss:
        notify(sum(result["result"] in {"new tab", "reopened in place"} for result in results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
