#!/usr/bin/env python3
"""Tell the sidebars what the last line of each chat says: Needs you, Running, Waiting, Safe to close.

A cmux sidebar is one JavaScript file and can't read others, so the answer goes into the file itself: this rewrites the line
`const FEED = ...;` in each sidebar that sidebars/build.sh built, and cmux reloads a sidebar whose file has changed. lib.js checks every
entry against what cmux says at that moment, so an old one never counts.

  closing_lines.py run      one pass (the LaunchAgent does this every 15 seconds)
  closing_lines.py show     print what each open chat's last line says, and change nothing
  closing_lines.py clear    take everything out of the sidebars again

It reads transcripts and writes only those sidebar files, which then quote your chats: they stay in ~/.config/cmux/sidebars, readable by
you alone. It asks cmux nothing that needs a setting, and sends nothing anywhere.
"""
import json
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
try:
    import reader
except ImportError:  # run from a clone
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "shared"))
    import reader

BUILT = "// Built from cmux-agent-chats/sidebars/src by build.sh. Edit there, not here."
NAMES = ("chats-projects.js", "chat-details.js", "chats-details.js")
LINE = re.compile(r"^const FEED = (.*);$", re.M)
STALLED = 6 * 3600   # "Running:", and nothing written for this long
WAITED = 24 * 3600   # "Waiting:", the same
LONG, SHORT = 240, 160  # letters of a line that needs you, and of any other


def folder():
    return os.environ.get("CMUX_SIDEBARS_DIR") or reader.home(".config/cmux/sidebars")


def kind_of(row, turn, now):
    """(the sidebar's word for the chat, the line beside it). The words are in the README of the sidebars."""
    said, words = reader.closing(turn["text"])
    quiet = now - turn["changed"]
    if row["state"] == "question":
        return "prompt", "An open question or permission prompt"
    if turn["error"]:
        return "stopped", "Stopped: " + turn["error"]
    if not turn["text"]:
        return ("working" if row["state"] in ("working", "background") and not turn["over"] else "unknown"), ""
    if said == "asks":
        return ("asked" if row["state"] in ("working", "background") else "asks"), words
    if row["state"] == "working" and row["agent"] == "claude":
        return "working", ""
    if said == "running":
        return ("stalled", "Stalled: " + words) if quiet > STALLED else ("running", words)
    if said == "waiting":
        return ("stalled", "Stalled: " + words) if quiet > WAITED else ("waiting", words)
    return ("done", words) if said == "done" else ("unknown", "")


def look(rows, now=None):
    """{tab id: entry} for these open chats."""
    now, found = now or time.time(), {}
    for row in rows:
        try:
            turn = reader.last_turn(row["path"], row["agent"]) if row["path"] else None
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            turn = None  # an unreadable transcript: the sidebar goes by cmux's own state
        if not turn:
            continue
        kind, words = kind_of(row, turn, now)
        entry = {"id": row["session"], "name": row["name"], "kind": kind, "why": reader.plain(words, LONG if kind in ("prompt", "asks", "asked", "stopped", "stalled") else SHORT),
                 "at": int(turn["at"] or turn["changed"]) if words else 0}
        # cmux can miss the end of a turn (Esc sends no Stop hook) and then says "working" for good. The agent's own files know better.
        if row["state"] == "idle" if row["agent"] == "claude" else row["agent"] == "codex" and turn["over"]:
            entry["settled"] = True
        for key, value in (("you", reader.plain(turn["you"], LONG)), ("youAt", int(turn["you_at"])), ("replyAt", int(turn["reply_at"])), ("replyText", reader.plain(turn["reply"], 280))):
            if value:
                entry[key] = value
        found[row["surface"]] = entry
    return found


def links(rows):
    """Workspace folders that are links, with their real path, so that a project goes by its folder's real name."""
    return {f: os.path.realpath(f) for f in {r["folder"] for r in rows} if f and os.path.islink(f)}


def sidebars():
    for name in NAMES:
        path = os.path.join(folder(), name)
        try:
            if os.path.islink(path):
                continue
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        if text.startswith(BUILT + "\n") and LINE.search(text):
            yield path, text


def replace(path, feed):
    """In one step and from outside the folder that cmux watches. The file is read again here, because a build may have replaced it since; left
    alone when that happens right now."""
    before = os.stat(path)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    hit = LINE.search(text)
    if not text.startswith(BUILT + "\n") or not hit:
        return False
    new = text[:hit.start()] + f"const FEED = {json.dumps(feed, sort_keys=True)};" + text[hit.end():]
    staged = os.path.join(os.path.dirname(os.path.dirname(path)), f".{os.path.basename(path)}.{os.getpid()}.tmp")
    try:
        with open(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(new)
        after = os.stat(path)
        if (after.st_ino, after.st_mtime_ns) != (before.st_ino, before.st_mtime_ns):
            return False
        os.replace(staged, path)
        return True
    finally:
        if os.path.exists(staged):
            os.remove(staged)


REFRESH = 240  # lib.js trusts a reading for five minutes once cmux has seen new activity


def run():
    """Names of the sidebars that were rewritten. Each write reloads a sidebar, so only when something changed, or the reading gets old."""
    found = list(sidebars())
    if not found:
        return []
    read = math.floor(time.time())
    rows = reader.chats(ask_cmux=False)
    feed = {"read": read, "checked": read, "chats": look(rows), "folders": links(rows)}
    done = []
    for path, text in found:
        try:
            old = json.loads(LINE.search(text)[1]) or {}
        except ValueError:
            old = {}
        same = all(old.get(k) == feed[k] for k in ("chats", "folders"))
        if same and read - old.get("read", 0) < REFRESH:
            continue
        if replace(path, feed):
            done.append(os.path.basename(path))
    return done


def clear():
    return [os.path.basename(path) for path, text in sidebars() if LINE.search(text)[1] != "null" and replace(path, None)]


def main(a):
    command = a[0] if a else ""
    if command == "run":
        with reader.locked("closing-lines", wait=False):
            run()
    elif command == "show":
        for entry in sorted(look(reader.chats(ask_cmux=False)).values(), key=lambda e: e["kind"]):
            print(f"{entry['kind']:<8} {entry['name'] or entry['id'][:8]}: {entry['why'] or '-'}")
    elif command == "clear":
        print("Cleared: " + (", ".join(clear()) or "nothing to clear"))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except BlockingIOError:
        pass  # the last pass still runs
    except OSError as e:
        sys.exit(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {e}")
