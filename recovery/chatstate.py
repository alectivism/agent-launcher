"""Read local cmux and agent state without changing it."""

import glob
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time

KINDS = {"claude", "codex", "antigravity"}
EXECUTABLES = {"claude": "claude", "codex": "codex", "agy": "antigravity", "antigravity": "antigravity"}
LAUNCHER = re.compile(r"claude-([A-Za-z0-9_-]+)")  # a further Claude login, kept in ~/.claude-<name> and started by claude-<name>
DEFAULT_LOGIN = "default"                          # what the login in ~/.claude is called here
FLAGS = {"--dangerously-skip-permissions", "--chrome"}
VALUED_FLAGS = {"--name", "--model", "--effort", "--permission-mode"}
LAYOUT = "Library/Application Support/cmux/session-com.cmuxterm.app.json"
SENTINEL = ".local/state/cmux/lifecycle/com.cmuxterm.app/running.sentinel"
TAIL_BYTES = 1024 * 1024
CLOSE = re.compile(r"\b(?:safe to close|all done)\b", re.IGNORECASE)
CONDITIONAL = re.compile(
    r"\b(?:no|not|never|\w+n['’]t|if|unless|once|after|until|when|provided)\b",
    re.IGNORECASE,
)
UNFINISHED = re.compile(
    r"\b(?:remain(?:s|ing)?|pending|unfinished|waiting\s+(?:for|on)|"
    r"still\s+(?:need\w*|await\w*|have\s+to|has\s+to))\b",
    re.IGNORECASE,
)
QUOTED = re.compile(
    r'`+[^`]*`+|"[^"]*"|“[^”]*”|‘[^’]*’|(?<!\w)\'[^\n]*?\'(?!\w)'
)


def cmux_binary():
    return os.environ.get("CMUX_BIN") or shutil.which("cmux") or "/Applications/cmux.app/Contents/Resources/bin/cmux"


def normalize_kind(kind):
    return "antigravity" if kind == "agy" else kind


def safe_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]+", value))


def program_kind(name):
    return "claude" if LAUNCHER.fullmatch(name) else EXECUTABLES.get(name)


def login_name(config):
    """What the login in a Claude settings folder is called: default, <name> for ~/.claude-<name>, or the folder itself."""
    if not config:
        return DEFAULT_LOGIN
    folder = Path(config.rstrip("/"))
    if folder.name == ".claude":
        return DEFAULT_LOGIN
    return folder.name[len(".claude-"):] if folder.name.startswith(".claude-") else str(folder)


def kept_flags(argv):
    result = []
    arguments = iter(argv)
    for argument in arguments:
        if not isinstance(argument, str):
            continue
        name, equals, value = argument.partition("=")
        if argument in FLAGS:
            result.append(argument)
        elif name in VALUED_FLAGS:
            if not equals:
                value = next(arguments, "")
            if isinstance(value, str) and value and not value.startswith("--"):
                result.extend((name, value))
    return result


def panel_binding(panel):
    terminal = panel.get("terminal") or {}
    agent = terminal.get("agent") or {}
    binding = terminal.get("resumeBinding") or {}
    kind = normalize_kind(binding.get("kind") or agent.get("kind"))
    session_id = binding.get("checkpointId") or agent.get("sessionId")
    if kind not in KINDS or not safe_id(session_id):
        return None
    launch = binding.get("launchCommand") or agent.get("launchCommand") or {}
    arguments = launch.get("arguments") or []
    command = binding.get("command")
    if isinstance(command, str):
        try:
            command = shlex.split(command)
        except ValueError:
            command = []
    elif not isinstance(command, list):
        command = []
    env = {**(launch.get("environment") or {}), **(binding.get("environment") or {})}
    config = env.get("CLAUDE_CONFIG_DIR")
    binding_login = "unknown"
    if kind == "claude":
        launchers = [LAUNCHER.fullmatch(Path(word).name) for word in (command or arguments)[:3]
                     if isinstance(word, str)]
        named = next((hit[1] for hit in launchers if hit), None)
        if isinstance(config, str) and config and login_name(config) != DEFAULT_LOGIN:
            binding_login = login_name(config)
        elif named:
            binding_login = named
        elif not config or isinstance(config, str):
            binding_login = DEFAULT_LOGIN
    return {
        "kind": kind,
        "session_id": session_id,
        "cwd": binding.get("cwd") or agent.get("workingDirectory") or panel.get("directory"),
        "launch_flags": kept_flags(arguments or command),
        "binding_login": binding_login,
    }


def _tail_entries(path):
    with path.open("rb") as stream:
        stream.seek(0, os.SEEK_END)
        offset = max(0, stream.tell() - TAIL_BYTES)
        stream.seek(max(0, offset - 1))
        if offset and stream.read(1) != b"\n":
            stream.readline(TAIL_BYTES)
        data = stream.read(TAIL_BYTES)
    for line in data.splitlines():
        try:
            record = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(record, dict) and not record.get("isSidechain"):
            yield record


def _text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(
        block.get("text", "") for block in content
        if isinstance(block, dict) and block.get("type") == "text"
        and isinstance(block.get("text"), str)
    )


def _close_line(text):
    paragraphs = re.split(r"\n[ \t]*\n", text.strip())
    # Remove Markdown block quotes and quoted phrases. An acknowledgement from
    # the assistant itself is required.
    paragraph = paragraphs[-1]
    paragraph = QUOTED.sub("", "\n".join(
        line for line in paragraph.splitlines() if not line.lstrip().startswith(">")
    )).strip()
    if "?" in paragraph or CONDITIONAL.search(paragraph) or UNFINISHED.search(paragraph):
        return False
    return bool(CLOSE.search(paragraph))


def classify_transcript(entries):
    """Classify the last main-chain conversational entry in a transcript tail."""
    status = "unknown"
    for record in entries:
        if record.get("isSidechain"):
            continue
        kind = record.get("type")
        if kind not in {"user", "assistant", "tool_result"}:
            continue
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if kind != "assistant" or (isinstance(content, list) and any(
            isinstance(block, dict) and block.get("type") == "tool_result" for block in content
        )):
            status = "interrupted"
        else:
            text = _text(content)
            status = "done" if text and _close_line(text) else "waiting"
    return status


def _start_time(value):
    return int(time.mktime(time.strptime(value, "%a %b %d %H:%M:%S %Y")))


def _process_kind(words):
    if not words:
        return None
    basenames = [Path(word).name for word in words[:3]]
    if basenames[0] in {"node", "env"}:
        return next((program_kind(name) for name in basenames[1:] if program_kind(name)), None)
    return program_kind(basenames[0])


def _explicit_session(words):
    for index, word in enumerate(words):
        flag, sep, value = word.partition("=")
        if flag in {"--resume", "--session-id", "--conversation", "resume"}:
            if not sep:
                value = words[index + 1] if index + 1 < len(words) else ""
            if safe_id(value) and not value.startswith("-"):
                return value
    return None


def _json_object(path):
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("unexpected JSON record")
    return data


def _array(data):
    if not isinstance(data, list):
        raise ValueError("invalid cmux layout")
    return data


class ChatState:
    """Filesystem and process readers with injectable paths and command runner."""

    def __init__(self, home=None, layout_path=None, sentinel_path=None, runner=subprocess.run):
        self.home = Path(home) if home is not None else Path.home()
        self.layout_path = Path(layout_path) if layout_path is not None else self.home / LAYOUT
        self.sentinel_path = Path(sentinel_path) if sentinel_path is not None else self.home / SENTINEL
        self.runner = runner
        self.metadata_cache = {}

    def layout(self):
        data = _json_object(self.layout_path)
        try:
            workspaces = [
                {**workspace, "panels": [p for p in _array(workspace["panels"]) if p["type"] == "terminal"]}
                for window in _array(data["windows"])
                for workspace in _array(window["tabManager"]["workspaces"])
            ]
        except (AttributeError, KeyError, TypeError) as error:
            raise ValueError("invalid cmux layout") from error
        return workspaces

    def _ps(self, *args):
        return self.runner(
            ["ps", *args], capture_output=True, text=True, timeout=15,
            env={**os.environ, "LC_ALL": "C"},
        )

    def generation(self):
        """The running cmux as "<pid>-<start time>", or None. cmux's own sentinel names it, unless a second cmux that ran for
        a moment overwrote or removed the file, so the process table decides."""
        try:
            sentinel = self.sentinel_path.read_text().strip()
        except FileNotFoundError:
            sentinel = ""
        named = re.fullmatch(r"pid=([1-9][0-9]*)", sentinel)
        if sentinel and not named:
            raise ValueError("invalid cmux running sentinel")
        result = self._ps("-axo", "pid=,lstart=,comm=")
        if result.returncode or not result.stdout.strip():
            raise OSError("could not read cmux process start time")
        running = {}
        for line in result.stdout.splitlines():
            fields = line.split(maxsplit=6)
            if len(fields) == 7 and fields[6].strip().endswith("/cmux.app/Contents/MacOS/cmux"):
                running[fields[0]] = _start_time(" ".join(fields[1:6]))
        if not running:
            return None
        pid = named[1] if named and named[1] in running else min(running, key=running.get)
        return f"{pid}-{running[pid]}"

    def _processes(self):
        result = self._ps("-axo", "pid=,lstart=,args=")
        if result.returncode or not result.stdout.strip():
            raise OSError("could not read process table")
        table = {}
        for line in result.stdout.splitlines():
            fields = line.split(maxsplit=6)
            if not fields or not fields[0].isdigit():
                continue
            try:
                start = _start_time(" ".join(fields[1:6]))
            except ValueError:
                raise ValueError("invalid process start time") from None
            words = fields[6].split() if len(fields) == 7 else []
            kind = _process_kind(words)
            table[int(fields[0])] = (start, kind, _explicit_session(words) if kind else None)
        if not table:
            raise ValueError("invalid process table")
        return table

    def _live_evidence(self):
        processes = self._processes()
        live = {(kind, session) for _, kind, session in processes.values() if kind and session}
        uncertain = set()
        for config in self.home.glob(".claude*"):
            try:
                files = list((config / "sessions").iterdir())
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError:
                uncertain.add("claude")
                continue
            for path in files:
                if path.suffix != ".json" or not path.stem.isdecimal():
                    continue
                pid = int(path.stem)
                if pid not in processes:
                    continue
                try:
                    record = _json_object(path)
                    time_written = path.stat().st_mtime
                except FileNotFoundError:
                    continue
                except (OSError, ValueError):
                    uncertain.add("claude")
                    continue
                start, kind, _ = processes[pid]
                created = record.get("startedAt")
                if isinstance(created, (int, float)):
                    time_written = min(time_written, created / 1000)
                session = record.get("sessionId")
                if record.get("pid") == pid and start <= time_written and safe_id(session):
                    if kind in {None, "claude"}:
                        live.add(("claude", session))

        for kind in KINDS:
            path = self.home / ".cmuxterm" / f"{kind}-hook-sessions.json"
            try:
                records = _json_object(path)["sessions"]
                if not isinstance(records, dict):
                    raise ValueError("invalid hook state")
            except FileNotFoundError:
                continue
            except (OSError, ValueError, KeyError):
                uncertain.add(kind)
                continue
            for key, record in records.items():
                if not isinstance(record, dict):
                    continue
                pid, start = record.get("pid"), record.get("pidStartSeconds")
                session = record.get("sessionId") or key
                if (isinstance(pid, int) and pid in processes and isinstance(start, (int, float))
                        and processes[pid][0] <= start < processes[pid][0] + 1 and safe_id(session)
                        and processes[pid][1] in {None, kind}):
                    live.add((kind, session))
        return live, uncertain

    def live_sessions(self):
        return self._live_evidence()[0]

    def liveness(self, kind, session_id):
        kind = normalize_kind(kind)
        if kind not in KINDS or not safe_id(session_id):
            return "unknown"
        try:
            live, uncertain = self._live_evidence()
        except (OSError, ValueError, subprocess.SubprocessError):
            return "unknown"
        if (kind, session_id) in live:
            return "live"
        return "unknown" if kind in uncertain else "absent"

    def transcript(self, session_id, kind="claude"):
        if not safe_id(session_id):
            return None
        kind = normalize_kind(kind)
        patterns = {
            "claude": f".claude*/projects/*/{session_id}.jsonl",
            "codex": f".codex/sessions/*/*/*/rollout-*-{session_id}.jsonl",
            "antigravity": f".gemini/antigravity-cli/brain/{session_id}/.system_generated/logs/transcript*.jsonl",
        }
        if kind not in patterns:
            return None
        newest = None
        newest_mtime = 0
        for candidate in glob.glob(str(self.home / patterns[kind])):
            path = Path(candidate).resolve()
            try:
                stat = path.stat()
            except OSError:
                continue
            if stat.st_size and stat.st_mtime_ns > newest_mtime:
                newest, newest_mtime = path, stat.st_mtime_ns
        return newest

    def _account_files(self):
        # Plain `claude` keeps its account in ~/.claude.json. CLAUDE_CONFIG_DIR moves that
        # into the settings folder, which for a further login is ~/.claude-<name>.
        files = {DEFAULT_LOGIN: self.home / ".claude.json"}
        for path in sorted(self.home.glob(".claude-*/.claude.json")):
            files[login_name(str(path.parent))] = path
        return files

    def resolve_login(self, owner):
        if not isinstance(owner, str) or not owner:
            return "unknown"
        matches = []
        for login, path in self._account_files().items():
            try:
                account = _json_object(path).get("oauthAccount") or {}
                if account.get("accountUuid") == owner:
                    matches.append(login)
            except (AttributeError, OSError, ValueError):
                continue
        if not matches and len(self._account_files()) == 1:
            return DEFAULT_LOGIN  # one settings folder: somebody signed in to another account since
        return matches[0] if len(matches) == 1 else "unknown"

    def metadata(self, path, classify=True):
        default = {"login": "unknown", "status": "unknown", "clean_exit": False, "permission_mode": None}
        if path is None:
            return default
        path = Path(path).resolve()
        try:
            stat = path.stat()
            account_versions = []
            for account in self._account_files().values():
                try:
                    info = account.stat()
                    account_versions.append([info.st_size, info.st_mtime_ns])
                except OSError:
                    account_versions.append(None)
            version = [stat.st_size, stat.st_mtime_ns, account_versions]
            cached = self.metadata_cache.get(str(path), {})
            if cached.get("version") == version and (not classify or cached.get("classified")):
                return cached["metadata"].copy()
            entries = list(_tail_entries(path))
        except OSError:
            return default
        owner = None
        for record in entries:
            owner = record.get("ownerAccountUuid") or owner
            if record.get("type") == "session-owner":  # newer Claude Code records the login this way
                owner = record.get("accountUuid") or owner
            default["permission_mode"] = record.get("permissionMode") or default["permission_mode"]
            kind = record.get("type")
            end = {"session-end", "session_end", "SessionEnd"}
            if (kind in end or (kind == "system" and record.get("subtype") in end)
                    or record.get("hookEventName") == "SessionEnd"):
                default["clean_exit"] = record.get("reason") not in {"error", "crash", "killed", "signal"}
            elif kind in {"user", "assistant", "tool_result", "session-start", "SessionStart"}:
                default["clean_exit"] = False
        default["login"] = self.resolve_login(owner)
        default["owner_found"] = bool(owner)
        if classify:
            default["status"] = classify_transcript(entries)
        self.metadata_cache[str(path)] = {
            "version": version, "classified": classify, "metadata": default.copy(),
        }
        return default

