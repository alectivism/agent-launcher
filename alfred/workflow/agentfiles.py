#!/usr/bin/env python3
"""List past coding-agent chats from each agent's own session files, for people who don't run cmux.

Standard library only, Python 3.9. Candidates are found with stat alone, then only the newest few
are read, each read bounded. Nothing is written and nothing is sent anywhere.
"""
import json
import os
import re
import urllib.parse

TEMP_DIRS = ("/private/tmp/", "/tmp/", "/private/var/folders/", "/var/folders/")
TEMP_SLUGS = ("-private-var-", "-var-folders-", "-private-tmp", "-tmp-")  # Claude's folder names for temp dirs
SESSION_ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{7,79}")
HEAD = 300 * 1024
TAIL = 2 * 1024 * 1024
INDEX_TAIL = 5 * 1024 * 1024
AGY_INDEX = 20 * 1024 * 1024
REPLY_MAX = 4000  # characters kept of the last prompt and the last reply


def short(text, n=80):
    text = " ".join(re.sub(r"</?[A-Za-z_][\w-]*(?: [^>]*)?>|[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", " ", text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _title(text):
    """A title or prompt fit to show, or "" for a harness tag, an empty text or anything that isn't text."""
    if not isinstance(text, str) or text.lstrip().startswith("<"):
        return ""
    return short(text)


# ---------- bounded reading

def _scan(path):
    try:
        with os.scandir(path) as entries:
            return list(entries)
    except OSError:
        return []


def _mtime(path):
    """The time a regular file was changed, or None when there is no such file."""
    try:
        return os.stat(path).st_mtime if os.path.isfile(path) else None
    except (OSError, ValueError):
        return None


def _head(path, cap=HEAD):
    """Whole lines from the start of a file."""
    with open(path, "rb") as f:
        data = f.read(cap + 1)
    lines = data[:cap].decode("utf-8", "replace").split("\n")
    return lines[:-1] if len(data) > cap else lines


def _tail(path, cap=TAIL):
    """Whole lines from the end of a file."""
    with open(path, "rb") as f:
        start = max(0, f.seek(0, os.SEEK_END) - cap)
        f.seek(max(0, start - 1))  # one byte earlier, so a cut on a line break loses nothing
        lines = f.read(cap + 1).decode("utf-8", "replace").split("\n")
    return lines[1:] if start else lines


def _records(lines):
    for line in lines:
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(record, dict):
            yield record


def _dict(value):
    return value if isinstance(value, dict) else {}


def _json_file(path, cap=HEAD):
    """A small JSON object from a file, {} when it is missing, too big or not one."""
    try:
        if _mtime(path) is None or os.path.getsize(path) > cap:
            return {}
        with open(path, "rb") as f:
            return _dict(json.loads(f.read(cap).decode("utf-8", "replace")))
    except (OSError, ValueError, RecursionError):
        return {}


def _inside(cwd, folders):
    real = os.path.realpath(cwd)
    return any(p == f or p.startswith(f.rstrip("/") + "/") for f in folders for p in (cwd, real))


# ---------- Claude Code

def _claude_files(home, env, folders):
    root = os.path.join(env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"), "projects")
    wanted = [re.sub(r"[^A-Za-z0-9]", "-", f.rstrip("/")) for f in folders]
    for project in _scan(root):
        # A temp folder's chats are read only when it is (inside) a configured folder.
        if any(s in project.name for s in TEMP_SLUGS) and not any(project.name.startswith(w) for w in wanted):
            continue
        for entry in _scan(project.path):
            if entry.name.endswith(".jsonl"):
                yield _mtime(entry.path), entry.name[:-6], entry.path


def _claude_prompt(record):
    message = _dict(record.get("message"))
    if record.get("type") != "user" and message.get("role") != "user":
        return ""
    if record.get("isMeta") or record.get("isSidechain") or record.get("isCompactSummary"):
        return ""
    content = message.get("content")
    blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
    for block in blocks:
        text = _title(_dict(block).get("text")) if _dict(block).get("type") == "text" else ""
        if text and not text.startswith("Caveat:"):
            return text
    return ""


def _custom_title(lines):
    """The newest name given to a Claude chat in these lines."""
    for line in reversed(lines):
        if '"custom-title"' in line:
            for record in _records([line]):
                if record.get("type") == "custom-title" and _title(record.get("customTitle")):
                    return _title(record["customTitle"])
    return ""


def _claude_read(path, _):
    head = _head(path)
    cwd = prompt = ""
    for record in _records(head):
        if record.get("entrypoint") == "sdk-cli":
            return None
        cwd = cwd or record.get("cwd")
        prompt = prompt or _claude_prompt(record)
        if cwd and prompt:
            break
    title = _custom_title(_tail(path)) if os.path.getsize(path) > HEAD else ""
    return cwd, title or _custom_title(head) or prompt


# ---------- Codex

def _codex_root(home, env):
    return env.get("CODEX_HOME") or os.path.join(home, ".codex")


def _codex_files(home, env, folders):
    level = [os.path.join(_codex_root(home, env), "sessions")]
    for _ in range(3):  # year, month, day
        level = [e.path for d in level for e in _scan(d) if e.is_dir()]
    for day in level:
        for entry in _scan(day):
            if entry.name.startswith("rollout-") and entry.name.endswith(".jsonl"):
                yield _mtime(entry.path), entry.name[:-6][-36:], entry.path


def _codex_names(home, env):
    path = os.path.join(_codex_root(home, env), "session_index.jsonl")
    names = {}
    if _mtime(path) is not None:
        for record in _records(_tail(path, INDEX_TAIL)):
            if isinstance(record.get("id"), str):
                names[record["id"]] = record.get("thread_name")
    return names


def _codex_peek(path, folders):
    """Whether line 1 says this is a chat to list. Scripted and subagent runs far outnumber chats,
    so they are turned away here without counting against the number of files read."""
    with open(path, "rb") as f:
        line = f.readline(HEAD).decode("utf-8", "replace")
    meta = _dict(next(_records([line]), {}).get("payload"))
    cwd = meta.get("cwd")
    return (meta.get("source") in ("cli", "vscode") and isinstance(cwd, str)
            and (not (cwd + "/").startswith(TEMP_DIRS) or _inside(cwd, folders)))


def _codex_read(path, sid, names):
    records = _records(_head(path))
    first = next(records, {})
    meta = _dict(first.get("payload"))
    if first.get("type") != "session_meta" or meta.get("id") != sid or meta.get("source") not in ("cli", "vscode"):
        return None
    title = _title(names.get(sid))
    for record in () if title else records:
        payload = _dict(record.get("payload"))
        if record.get("type") != "response_item" or payload.get("type") != "message" or payload.get("role") != "user":
            continue
        for block in payload.get("content") or []:
            text = _dict(block).get("text") if _dict(block).get("type") == "input_text" else None
            if not title and isinstance(text, str) and not text.lstrip().startswith("# AGENTS.md"):
                title = _title(text)  # _title drops <environment_context>, <user_instructions> and other tags
        if title:
            break
    return meta.get("cwd"), title


# ---------- Antigravity

def _agy_files(home, env, folders):
    root = os.path.join(home, ".gemini", "antigravity-cli")
    index = _json_file(os.path.join(root, "cache", "conversation_metadata.json"), AGY_INDEX)
    for sid, chat in _dict(index.get("conversations")).items():
        if SESSION_ID.fullmatch(sid):  # checked before it becomes part of a path
            log = os.path.join(root, "brain", sid, ".system_generated", "logs", "transcript_full.jsonl")
            yield _mtime(log), sid, chat


def _agy_read(chat, _):
    summary = _dict(_dict(chat).get("summary"))
    if summary.get("Internal") or summary.get("Cloud") or chat.get("is_internal"):
        return None
    uris = summary.get("WorkspaceURIs")
    if not uris or not uris[0].startswith("file://"):
        return None
    return urllib.parse.unquote(uris[0][7:]), _title(summary.get("Title")) or _title(summary.get("Preview"))


# ---------- Grok

def _newest(folder):
    """The time of the newest file directly in a folder, or None when it has none."""
    return max((t for t in (_mtime(e.path) for e in _scan(folder)) if t is not None), default=None)


def _grok_files(home, env, folders):
    root = os.path.join(home, ".grok")
    logs = {}
    for project in _scan(os.path.join(root, "agent-host", "projects")):
        for entry in _scan(os.path.join(project.path, "agent-transcripts")):
            t = _newest(entry.path)
            if t is not None:
                logs[entry.name] = max(t, logs.get(entry.name, 0))
    for entry in _scan(os.path.join(root, "agent-host", "sessions")):
        meta = os.path.join(entry.path, "meta.json")
        t = _mtime(meta)
        if t is not None:
            yield logs.get(entry.name, t), entry.name, (meta, None)
    for group in _scan(os.path.join(root, "sessions")):  # older layout
        for entry in _scan(group.path):
            if entry.is_dir():
                yield _newest(entry.path), entry.name, (entry.path, urllib.parse.unquote(group.name))


def _grok_read(source, _):
    path, cwd = source
    if cwd is not None:
        return cwd, _title(_json_file(os.path.join(path, "summary.json")).get("title"))
    meta = _json_file(path)
    paths = meta.get("workspacePaths")
    return (paths[0], _title(meta.get("title"))) if isinstance(paths, list) and paths else None


# ---------- all agents

def _agent_chats(agent, files, read, budget, folders, peek=None):
    """One agent's chats: sort what `files` found by time, then read at most the newest `budget` of them.
    A candidate `peek` turns away doesn't count."""
    candidates = sorted((c for c in files if c[0] is not None and SESSION_ID.fullmatch(c[1])),
                        key=lambda c: c[0], reverse=True)
    for ts, sid, source in candidates:
        if budget <= 0:
            break
        try:
            if peek and not peek(source, folders):
                continue
            budget -= 1
            found = read(source, sid)
            if not found:
                continue
            cwd, title = found
            if not isinstance(cwd, str) or not os.path.isabs(cwd):
                continue
            cwd.encode("utf-8")  # a lone surrogate would break whoever saves or prints the list
            if (cwd.rstrip("/") + "/").startswith(TEMP_DIRS) and not _inside(cwd, folders):
                continue
        except Exception:  # one unreadable file never costs the whole list
            continue
        yield {"key": f"{agent}:{sid}", "agent": agent, "id": sid, "cwd": cwd,
               "title": title or "Untitled chat", "ts": float(ts)}


def recent_chats(limit=100, folders=(), home=None, env=None):
    """Past chats of all four agents, newest first. `folders` are project folders whose chats are kept
    even when they are inside a temporary folder."""
    home = home or os.path.expanduser("~")
    env = os.environ if env is None else env
    folders = tuple(folders)
    limit = max(0, limit)
    try:
        names = _codex_names(home, env)
    except Exception:
        names = {}
    agents = (("claude", _claude_files, _claude_read, limit * 2, None),
              ("codex", _codex_files, lambda path, sid: _codex_read(path, sid, names), limit * 2, _codex_peek),
              ("agy", _agy_files, _agy_read, limit * 2, None),
              ("grok", _grok_files, _grok_read, limit * 20, None))  # its files are tiny
    chats = {}
    for agent, files, read, budget, peek in agents:
        try:
            for chat in _agent_chats(agent, files(home, env, folders), read, budget, folders, peek):
                chats.setdefault(chat["key"], chat)  # newest first, so a repeated id keeps its newest
        except Exception:  # one agent's unexpected layout never hides the others
            continue
    return sorted(chats.values(), key=lambda c: c["ts"], reverse=True)[:limit]


# ---------- the last prompt and reply of one chat

def _block_text(content, kind, skip=()):
    """The text blocks of one `kind` in a message, joined with blank lines. `skip` drops blocks by how they start."""
    blocks = [{"type": kind, "text": content}] if isinstance(content, str) else content
    texts = (b.get("text") for b in map(_dict, blocks if isinstance(blocks, list) else []) if b.get("type") == kind)
    return "\n\n".join(t.strip() for t in texts
                       if isinstance(t, str) and t.strip() and not (skip and t.lstrip().startswith(skip)))


def _claude_turns(records):
    last_id = said = None
    for record in records:
        kind, message = record.get("type"), _dict(record.get("message"))
        if record.get("isSidechain") or record.get("isMeta") or record.get("isCompactSummary"):
            continue
        if kind == "user":
            yield "user", _block_text(message.get("content"), "text", ("<", "Caveat:"))
        elif kind == "assistant":
            text = _block_text(message.get("content"), "text")
            if not text or (message.get("model") == "<synthetic>" and text == "No response requested."):
                continue
            mid = message.get("id")
            # Claude Code writes one line per block, so one message can span several lines
            said = said + "\n\n" + text if mid and mid == last_id else text
            last_id = mid
            yield "reply", said


def _codex_turns(records):
    for record in records:
        payload = _dict(record.get("payload"))
        if record.get("type") != "response_item" or payload.get("type") != "message":
            continue
        if payload.get("role") == "assistant":
            yield "reply", _block_text(payload.get("content"), "output_text")
        elif payload.get("role") == "user":
            yield "user", _block_text(payload.get("content"), "input_text", ("<", "# AGENTS.md"))


def _agy_turns(records):
    for record in records:
        content = record.get("content")
        if not isinstance(content, str):
            continue
        if record.get("type") == "PLANNER_RESPONSE":
            yield "reply", content
        elif record.get("type") == "USER_INPUT":
            found = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", content, re.S)
            yield "user", found.group(1) if found else ""


def _grok_turns(records):
    for record in records:
        role = record.get("role")
        text = _block_text(_dict(record.get("message")).get("content"), "text")
        if role == "assistant":
            yield "reply", text
        elif role == "user":
            found = re.search(r"<user_query>(.*?)</user_query>", text, re.S)
            yield "user", found.group(1) if found else "" if text.startswith("<") else text


def _claude_session(sid, cwd, home, env):
    root = os.path.join(env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"), "projects")
    if cwd:  # the folder named after the chat's working directory, before looking through all of them
        path = os.path.join(root, re.sub(r"[^A-Za-z0-9]", "-", cwd), sid + ".jsonl")
        if _mtime(path) is not None:
            return path
    paths = (os.path.join(project.path, sid + ".jsonl") for project in _scan(root))
    return next((p for p in paths if _mtime(p) is not None), None)


def _codex_session(sid, cwd, home, env):
    def walk(folder, depth):  # year, month, day, newest first
        for entry in sorted(_scan(folder), key=lambda e: e.name, reverse=True):
            if depth:
                if entry.is_dir():
                    found = walk(entry.path, depth - 1)
                    if found:
                        return found
            elif entry.name.startswith("rollout-") and entry.name.endswith(f"-{sid}.jsonl") and entry.is_file():
                return entry.path
        return None
    return walk(os.path.join(_codex_root(home, env), "sessions"), 3)


def _agy_session(sid, cwd, home, env):
    return os.path.join(home, ".gemini", "antigravity-cli", "brain", sid, ".system_generated", "logs",
                        "transcript_full.jsonl")


def _grok_session(sid, cwd, home, env):
    projects = _scan(os.path.join(home, ".grok", "agent-host", "projects"))
    paths = (os.path.join(p.path, "agent-transcripts", sid, sid + ".jsonl") for p in projects)
    return next((p for p in paths if _mtime(p) is not None), None)


REPLY_SOURCES = {"claude": (_claude_session, _claude_turns), "codex": (_codex_session, _codex_turns),
                 "agy": (_agy_session, _agy_turns), "grok": (_grok_session, _grok_turns)}


def last_reply(agent, sid, cwd="", home=None, env=None):
    """(the last prompt, the last reply) of one chat, from the end of its session file; "" for what isn't found."""
    home = home or os.path.expanduser("~")
    env = os.environ if env is None else env
    last = {"user": "", "reply": ""}
    try:
        if agent not in REPLY_SOURCES or not SESSION_ID.fullmatch(sid):  # checked before it becomes part of a path
            return "", ""
        find, turns = REPLY_SOURCES[agent]
        path = find(sid, cwd, home, env)
        if not path or _mtime(path) is None:
            return "", ""
        for who, text in turns(_records(_tail(path))):
            # no control characters or lone surrogates: the text goes to JSON, a file and the clipboard
            text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]", "", text).strip()
            if text:
                last[who] = text[:REPLY_MAX]
    except Exception:  # an unreadable or unexpected file just has nothing to show
        return "", ""
    return last["user"], last["reply"]
