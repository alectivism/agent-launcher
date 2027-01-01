#!/usr/bin/env python3
"""Close chats that are finished, and open them again when you want them back.

  child-chats [list]         every open chat, and what it still waits for before it may close
  child-chats on | off       closing by itself; it starts switched off
  child-chats after <hours>  close any finished chat unused for this long (24 unless you change it; `never` leaves your own chats alone)
  child-chats closed [n]     the last n it closed (20 unless you say), newest first
  child-chats reopen <x>     x: a number from `closed`, part of a name, or a session id
  child-chats close <x>      close one now. Run by an agent, only a chat that this agent opened
  child-chats keep <x>       never close this one; unkeep <x> takes that back
  child-chats run            one pass (the LaunchAgent does this every 20 seconds)

Two kinds of chat close by themselves, and only when the last line of their last reply says "Safe to close:".
  1. A chat that another chat opened with the agent-chats skill: half a minute after its result has reached that chat.
  2. Any other chat: when nobody has used it for a day.
Both only while nothing runs, waits or is scheduled in it, no text stands in its message box, and it isn't the tab in front. When anything can't
be read, the chat stays open. Claude Code and Codex only. The conversation stays on disk.
"""
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
try:
    import reader
except ImportError:  # run from a clone
    sys.path.insert(0, os.path.join(HERE, "..", "shared"))
    import reader

STATE = ".local/state/agent-launcher/child-chats"
OPENED = ".local/state/agent-chats"  # where the agent-chats skill notes each chat it opens
QUIET = 30     # seconds since the opener went on with the result
SETTLE = 600   # cmux must have run this long: after a restart its chats come back one by one
MOST = 5       # closed in one pass
DRAFTS = ("there is unsent text in its message box", "a question is open in it")


def state(*parts):
    return reader.home(STATE, *parts)


def settings():
    found = reader.load(state("settings.json"))
    return {"on": False, "after": 24, **(found if isinstance(found, dict) else {})}


def entries(name):
    """The lines of one of our own lists. A broken line is skipped."""
    out = []
    try:
        with open(state(name), encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return [e for e in out if isinstance(e, dict)]


def note(name, entry):
    os.makedirs(state(), mode=0o700, exist_ok=True)
    with open(os.open(state(name), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def title(row):
    return row["name"] or row["title"] or row["session"][:8]


# ---- chats that another chat opened ---------------------------------------------------------------------------------------------

def records(closed=False):
    """The open chats (closed: the others too) that the agent-chats skill has opened: {"id", "session", "surface", "opener": {"session", "surface"}, "signature", ...}."""
    folder, found = reader.home(OPENED, "chats"), []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        r = reader.load(os.path.join(folder, name)) if name.endswith(".json") else None
        if isinstance(r, dict) and (closed or r.get("state") == "open") and isinstance(r.get("opener"), dict) and isinstance(r.get("signature"), str):
            found.append(r)
    return found


def record_of(row, known):
    return next((r for r in known if r.get("session") and r["session"] == row["session"]), None) \
        or next((r for r in known if not r.get("session") and (r.get("surface") or "").upper() == row["surface"]), None)


def signature(text):
    """The sum that chats.py keeps of a chat's first message."""
    return hashlib.sha256(reader.flat(text).encode("utf-8", "replace")).hexdigest()


def only_agents(row, record):
    """Why a person may have taken part in this chat, or "". The whole transcript is read."""
    first, asked = "", set()
    for j in reader.lines(row["path"], size=1 << 40):
        m = j.get("message") if isinstance(j.get("message"), dict) else {}
        for b in m.get("content") if isinstance(m.get("content"), list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("AskUserQuestion", "ExitPlanMode"):
                asked.add(b.get("id"))
            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in asked:
                return "you answered a question in it"
        for what, text, _ in reader.EVENTS[row["agent"]](j):
            if what != "you":
                continue
            if first:
                return "you typed in it"
            first = text
            if signature(text) != record["signature"]:
                return "its first message is not the one that opened it"
    return "" if first else "its first message was not found"


def strings(value):
    if isinstance(value, str):
        yield value
    for v in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from strings(v)


HEADING = re.compile(r'"([^"]+)" has finished its turn\. Its final reply:\s*$')  # what `chats.py wait` prints above a reply


def arrived(path, agent, reply, at, others=()):
    """When the opener went on after it had been given this reply. 0: it has the reply and has not gone on. None: the reply isn't there.
    others: the names of other chats; the same words under one of those are that chat's result."""
    want, got = reader.flat(reply), None
    head, end = want[:120], want[-120:]

    def holds(text):
        text = reader.flat(text)
        for hit in re.finditer(re.escape(head), text) if end in text else ():
            above = HEADING.search(text[:hit.start()])
            if not above or above[1] not in others:
                return True
        return False
    for j in reader.lines(path, size=32 << 20):
        when = reader.epoch(j.get("timestamp"))
        if when and when < at - 5:
            continue
        events = list(reader.EVENTS[agent](j))
        if got is not None and any(what in ("reply", "tool", "end") for what, _, _ in events):
            return when
        if not any(what in ("reply", "tool") for what, _, _ in events) and any(map(holds, strings(j))):
            got = 0
    return got


# ---- one chat -------------------------------------------------------------------------------------------------------------------

def scheduled(path, ran=0):
    """Does Claude Code still have a cron job or a wake-up planned in this chat?"""
    crons, wake = 0, 0
    for j in reader.lines(path, size=1 << 40):
        content = (j.get("message") or {}).get("content") if isinstance(j.get("message"), dict) else None
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                name, given = b.get("name"), b.get("input") or {}
                crons += {"CronCreate": 1, "CronDelete": -1}.get(name, 0)
                if name == "ScheduleWakeup":
                    wake = 0 if given.get("stop") else reader.epoch(j.get("timestamp")) + float(given.get("delaySeconds") or 0)
    return crons - ran > 0 or wake > time.time()


def resting(row):
    """Why the chat isn't at rest, or "". Every doubt is a reason."""
    if row["agent"] not in ("claude", "codex"):
        return "it is not a Claude Code or Codex chat, so you close it"
    if not row["path"]:
        return "its transcript was not found"
    running = reader.agent_processes(row["tty"], row["agent"])
    if row["pid"] not in running:
        return "its agent is not what runs in that tab now"
    if row["agent"] == "claude":
        session = reader.claude_sessions().get(row["session"]) or {}
        if session.get("status") != "idle":
            return {"shell": "a command still runs in it", "waiting": DRAFTS[1]}.get(session.get("status"), "it is working")
        if scheduled(row["path"], len({c.get("id") for c in session.get("cronRuns") or [] if isinstance(c, dict)})):
            return "something is scheduled in it"
    elif reader.command_below(running):
        return "a command still runs in it"
    turn = reader.last_turn(row["path"], row["agent"])
    return "" if turn["text"] else "it is working, or its last turn was interrupted"


def free(row):
    """The looks that go stale within seconds: why the tab must stay as it is now, or ""."""
    box = reader.message_box(row["surface"])
    if box != "empty":
        return {"draft": DRAFTS[0], "question": DRAFTS[1]}.get(box, "its message box can't be read")
    if reader.tab_in_front() == row["surface"]:
        return "it is the tab in front"
    inbox = reader.cmux_json("agent", "inbox", "--surface", row["surface"], "--json")["messages"]  # an answer without them is no empty inbox
    if any(m.get("state") in ("queued", "delivered") and (m.get("recipient_surface_id") or "").upper() == row["surface"] for m in inbox):
        return "a message is waiting for it"
    return ""


def pinned(row):
    """The chat that runs your other chats, known as the sidebars know it: by its folder or its name."""
    return os.path.basename(row["folder"].rstrip("/")).lower() == "orchestrator" or bool(re.match(r"\W*orchestrator\b", title(row), re.I))


def waits(row, rows, known, kept, after):
    """(what this chat waits for, why it may close). One of the two is empty. The cheap looks come first: this runs every 20 seconds."""
    if row["session"] in kept:
        return "you keep it open", ""
    if pinned(row):
        return "it is the Orchestrator", ""
    if row["agent"] not in ("claude", "codex"):
        return "it is not a Claude Code or Codex chat, so you close it", ""
    if not row["path"]:
        return "its transcript was not found", ""
    turn = reader.last_turn(row["path"], row["agent"])
    if not turn["text"]:
        return "it is working, or its last turn was interrupted", ""
    if reader.closing(turn["text"])[0] != "done":
        return 'its last line doesn\'t say "Safe to close:"', ""
    record = record_of(row, known)
    opener = None
    if record:
        session, tab = record["opener"].get("session"), (record["opener"].get("surface") or "").upper()
        opener = next((x for x in rows if x["session"] == session or not session and x["surface"] == tab), None)
    wait = why = ""
    if opener and opener["path"] and not only_agents(row, record):
        others = {r.get("name") for r in records(closed=True) if r["id"] != record["id"]} | {title(x) for x in rows if x is not row}
        at = arrived(opener["path"], opener["agent"], turn["text"], turn["at"], others - {record.get("name"), title(row)})
        if not at:
            wait = f'"{title(opener)}" has not read its result yet'
        elif time.time() - at < QUIET:
            wait = "half a minute after its result was read"
        else:
            why = f'"{title(opener)}" has its result'
    elif after is None:
        wait = "no other chat opened it, and closing by age is off"
    else:
        running = reader.agent_processes(row["tty"], row["agent"])
        left = after * 3600 - min(time.time() - max(turn["at"], turn["changed"]), running.get(row["pid"], 0))
        if left > 0:
            wait = f"finished; {left / 3600:.0f} more hours without use" if left > 5400 else f"finished; {left / 60:.0f} more minutes without use"
        why = "" if wait else f"it was finished and unused for {after:g} hours"
    if wait:
        return wait, ""
    opened = [r for r in known if r["opener"].get("session") == row["session"]]
    # By its tab, because cmux can take a minute to list a new chat; and by its session, because a restart of cmux gives it another tab.
    if opened and ({(r.get("surface") or "").upper() for r in opened} & set(reader.tabs()) or any(record_of(x, opened) for x in rows if x is not row)):
        return "a chat that it opened is still open", ""
    stop = resting(row) or free(row)
    return (stop, "") if stop else ("", why)


def shut(row, why, record=None, by_itself=False):
    """The last looks, then the tab goes. Returns "" when it is closed, or what stood in the way. by_itself: every rule is looked at again, because
    the chat may have gone on, or been kept, since the pass began."""
    size = os.path.getsize(row["path"])
    os.makedirs(reader.home(OPENED), mode=0o700, exist_ok=True)
    with open(reader.home(OPENED, "lock"), "a") as lock:  # the lock the agent-chats skill opens tabs under: no new chat lands in a workspace that is about to go
        fcntl.flock(lock, fcntl.LOCK_EX)
        if by_itself:
            now = settings()
            stop = waits(row, reader.chats(), records(), kept_sessions(), now["after"])[0] if now["on"] else "closing by itself is off"
        else:
            stop = resting(row) or free(row)
        if stop:
            return stop
        if os.path.getsize(row["path"]) != size:
            return "it is working"
        reader.note_closed(row["session"])  # first, so that crash recovery leaves it closed whatever happens next
        try:
            there = [s["id"].upper() for s in reader.rpc("surface.list", workspace_id=row["ws"])["surfaces"]]
            if row["surface"] not in there:
                raise reader.CmuxError("the tab moved")
            if len(there) > 1:
                reader.rpc("surface.close", surface_id=row["surface"], workspace_id=row["ws"], force=True)
            else:  # cmux keeps the last tab of a workspace, so the workspace goes
                reader.rpc("workspace.close", workspace_id=row["ws"], force=True)
            for _ in range(10):  # cmux answers before the tab is gone
                if row["surface"] not in reader.tabs():
                    break
                time.sleep(0.5)
            else:
                raise reader.CmuxError("cmux did not close it")
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            reader.note_closed(row["session"], closed=False)
            raise
        if record:
            reader.save(reader.home(OPENED, "chats", f"{record['id']}.json"), {**record, "state": "closed", "session": row["session"], "closed": time.time()})
    note("closed.jsonl", {"at": datetime.now().isoformat(timespec="seconds"), "name": title(row), "agent": row["agent"], "session": row["session"], "home": row["home"],
                          "folder": row["folder"], "why": why, "line": reader.plain(reader.last_line(reader.last_turn(row["path"], row["agent"])["text"]), 200)})
    return ""


def kept_sessions():
    last = {e.get("session"): e.get("kept", True) for e in entries("kept.jsonl")}
    return {session for session, kept in last.items() if kept}


def cmux_age():
    """Seconds since cmux started."""
    ages = [reader.age(p[0]) for p in (line.split(None, 1) for line in reader.ps("-axo", "etime=,comm=")) if len(p) == 2 and p[1].strip().endswith("/cmux.app/Contents/MacOS/cmux")]
    return max(ages, default=0)


def survey(only=None):
    """[(row, what it waits for, why it may close, its record)]"""
    rows, known, kept, after = reader.chats(), records(), kept_sessions(), settings()["after"]
    out = []
    for row in rows if only is None else only:
        try:
            out.append((row, *waits(row, rows, known, kept, after), record_of(row, known)))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
            out.append((row, f"something that can't be read ({type(e).__name__}: {str(e)[:80]})", "", None))
    return out


def run():
    if not settings()["on"] or cmux_age() < SETTLE:
        return
    left = MOST
    for row, wait, why, record in survey():
        if wait or not left:
            continue
        try:
            stop = shut(row, why, record, by_itself=True)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
            stop = f"{type(e).__name__}: {str(e)[:160]}"
            print(f"{datetime.now():%Y-%m-%d %H:%M:%S} not closed: {row['session'][:8]}: {stop}", flush=True)
        if not stop:
            left -= 1
            print(f"{datetime.now():%Y-%m-%d %H:%M:%S} closed {row['session'][:8]}: {why.split(chr(34))[-1].strip()}", flush=True)


# ---- commands -------------------------------------------------------------------------------------------------------------------

def pick(what, found, name):
    """The one entry that `what` means: a session id or its beginning, or part of a name."""
    hits = [e for e in found if len(what) > 5 and e["session"].startswith(what)] or [e for e in found if what.lower() in name(e).lower()]
    if len({e["session"] for e in hits}) != 1:
        sys.exit((f"{len(hits)} chats match" if hits else "No chat matches") + f' "{what}".' + "".join(f"\n  {e['session'][:8]}  {name(e)}" for e in hits))
    return hits[-1]


def claude_command(config):
    """How this login of Claude Code starts: `claude`, its own launcher claude-<name>, or `claude` with its settings folder."""
    if not config or os.path.realpath(config) == os.path.realpath(reader.home(".claude")):
        return ["env", "-u", "CLAUDE_CONFIG_DIR", "claude"]
    name = re.sub(r"^\.", "", os.path.basename(config))
    return [name] if shutil.which(name) else ["env", f"CLAUDE_CONFIG_DIR={config}", "claude"]


def open_tab(folder, command, focus):
    """A new tab with this command, in the workspace that already has tabs for the folder, or else in a new one."""
    shown = ["--focus", "true" if focus else "false"]
    best = next((r["ws"] for r in reader.chats() if os.path.realpath(r["folder"]) == os.path.realpath(folder)), "")
    if best:
        return reader.cmux("new-surface", "--workspace", best, "--working-directory", folder, "--command", command, *shown)
    return reader.cmux("new-workspace", "--name", os.path.basename(folder) or folder, "--cwd", folder, "--command", command, *shown)


def reopen(what):
    me = caller()
    past = entries("closed.jsonl")
    entry = past[-int(what)] if what.isdigit() and 0 < int(what) <= min(len(past), 999) else pick(what, past, lambda e: e["name"])
    if any(r["session"] == entry["session"] for r in reader.chats()):
        sys.exit(f"It is open already: {entry['name']}")
    if not os.path.isdir(entry["folder"]):
        sys.exit(f"Its folder is gone, and a chat opens only in its own folder: {entry['folder']}")
    if not reader.claim(entry["session"]):
        sys.exit("It is being opened already.")
    words = [*claude_command(entry.get("home")), "--resume", entry["session"]] if entry["agent"] == "claude" else ["codex", "resume", entry["session"]]
    reader.note_closed(entry["session"], closed=False)
    open_tab(entry["folder"], shlex.join(words), focus=not me)
    print(f"Opened again: {entry['name']}. It starts with your agent's usual permission settings, and closes again once it is finished and unused.")


def caller():
    """The session of the agent that runs this command, or "" for a person in a terminal. Raises when it can't tell which agent it is."""
    if os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return os.environ["CLAUDE_CODE_SESSION_ID"]
    table = {p[0]: p[1:] for p in (line.split(None, 2) for line in reader.ps("-axo", "pid=,ppid=,comm=")) if len(p) == 3}
    pid, by_pid = str(os.getpid()), {str(r["pid"]): r["session"] for r in reader.chats(ask_cmux=False)}
    while pid in table:
        if pid in by_pid:
            return by_pid[pid]
        if os.path.basename(table[pid][1].strip()) in reader.AGENTS.values():
            sys.exit("An agent runs this command, and it can't be told which chat that is. Nothing was done.")
        pid = table[pid][0]
    return ""


def close(what):
    me, rows, known = caller(), reader.chats(), records()
    row = pick(what, rows, title)
    record = record_of(row, known)
    if me and (not record or record["opener"].get("session") != me):
        sys.exit("Not closed: an agent may close only a chat that it opened itself.")
    if me and only_agents(row, record):
        sys.exit(f"Not closed: {only_agents(row, record)}.")
    stop = resting(row) or shut(row, "closed by the chat that opened it" if me else "you closed it", record)
    sys.exit(f"Not closed: {stop}.") if stop else print(f"Closed: {title(row)}")


def show():
    found, now = survey(), settings()
    for row, wait, why, _ in found:
        print(f"{title(row)}  ({row['agent']}, {row['session'][:8]})\n    " + (f"stays: {wait}" if wait else f"would close: {why}"))
    after = "never by age" if now["after"] is None else f"after {now['after']:g} hours without use"
    print(f"{len(found)} open. " + (f"Closing by itself is on, {after}." if now["on"] else "Closing by itself is off. Turn it on: child-chats on"))


def main(a):
    command, rest = (a[0] if a else "list"), " ".join(a[1:])
    if command == "run":
        with reader.locked("child-chats", wait=False):
            run()
    elif command == "list" and not rest:
        show()
    elif command in ("on", "off") and not rest:
        reader.save(state("settings.json"), {**settings(), "on": command == "on"})
        print(f"Closing by itself is {command}.")
    elif command == "after" and re.fullmatch(r"never|\d+(?:\.\d+)?", rest):
        reader.save(state("settings.json"), {**settings(), "after": None if rest == "never" else float(rest)})
        print("Your own chats stay open." if rest == "never" else f"A finished chat closes after {float(rest):g} hours without use.")
    elif command == "closed" and (not rest or rest.isdigit()):
        for i, e in enumerate(reversed(entries("closed.jsonl")[-int(rest or 20):]), 1):
            print(f"{i:>3}. {e['name']}  ({e['agent']}, {e['session'][:8]}, {e['folder'].replace(reader.home(''), '~/')})\n     {e['at'].replace('T', ' ')}: {e['why']}. {e['line']}")
    elif command == "reopen" and rest:
        reopen(rest)
    elif command == "close" and rest:
        with reader.locked("child-chats"):
            close(rest)
    elif command in ("keep", "unkeep") and rest:
        row = pick(rest, reader.chats(), title)
        note("kept.jsonl", {"session": row["session"], "name": title(row), "at": int(time.time()), "kept": command == "keep"})
        print(f"{'Stays open' if command == 'keep' else 'May close again'}: {title(row)}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except BlockingIOError:
        pass  # the last pass still runs
    except (OSError, subprocess.SubprocessError) as e:
        sys.exit(f"{datetime.now():%Y-%m-%d %H:%M:%S} {e}")
