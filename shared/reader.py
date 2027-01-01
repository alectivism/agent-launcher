"""What runs in cmux's tabs, and how each chat's transcript ends. Shared by closing-lines, child-chats and peek; install.py gives each of them
its own copy. Only reads: cmux through its command line, the agents through the files they keep in your home folder. No network.

Python 3.9, standard library only. Tested with cmux 0.65.2.
"""
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime

AGENTS = {"claude": "claude", "codex": "codex", "antigravity": "agy", "grok": "grok"}  # as cmux calls them: the program's name
CMUX_APPS = ("/Applications/cmux.app/Contents/Resources/bin/cmux", "~/Applications/cmux.app/Contents/Resources/bin/cmux")
TAB_STATE = re.compile("^(?:[🔴🟡🔵🟢⏳]\u00a0)+")  # a state mark that another tool puts before a tab's title
TAIL = 4 << 20


class CmuxError(OSError):
    pass


def home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(path, value):
    """Written beside the old file and then put in its place, so that nobody ever reads half of it."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def flat(text):
    return " ".join((text or "").split())


def epoch(stamp):
    """Epoch seconds of a transcript's time: an ISO text, or a number in seconds or milliseconds. 0: none."""
    if isinstance(stamp, (int, float)):
        return stamp / 1000 if stamp > 1e11 else stamp
    try:
        text = re.sub(r"(\.\d{1,6})\d*", lambda m: m[1].ljust(7, "0"), stamp or "").replace("Z", "+00:00")
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return 0


# ---- cmux -----------------------------------------------------------------------------------------------------------------------

def cmux_path():
    found = os.environ.get("CMUX_BIN") or shutil.which("cmux") or next((p for p in map(os.path.expanduser, CMUX_APPS) if os.path.exists(p)), "")
    if not found:
        raise CmuxError("cmux is not installed (https://cmux.com)")
    return found


def cmux(*args, text=None, timeout=20):
    # Without the caller's own tab in the environment, so that no command falls back to "this tab".
    clean = {k: v for k, v in os.environ.items() if not k.startswith("CMUX_") or k in ("CMUX_SOCKET_PATH", "CMUX_SOCKET_PASSWORD")}
    try:
        r = subprocess.run([cmux_path(), *args], input=text, capture_output=True, text=True, timeout=timeout, env={**clean, "CMUX_QUIET": "1"})
    except subprocess.TimeoutExpired:
        raise CmuxError(f"cmux {args[0]}: no answer in {timeout} s")
    if r.returncode:
        raise CmuxError(f"cmux {args[0]}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def cmux_json(*args):
    try:
        return json.loads(cmux(*args))
    except ValueError:
        raise CmuxError(f"cmux {args[0]} gave an answer that can't be read")


def rpc(method, **params):
    return cmux_json("rpc", method, json.dumps(params))


def tabs():
    """{tab id: {"surface", "ref", "title", "ws", "tty"}} of every terminal tab in every window."""
    out = {}
    for window in cmux_json("--json", "--id-format", "both", "tree", "--all")["windows"]:
        for ws in window["workspaces"]:
            for pane in ws["panes"]:
                for s in pane.get("surfaces") or []:
                    if s.get("type") == "terminal":
                        out[s["id"].upper()] = {"surface": s["id"].upper(), "ref": s.get("ref") or "", "title": TAB_STATE.sub("", s.get("title") or ""),
                                                "ws": ws["id"].upper(), "tty": (s.get("tty") or "").replace("/dev/", "")}
    return out


def message_box(surface):
    """What the tab's message box holds: "empty", "draft", "question" or "unknown"."""
    info = rpc("surface.input_state", surface_id=surface)
    if info.get("waiting_on_human") or info.get("state") == "dialog":
        return "question"
    return info.get("state") if info.get("agent") and info.get("state") in ("empty", "draft") else "unknown"


def tab_in_front():
    """The id of the tab that has the keyboard. Raises when cmux doesn't say, so that a caller never takes "unknown" for "none"."""
    ref = (cmux_json("identify").get("focused") or {}).get("surface_ref")
    found = next((t["surface"] for t in tabs().values() if ref and t["ref"] == ref), "")
    if not ref:
        raise CmuxError("cmux did not say which tab is in front")
    return found


# ---- processes ------------------------------------------------------------------------------------------------------------------

def ps(*args):
    out = subprocess.run(["/bin/ps", *args], capture_output=True, text=True, timeout=20, env={**os.environ, "LC_ALL": "C"}).stdout
    if not out.strip():
        raise OSError("ps gave no list")
    return out.splitlines()


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False


def age(elapsed):
    """ps's elapsed time, [[dd-]hh:]mm:ss, in seconds."""
    days, _, rest = elapsed.rpartition("-")
    total = 0
    for part in rest.split(":"):
        total = total * 60 + int(part)
    return int(days or 0) * 86400 + total


def agent_processes(tty, agent):
    """{pid: seconds since it started} of the agent's processes in a tab that are in front there. Empty: a shell or another program is."""
    found = {}
    for line in ps("-axo", "pid=,tty=,stat=,etime=,comm="):
        p = line.split(None, 4)
        if len(p) == 5 and tty and p[1] == tty and "+" in p[2] and os.path.basename(p[4].strip()) == agent:
            found[int(p[0])] = age(p[3])
    return found


def command_below(pids):
    """Does a shell with a command run below these processes? Codex doesn't say so itself. Shells that start MCP servers don't count."""
    table = [p for p in (line.split(None, 2) for line in ps("-axo", "pid=,ppid=,args=")) if len(p) == 3]
    below, grew = {str(p) for p in pids}, True
    while grew:
        more = {p[0] for p in table if p[1] in below} - below
        below, grew = below | more, bool(more)
    return any(p[0] in below and re.match(r"\S*\b(?:zsh|bash|sh) -\w*c ", p[2]) and not re.search("mcp", p[2], re.I) for p in table)


# ---- chats ----------------------------------------------------------------------------------------------------------------------

def claude_homes():
    """Claude Code's settings folders: ~/.claude, ~/.claude-<name> for further logins, and CLAUDE_CONFIG_DIR."""
    found = [home(".claude"), *sorted(glob.glob(home(".claude-*"))), os.environ.get("CLAUDE_CONFIG_DIR") or ""]
    return list(dict.fromkeys(os.path.abspath(h) for h in found if h and os.path.isdir(os.path.join(h, "projects"))))


def claude_sessions():
    """{session id: Claude Code's own file about the running chat, with "home"}."""
    out = {}
    for h in claude_homes():
        for path in glob.glob(f"{h}/sessions/*.json"):
            j = load(path)
            if isinstance(j, dict) and j.get("sessionId") and alive(j.get("pid")):
                out[j["sessionId"]] = {**j, "home": h}
    return out


SAFE_ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{7,79}")


def transcript(agent, session):
    """The file the agent keeps a chat in, or ""."""
    if not SAFE_ID.fullmatch(session or ""):  # it becomes part of a path
        return ""
    where = {"claude": [f"{h}/projects/*/{session}.jsonl" for h in claude_homes()],
             "codex": [os.path.join(os.environ.get("CODEX_HOME") or home(".codex"), f"sessions/*/*/*/rollout-*-{session}.jsonl")],
             "agy": [home(f".gemini/antigravity-cli/brain/{session}/.system_generated/logs/transcript_full.jsonl")],
             "grok": [home(f".grok/agent-host/projects/*/agent-transcripts/{session}/{session}.jsonl")]}
    found = [p for pattern in where.get(agent, []) for p in glob.glob(pattern)]
    return max(found, key=os.path.getmtime, default="")


def hook_records():
    """What cmux keeps about each agent session, from the files its hooks write. `cmux sessions list` prints the same, but takes seconds."""
    for name, agent in AGENTS.items():
        records = (load(home(".cmuxterm", f"{name}-hook-sessions.json")) or {}).get("sessions")
        for record in (records.values() if isinstance(records, dict) else ()):
            if isinstance(record, dict):
                yield {**record, "agent": agent}


def in_front():
    """{pid: terminal} of every process that its terminal's keyboard types into."""
    table = [line.split() for line in ps("-axo", "pid=,stat=,tty=")]
    return {int(p[0]): p[2] for p in table if len(p) == 3 and "+" in p[1] and p[2] != "??"}


CLAUDE_STATE = {"idle": "idle", "shell": "background", "waiting": "question"}


def chats(ask_cmux=True):
    """One entry for each tab in which an agent runs now: surface, ref, title, ws, tty, agent, session, pid, home, name, folder, state, path.
    state: "working", "background" (the turn is over, a command of it still runs), "question", "idle" or "unknown".
    ask_cmux=False: without ref and title, from files alone, because cmux answers a program outside its tabs only in Automation mode."""
    known, own, seen, shown = tabs() if ask_cmux else None, claude_sessions(), {}, in_front()
    for s in hook_records():
        surface, agent, sid = (s.get("surfaceId") or "").upper(), s["agent"], s.get("sessionId") or ""
        if not surface or not sid or known is not None and surface not in known:
            continue
        mine = own.get(sid, {}) if agent == "claude" else {}
        pid = mine.get("pid") or s.get("pid")
        args = (s.get("launchCommand") or {}).get("arguments") or []
        if pid not in shown or any(a in (("exec",) if agent == "codex" else ("-p", "--print")) for a in args) or str(mine.get("entrypoint") or "").startswith("sdk"):
            continue  # it has ended, or is a run without a screen that was started from a chat in this tab
        place = known[surface] if known is not None else {"surface": surface, "ref": "", "title": "", "ws": (s.get("workspaceId") or "").upper(), "tty": shown[pid]}
        row = {**place, "agent": agent, "session": sid, "pid": int(pid), "home": mine.get("home") or "", "name": flat(mine.get("name")), "folder": s.get("cwd") or "",
               "updated": s.get("updatedAt") or 0, "path": ""}
        if place["tty"] != shown[pid]:
            continue
        other = seen.get(surface)
        if other and (other["agent"] == "claude" != agent or (other["agent"] == "claude") == (agent == "claude") and other["updated"] >= row["updated"]):
            continue  # runs that a Claude chat started share its tab, and Claude is the one you see
        if agent == "claude":
            row["state"] = CLAUDE_STATE.get(mine["status"], "working") if mine.get("status") else "unknown"
        else:
            row["state"] = {"running": "working", "needsInput": "question", "idle": "idle"}.get(s.get("agentLifecycle") or "", "unknown")
            row["path"] = s.get("transcriptPath") or ""
        seen[surface] = row
    for row in seen.values():
        if not row["path"] or not os.path.exists(row["path"]):
            row["path"] = transcript(row["agent"], row["session"])
    return list(seen.values())


# ---- the end of a transcript ----------------------------------------------------------------------------------------------------

def lines(path, size=TAIL):
    """The last whole lines of a file, as JSON objects, oldest first."""
    with open(path, "rb") as f:
        start = max(0, f.seek(0, 2) - size)
        f.seek(start)
        raw = f.read().split(b"\n")
    for line in raw[1 if start else 0:]:
        try:
            j = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(j, dict):
            yield j


def texts(content, kind="text"):
    if isinstance(content, str):
        return content.strip()
    return "\n".join(b.get("text") or "" for b in content or [] if isinstance(b, dict) and b.get("type") == kind).strip()


NOT_TYPED = ("<local-command", "<task-notification", "Caveat:", "[Request interrupted", "This session is being continued", "Stop hook feedback:")
WOKEN = "A message from another agent chat is waiting"  # how the line starts that the agent-chats skill types to wake an idle Codex


def claude_events(j):
    """What one line of a Claude Code transcript says: [(what, text, time)]. what: "you", "other" (a message that no person typed), "reply", "tool",
    "result", "error", "stop"."""
    if j.get("isSidechain"):
        return
    at, m, a = epoch(j.get("timestamp")), j.get("message") or {}, j.get("attachment") or {}
    if a.get("type") == "queued_command":  # typed or sent while Claude was working
        j, m = {"type": "user", "origin": a.get("origin"), "isMeta": a.get("isMeta")}, {"content": a.get("prompt")}
    content = m.get("content") if isinstance(m, dict) else None
    kinds = {b.get("type") for b in content if isinstance(b, dict)} if isinstance(content, list) else set()
    if j.get("type") == "user":
        if "tool_result" in kinds:
            yield "result", "", at
            return
        text = re.sub(r"<system-reminder>.*?</system-reminder>", "", texts(content), flags=re.S).strip()
        if text.startswith("[Request interrupted"):
            yield "stop", "", at
        elif text and not j.get("isCompactSummary"):
            origin = j.get("origin")
            sender = origin.get("kind") if isinstance(origin, dict) else origin
            person = sender in (None, "", "human") and not j.get("isMeta") and j.get("promptSource") != "system" and not text.startswith(NOT_TYPED)
            if person or not j.get("isMeta") or sender not in (None, "", "human"):
                yield "you" if person else "other", text, at
    elif j.get("type") == "assistant":
        text = texts(content)
        if j.get("isApiErrorMessage"):
            yield "error", text, at
            return
        if text and m.get("model") != "<synthetic>":
            yield "reply", text, at
        if "tool_use" in kinds:
            yield "tool", "", at


def codex_events(j):
    at, p = epoch(j.get("timestamp")), j.get("payload") or {}
    kind = p.get("type") or ""
    if j.get("type") == "event_msg" and kind == "task_started":
        yield "begin", "", at
    elif j.get("type") == "event_msg" and kind == "turn_aborted":
        yield "stop", "", at
    elif j.get("type") == "event_msg" and kind == "task_complete":
        yield "end", (p.get("last_agent_message") or "").strip(), at
    elif j.get("type") == "response_item" and kind.endswith("_call"):
        yield "tool", "", at
    elif j.get("type") == "response_item" and kind == "message" and p.get("role") == "user":
        text = texts(p.get("content"), "input_text")
        if text and not text.startswith(("<", "# AGENTS.md", *NOT_TYPED)):  # what hooks and Codex itself put there
            yield "other" if text.startswith(WOKEN) else "you", text, at


def agy_events(j):
    at, text = epoch(j.get("created_at")), j.get("content") if isinstance(j.get("content"), str) else ""
    if j.get("type") == "USER_INPUT":
        asked = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, re.S)
        yield "you", asked[1] if asked else text.strip(), at
    elif j.get("type") == "PLANNER_RESPONSE":
        if text.strip():
            yield "reply", text.strip(), at
        if j.get("tool_calls") or j.get("status") not in (None, "DONE"):
            yield "tool", "", at


def grok_events(j):
    content = (j.get("message") or {}).get("content") if isinstance(j.get("message"), dict) else None
    text = texts(content)
    if j.get("role") == "user" and text:
        asked = re.search(r"<user_query>\s*(.*?)\s*</user_query>", text, re.S)
        if asked or not text.startswith("<"):
            yield "you", asked[1] if asked else text, 0
    elif j.get("role") == "assistant":
        if text:
            yield "reply", text, 0
        if any(isinstance(b, dict) and b.get("type") == "tool_use" for b in (content if isinstance(content, list) else [])):
            yield "tool", "", 0


EVENTS = {"claude": claude_events, "codex": codex_events, "agy": agy_events, "grok": grok_events}


def last_turn(path, agent):
    """How the chat's transcript ends:
      text, at     the reply its last turn ended on; "" while a turn runs, and after an interrupted one
      error        the API error that stopped it
      over         the last turn has ended, also by an interruption
      pending      a tool runs, or waits for your permission
      reply, reply_at, you, you_at     the last reply and the last message a person typed, whatever came after them
      changed      when the file last changed"""
    out = {"text": "", "at": 0, "error": "", "over": False, "pending": False, "reply": "", "reply_at": 0, "you": "", "you_at": 0, "changed": os.path.getmtime(path)}
    said, said_id = "", None
    for j in lines(path):
        message = (j.get("message") or {}).get("id") if agent == "claude" and isinstance(j.get("message"), dict) else None
        for what, text, at in EVENTS[agent](j):
            out["over"] = what in ("end", "stop", "error")
            if what in ("you", "other", "begin", "stop"):
                out.update(text="", at=0, error="", pending=False)
                said, said_id = "", None
                if what == "you":
                    out.update(you=text, you_at=at)
            elif what == "reply":
                # Claude Code writes one line for each block of a message, so one reply can stand on several.
                said, said_id = f"{said}\n\n{text}" if said and message and message == said_id else text, message
                out.update(text=said, at=at, error="", pending=False, reply=said, reply_at=at)
            elif what == "end":
                out.update(text=text, at=at, error="", pending=False)
                if text:
                    out.update(reply=text, reply_at=at)
            elif what == "error":
                out.update(text="", at=at, error=text, pending=False)
            elif what in ("tool", "result"):
                out.update(text="", at=0, error="", pending=what == "tool")
    return out


# ---- shared between the pieces --------------------------------------------------------------------------------------------------

SHARED = ".local/state/agent-launcher/shared"


def locked(name, wait=True):
    """An open file that holds the lock `name` until it is closed. BlockingIOError: somebody else has it, and `wait` is off."""
    path = home(SHARED, f"{name}.lock")
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        f.close()
        raise
    return f


def note_closed(session, closed=True):
    """Remember that a chat was closed on purpose, so that crash recovery leaves it closed; or, closed=False, that it is wanted again."""
    with locked("closed"):
        path = home(SHARED, "closed.json")
        entries = {k: v for k, v in (load(path) or {}).items() if v > time.time() - 30 * 86400}
        entries.pop(session, None)
        if closed:
            entries[session] = int(time.time())
        save(path, entries)


def closed_on_purpose():
    return set(load(home(SHARED, "closed.json")) or {})


def claim(session, seconds=120):
    """May the caller open this chat in a tab now? False when another piece has just done so: the same conversation in two tabs writes one file."""
    with locked("opening"):
        path = home(SHARED, "opening.json")
        entries = {k: v for k, v in (load(path) or {}).items() if v > time.time() - seconds}
        if session in entries:
            return False
        entries[session] = int(time.time())
        save(path, entries)
        return True


# ---- closing lines --------------------------------------------------------------------------------------------------------------

MARK = r"^[\s*_>#]*(?:[🔴🟡🟢⏳]\ufe0f?)?[\s*_]*"
LINE = re.compile(MARK + r"(safe to close|needs you|you|running|waiting)\b[\s*_]*(:|[.!]?[\s*_]*$)?", re.I)
NOT_YET = re.compile(r"\b(?:once|if|when|after|until|unless) you\b|^(?:once|if|when|after|until|unless|as soon as|not|never)\b|^no\s*(?:[,.;:!]|$)", re.I)
ON_YOU = re.compile(r"^(?:(?:on|for)\s+)?(?:you|your)\b", re.I)


def last_line(text):
    found = [x for x in (text or "").splitlines() if x.strip()]
    return flat(found[-1]) if found else ""


def closing(text):
    """(what the last line of a reply says, the words after its mark). "done", "asks", "running", "waiting", or "" when it is no closing line."""
    line = last_line(text)
    hit = LINE.match(line)
    if not hit:
        return "", ""
    word, rest = hit[1].lower(), line[hit.end():].strip(" *_")
    if hit[2] is None or word != "safe to close" and hit[2] != ":":
        return "", ""  # "You can now ...", "Safe to close after CI passes"
    if word == "safe to close":
        return ("", "") if NOT_YET.search(rest) or rest.endswith("?") else ("done", rest)
    if word == "waiting":
        return ("asks" if ON_YOU.match(rest) else "waiting"), rest
    return {"you": "asks", "needs you": "asks", "running": "running"}[word], rest


def plain(text, limit):
    """Without Markdown, and addresses cut to their site: nothing in a sidebar's second line can be clicked."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text or "")
    text = re.sub(r"https?://(?:www\.)?([^/\s)\]]+)[^\s)\]]*", r"\1", text)
    text = flat(text.replace("**", "").replace("`", ""))
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def now():
    return time.time()
