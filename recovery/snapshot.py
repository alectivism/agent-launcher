#!/usr/bin/env python3
"""Keep generation-scoped recovery baselines using cmux's autosave and process records."""
import argparse
from contextlib import contextmanager, nullcontext
import fcntl
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

from chatstate import ChatState, panel_binding


def state_directory(override=None):
    value = override or os.environ.get("CHAT_RECOVERY_STATE_DIR")
    return Path(value).expanduser() if value else Path.home() / ".local/state/agent-launcher/recovery"


def ensure_state_directory(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise PermissionError("recovery state directory must be owned by the current user and have mode 0700")


@contextmanager
def lock(directory, blocking=True):
    """Serialize readers that may write state, including recovery dispatch."""
    directory = Path(directory)
    ensure_state_directory(directory)
    fd = os.open(directory / "recovery.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def atomic_json(path, payload):
    atomic_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def atomic_text(path, content):
    """Commit a private file with a durable rename in the destination directory."""
    path = Path(path)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_state(directory):
    try:
        return json.loads((Path(directory) / "snapshot.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"current": None, "generations": {}}


def chat_key(kind, session_id):
    return f"{kind}/{session_id}"


KEEP_LOST = 12 * 3600  # chats that vanished in bulk while cmux kept running are offered this long


def update_snapshot(state, generation, rows, live, surface_ids, now, healthy,
                    *, observed=True, empty_layout=False, clean_exits=()):
    """Update one generation from an observation, preserving all frozen generations."""
    generations = state["generations"]
    previous = state["current"]
    if previous != generation:
        if previous is not None:
            generations[previous]["frozen_at"] = now
        state["current"] = generation
    if generation is None:
        return

    current = generations.setdefault(generation, {
        "started_at": int(generation.split("-", 1)[1]),
        "frozen_at": None,
        "best": {},
        "seen_live": [],
        "mass_loss": [],
    })
    went_on = current["frozen_at"] is not None  # it is running, so the list was frozen while cmux could not be found
    current["frozen_at"] = None
    if not observed:
        return

    best = current["best"]
    by_key = {chat_key(row["kind"], row["session_id"]): row for row in rows}
    live_keys = {chat_key(kind, session_id) for kind, session_id in live}
    seen_live = set(current["seen_live"])
    missing = {
        key for key, row in best.items()
        if key not in by_key and row["surface_id"] not in surface_ids
    }
    # A single disappearance from a healthy layout can be an intentional tab
    # close. Preserve a baseline across a bulk disappearance with few survivors.
    # Each disappearance is judged without those already kept: they would make
    # every later close look like one of a bulk, and nothing would be forgotten.
    kept = missing & set(current.get("mass_loss", []))
    fresh = missing - kept
    mass_loss = {key for key in kept if now - best[key]["last_seen_alive"] < KEEP_LOST}
    if went_on and not empty_layout:
        mass_loss = set()  # cmux never went down, so what is gone was closed one by one, unseen
    elif fresh and (
        empty_layout or (len(fresh) > 1 and len(fresh) * 2 >= len(best) - len(kept))
    ):
        mass_loss |= fresh
    current["mass_loss"] = sorted(mass_loss)
    if healthy:
        for key in missing - mass_loss:
            del best[key]

    for key in clean_exits:
        if key not in live_keys:
            best.pop(key, None)

    for key, row in by_key.items():
        clean_exit = row.get("clean_exit")
        if key not in live_keys:
            if clean_exit:
                best.pop(key, None)
            continue
        seen_live.add(key)
        snapshot_row = {name: value for name, value in row.items() if name != "clean_exit"}
        snapshot_row["first_seen_alive"] = best.get(key, {}).get("first_seen_alive", now)
        snapshot_row["last_seen_alive"] = now
        best[key] = snapshot_row

    current["seen_live"] = sorted(seen_live)


TAB_STATE = re.compile("^(?:[🔴🟡🔵🟢⏳]\u00a0)+")  # a state mark that another tool puts before a tab's title


def collect_rows(source, workspaces):
    rows = []
    surface_ids = set()
    for workspace in workspaces:
        for panel in workspace["panels"]:
            surface_id = panel.get("id")
            if surface_id:
                surface_ids.add(surface_id)
            binding = panel_binding(panel)
            if not binding or not surface_id:
                continue
            kind, session_id = binding["kind"], binding["session_id"]
            transcript = source.transcript(session_id, kind=kind)
            metadata = source.metadata(transcript, classify=False) if transcript else {}
            rows.append({
                "kind": kind,
                "session_id": session_id,
                "cwd": binding.get("cwd") or panel.get("directory") or workspace.get("currentDirectory"),
                "workspace_id": workspace.get("stableId"),
                "workspace_title": TAB_STATE.sub("", workspace.get("customTitle") or workspace.get("processTitle") or ""),
                "workspace_cwd": workspace.get("currentDirectory"),
                "surface_id": surface_id,
                "title": TAB_STATE.sub("", panel.get("title") or workspace.get("customTitle") or workspace.get("processTitle") or ""),
                "launch_flags": binding.get("launch_flags", []),
                "transcript": str(transcript) if transcript else None,
                # The transcript's account wins; cmux's launch record only fills in when the
                # transcript names no account (a record naming a third account stays unknown).
                "login": (metadata.get("login", "unknown") if metadata.get("owner_found")
                          else binding.get("binding_login", "unknown")),
                "clean_exit": metadata.get("clean_exit", False),
            })
    return rows, surface_ids


def take_snapshot(directory, source, clock=time.time, load=os.getloadavg, cpus=os.cpu_count,
                  *, already_locked=False, write=True):
    with nullcontext() if already_locked or not write else lock(directory, blocking=False):
        state = read_state(directory)
        source.metadata_cache = state.get("transcript_cache", {})
        generation = source.generation()
        rows, live, surface_ids, healthy = [], set(), set(), False
        observed, empty_layout, clean_exits = False, False, []
        if generation is not None:
            try:
                workspaces = source.layout()
                rows, surface_ids = collect_rows(source, workspaces)
                live = source.live_sessions()
                # A nonempty, current autosave and ordinary machine load give
                # independent evidence for an intentional closure.
                layout_saved = source.layout_path.stat().st_mtime
                started_at = int(generation.split("-", 1)[1])
                observed = layout_saved >= started_at
                healthy = observed and bool(workspaces) and load()[0] <= 4 * (cpus() or 1)
                empty_layout = not workspaces
                current = state["generations"].get(generation, {})
                bound = {chat_key(row["kind"], row["session_id"]) for row in rows}
                for key, row in current.get("best", {}).items():
                    if (key not in bound and row.get("transcript")
                            and row["surface_id"] in surface_ids
                            and source.metadata(Path(row["transcript"]), classify=False).get("clean_exit")):
                        clean_exits.append(key)
            except (OSError, ValueError, subprocess.SubprocessError):
                observed = False
            confirmed = source.generation()
            if confirmed != generation:
                generation = confirmed
                observed = False

        update_snapshot(state, generation, rows, live, surface_ids, clock(), healthy,
                        observed=observed, empty_layout=empty_layout, clean_exits=clean_exits)
        transcripts = {row["transcript"] for row in rows if row["transcript"]}
        transcripts.update(
            row["transcript"] for entry in state["generations"].values()
            for row in entry["best"].values() if row.get("transcript")
        )
        state["transcript_cache"] = {
            path: source.metadata_cache[path]
            for path in {os.path.realpath(path) for path in transcripts}
            if path in source.metadata_cache
        }
        if write:
            atomic_json(Path(directory) / "snapshot.json", state)
        return state


def import_archive(directory, path, source=None):
    """Freeze a cmux layout file (cmux keeps one per launch in session-history/) as a baseline.

    Every chat bound to a tab in that file counts; recover.py still skips chats that are
    live now and, by default, chats whose last reply says they are done.
    """
    path = Path(path).expanduser()
    source = source or ChatState(layout_path=path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    created = float(payload.get("createdAt") or path.stat().st_mtime)
    rows, _ = collect_rows(source, source.layout())
    best, stale = {}, 0
    for row in rows:
        if row.get("clean_exit"):
            continue
        # The archive has no liveness. A tab whose chat had been silent for 12+ hours
        # usually held a chat that exited long before (its shell stayed open).
        try:
            if row.get("transcript") and os.path.getmtime(row["transcript"]) < created - 12 * 3600:
                stale += 1
                continue
        except OSError:
            pass
        entry = {name: value for name, value in row.items() if name != "clean_exit"}
        entry["first_seen_alive"] = entry["last_seen_alive"] = created
        best[chat_key(row["kind"], row["session_id"])] = entry
    key = f"archive-{int(created)}"
    with lock(directory):
        state = read_state(directory)
        state["generations"][key] = {"started_at": int(created), "frozen_at": created, "best": best,
                                     "seen_live": [], "mass_loss": [], "source": str(path)}
        atomic_json(Path(directory) / "snapshot.json", state)
    return key, len(best), stale


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir")
    parser.add_argument("--import-cmux-archive", metavar="FILE",
                        help="freeze a cmux session file (e.g. from session-history/) as a recovery baseline")
    options = parser.parse_args(argv)
    if options.import_cmux_archive:
        directory = state_directory(options.state_dir)
        ensure_state_directory(directory)
        key, count, stale = import_archive(directory, options.import_cmux_archive)
        print(f"{key}: {count} chats ({stale} silent for 12+ hours left out). "
              f"Plan: chats-recover --generation {key}")
        return 0
    try:
        take_snapshot(state_directory(options.state_dir), ChatState())
    except BlockingIOError:
        return 0  # Recovery owns the state lock. The next snapshot can try again.
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Could not take cmux chat snapshot.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
