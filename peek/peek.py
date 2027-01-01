#!/usr/bin/env python3
"""What the hover preview can't do itself: read a chat's last reply, close its tab, open a closed chat again. Prints one line of JSON.

  peek.py reply <transcript> <agent>
  peek.py find <tab>                          the transcript of a tab for which cmux names none
  peek.py close <workspace> <tab> asked       you were asked and said yes
  peek.py close <workspace> <tab> <transcript> <agent> <time of the reply on show>     only while that is still the end of the chat
  peek.py reopen <agent:session>
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
try:
    import reader
except ImportError:  # run from a clone
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "shared"))
    import reader

CLOSED = ".local/state/agent-launcher/peek/closed.json"  # how to open again what this closed
REFUSED = "cmux refused. Set Socket Control Mode to Automation in its settings."


def name_of(agent):
    return reader.AGENTS.get(agent, agent)  # a sidebar says "antigravity"


def reply(path, agent):
    turn = reader.last_turn(path, name_of(agent))
    return {"at": turn["reply_at"], "text": turn["reply"], "you": reader.plain(turn["you"], 1000)}


def find(surface):
    row = next((r for r in reader.chats(ask_cmux=False) if r["surface"] == surface.upper()), None)
    return {"path": row["path"], "agent": row["agent"], "session": row["session"]} if row and row["path"] else {}


def stops(row, path, agent, at):
    """What to ask before this chat closes, or "" when one click is enough. What can't be read is a reason to ask."""
    turn = reader.last_turn(path, name_of(agent))
    if not turn["text"] or abs(turn["reply_at"] - float(at)) > 1:
        return "It went on since. Close anyway?"
    if not row or not row["path"] or os.path.realpath(row["path"]) != os.path.realpath(path):
        return "Another chat may be in this tab. Close anyway?"
    box = reader.message_box(row["surface"])
    return "" if box == "empty" else "Unsent text in its box. Close anyway?" if box == "draft" else "Its message box can't be read. Close anyway?"


def close(workspace, surface, *read):
    # An id that cmux can't read means "the open chat" to it, so nothing but a whole id goes there.
    ws, tab = str(uuid.UUID(workspace)).upper(), str(uuid.UUID(surface)).upper()

    def there():
        return [s["id"].upper() for s in reader.rpc("surface.list", workspace_id=ws)["surfaces"]]
    if tab not in there():
        return {"error": "This tab isn't there any more."}
    row = next((r for r in reader.chats() if r["surface"] == tab), None)
    if read != ("asked",):
        question = stops(row, *read)
        if question:
            return {"ask": question}
    if row:
        reader.note_closed(row["session"])
        kept = reader.load(reader.home(CLOSED)) or {}
        kept[f"{row['agent']}:{row['session']}"] = {"folder": row["folder"], "home": row["home"]}
        reader.save(reader.home(CLOSED), dict(list(kept.items())[-50:]))
    try:
        now = there()  # an answer that can't be read raises: it must never pass for "the only tab"
        if tab not in now:
            raise reader.CmuxError("not_found: the tab moved")
        if len(now) > 1:  # force: cmux refuses a tab with a program in it otherwise. The sidebar's own X does the same.
            reader.rpc("surface.close", surface_id=tab, workspace_id=ws, force=True)
        else:  # cmux keeps the last tab of a workspace
            reader.rpc("workspace.close", workspace_id=ws, force=True)
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        if row:
            reader.note_closed(row["session"], closed=False)
        raise
    return {"closed": True}


def reopen(key):
    agent, session = key.split(":", 1)
    agent = name_of(agent)
    was = (reader.load(reader.home(CLOSED)) or {}).get(f"{agent}:{session}")
    if not was or not reader.SAFE_ID.fullmatch(session) or not os.path.isdir(was["folder"]):
        return {"error": "Can't open it again from here. Use your agent's resume command."}
    if any(r["session"] == session for r in reader.chats()) or not reader.claim(session):
        return {"error": "It is open already."}
    config = was.get("home") or ""
    if agent == "claude" and config and os.path.realpath(config) != os.path.realpath(reader.home(".claude")):
        launcher = re.sub(r"^\.", "", os.path.basename(config))
        words = [launcher] if shutil.which(launcher) else ["env", f"CLAUDE_CONFIG_DIR={config}", "claude"]
    else:
        words = ["env", "-u", "CLAUDE_CONFIG_DIR", "claude"] if agent == "claude" else [agent]
    words += {"claude": ["--resume"], "codex": ["resume"], "agy": ["--conversation"], "grok": ["--resume"]}[agent] + [session]
    reader.note_closed(session, closed=False)
    ws = next((r["ws"] for r in reader.chats() if os.path.realpath(r["folder"]) == os.path.realpath(was["folder"])), "")
    place = ["new-surface", "--workspace", ws, "--working-directory"] if ws else ["new-workspace", "--name", os.path.basename(was["folder"]) or "~", "--cwd"]
    reader.cmux(*place, was["folder"], "--command", shlex.join(words), "--focus", "true")
    return {"opened": True}


if __name__ == "__main__":
    command, *rest = sys.argv[1:] or [""]
    try:
        out = {"reply": reply, "find": find, "close": close, "reopen": reopen}[command](*rest)
    except reader.CmuxError as e:
        out = {"error": "This tab isn't there any more." if "not_found" in str(e) else REFUSED if re.search("access|denied|refused|socket|permission|automation", str(e), re.I) else str(e)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
        out = {"error": f"{type(e).__name__}: {e}"}
    print(json.dumps(out, ensure_ascii=False))
