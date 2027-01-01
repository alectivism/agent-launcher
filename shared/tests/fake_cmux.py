#!/usr/bin/python3
"""A stand-in for cmux, and a home folder of its own for each test. No test ever reaches the real cmux, or the chats in it.

`FakeCmux(folder)` puts a program called cmux into `folder`. Its tabs are in state.json beside it, and calls.jsonl has every command it was
given. `Sandbox` is the test case the suites build on: HOME is a fresh temporary folder, CMUX_BIN and the first PATH entry are the stand-in, and
a command that is not on the short list in `harmless` fails the test instead of running.
"""
import atexit
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
real_run = subprocess.run
COMPILED = []  # a folder for Python's compiled files, shared by all tests: a fresh HOME would make every program compile the library again
# Stand-ins that only write down that they were called. launchctl also remembers which jobs it was given.
STUB = '#!/bin/sh\necho "$(basename "$0") $*" >> "$(dirname "$0")/stubs.log"\n'
LAUNCHCTL = STUB + """jobs="$(dirname "$0")/jobs"; mkdir -p "$jobs"
case $1 in
  print) [ -e "$jobs/$(basename "$2")" ] ;;
  bootstrap) touch "$jobs/$(basename "$3" .plist)" ;;
  bootout) rm -f "$jobs/$(basename "$2")" ;;
esac
"""


def compiled():
    if not COMPILED:
        COMPILED.append(tempfile.mkdtemp(prefix="agent-launcher-pyc-"))
        atexit.register(shutil.rmtree, COMPILED[0], ignore_errors=True)
    return COMPILED[0]


def uid():
    return str(uuid.uuid4()).upper()


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(at % 1 * 1000):03d}Z"


# ---- the program ----------------------------------------------------------------------------------------------------------------

def name_of(argv):
    """("the command or rpc method", its words without cmux's own options)."""
    words = list(argv)
    while words and words[0] in ("--json", "--id-format"):
        del words[:2 if words[0] == "--id-format" else 1]
    if not words:
        return "", []
    if words[0] in ("rpc", "agent", "workspace") and len(words) > 1:
        return words[1] if words[0] != "workspace" else "workspace " + words[1], words[2:]
    return words[0], words[1:]


def option(words, name):
    return words[words.index(name) + 1] if name in words else ""


def work(state, name, words):
    """(exit code, output, error) of one command, changing `state`."""
    spaces = [ws for w in state["windows"] for ws in w["workspaces"]]
    given = json.loads(words[0]) if words and words[0].startswith("{") else {}

    def space(key):
        return next((ws for ws in spaces if key and key.upper() in (ws["id"].upper(), ws["ref"].upper())), None)

    def held(ws):
        return [s for p in ws["panes"] for s in p["surfaces"]]

    def add(ws, folder, command):
        state["next"] += 1
        made = {"id": uid(), "ref": f"surface:{state['next']}", "type": "terminal", "title": "", "tty": f"ttys{state['next']:03d}", "requested_working_directory": folder, "command": command}
        ws["panes"][0]["surfaces"].append(made)
        return made

    if name in ("tree", "system.tree"):
        return 0, json.dumps({"windows": state["windows"]}), ""
    if name == "identify":
        return 0, json.dumps({"focused": {"surface_ref": state["front"]} if state["front"] else None}), ""
    if name == "surface.input_state":
        return 0, json.dumps(state["boxes"].get(given["surface_id"], {"agent": None, "state": "unknown"})), ""
    if name == "inbox":
        return 0, json.dumps({"messages": state["inbox"].get(option(words, "--surface"), [])}), ""
    if name == "surface.list":
        ws = space(given["workspace_id"])
        return (0, json.dumps({"surfaces": held(ws)}), "") if ws else (1, "", "no such workspace")
    if name == "surface.close":
        ws = space(given["workspace_id"])
        if not given.get("force"):
            return 1, "", "a process runs in it"
        if len(held(ws)) < 2:
            return 1, "", "cmux keeps the last tab of a workspace"
        if not state["stuck"]:
            for p in ws["panes"]:
                p["surfaces"] = [s for s in p["surfaces"] if s["id"] != given["surface_id"]]
        return 0, "{}", ""
    if name == "workspace.close":
        if not state["stuck"]:
            for w in state["windows"]:
                w["workspaces"] = [ws for ws in w["workspaces"] if ws["id"] != given["workspace_id"]]
        return 0, "{}", ""
    if name == "surface.resume.get":
        return 0, json.dumps({"restore_record": state["records"].get(given["surface_id"], {})}), ""
    if name == "new-surface":
        ws = space(option(words, "--workspace"))
        made = add(ws, option(words, "--working-directory"), option(words, "--command"))
        return 0, f"OK {made['ref']} ({made['id']}) {ws['ref']}\n", ""
    if name == "new-workspace":
        state["next"] += 1
        ws = {"id": uid(), "ref": f"workspace:{state['next']}", "title": option(words, "--name"), "panes": [{"surfaces": []}]}
        state["windows"][0]["workspaces"].append(ws)
        add(ws, option(words, "--cwd"), option(words, "--command"))
        return 0, f"OK {ws['ref']} ({ws['id']})\n", ""
    if name in ("send", "rename-tab", "sidebar"):
        return 0, "OK\n", ""
    return 2, "", f"the stand-in for cmux does not know {name}"


def answer(folder, argv):
    with open(os.path.join(folder, "lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(os.path.join(folder, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
        with open(os.path.join(folder, "calls.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(argv) + "\n")
        name, words = name_of(argv)
        planned = state["answers"].get(name) or []
        if planned:
            code, out, err = planned[0] if len(planned) == 1 and state["always"].get(name) else planned.pop(0)
            if code == "as usual":
                code, out, err = work(state, name, words)
        else:
            code, out, err = work(state, name, words)
        with open(os.path.join(folder, "state.json"), "w", encoding="utf-8") as f:
            json.dump(state, f)
    return code, out, err


class FakeCmux:
    def __init__(self, folder):
        self.folder, self.path, self.before = folder, os.path.join(folder, "cmux"), {}
        os.makedirs(folder, exist_ok=True)
        shutil.copyfile(os.path.abspath(__file__), self.path)
        os.chmod(self.path, 0o755)
        self.save({"windows": [{"workspaces": []}], "front": "", "boxes": {}, "inbox": {}, "records": {}, "answers": {}, "always": {}, "stuck": False, "next": 100})

    def load(self):
        with open(os.path.join(self.folder, "state.json"), encoding="utf-8") as f:
            return json.load(f)

    def save(self, state):
        with open(os.path.join(self.folder, "state.json"), "w", encoding="utf-8") as f:
            json.dump(state, f)

    def set(self, **more):
        self.save({**self.load(), **more})

    def put(self, kind, key, value):
        state = self.load()
        state[kind][key] = value
        self.save(state)

    def says(self, name, *answers, always=False):
        """What it answers to `name` next: texts, or (exit code, output, error). None: as usual."""
        state = self.load()
        state["answers"][name] = [["as usual", "", ""] if a is None else list(a) if isinstance(a, tuple) else [0, a, ""] for a in answers]
        state["always"][name] = always
        self.save(state)

    def refuses(self, name, why="access denied"):
        self.says(name, (1, "", why), always=True)

    def workspace(self, title="work"):
        state = self.load()
        state["next"] += 1
        ws = {"id": uid(), "ref": f"workspace:{state['next']}", "title": title, "panes": [{"surfaces": []}]}
        state["windows"][0]["workspaces"].append(ws)
        self.save(state)
        return ws["id"]

    def tab(self, ws, title="", tty="", kind="terminal"):
        state = self.load()
        state["next"] += 1
        made = {"id": uid(), "ref": f"surface:{state['next']}", "type": kind, "title": title, "tty": tty and "/dev/" + tty}
        next(w for w in state["windows"][0]["workspaces"] if w["id"] == ws)["panes"][0]["surfaces"].append(made)
        self.save(state)
        return made["id"], made["ref"]

    def open_tabs(self):
        return {s["id"] for w in self.load()["windows"] for ws in w["workspaces"] for p in ws["panes"] for s in p["surfaces"]}

    def calls(self, *names):
        """[(name, words)] of the commands it was given, all or only these."""
        try:
            with open(os.path.join(self.folder, "calls.jsonl"), encoding="utf-8") as f:
                found = [name_of(json.loads(line)) for line in f]
        except OSError:
            return []
        return [c for c in found if not names or c[0] in names]

    def run(self, argv, kw):
        name = name_of(argv[1:])[0]
        if name in self.before:
            self.before.pop(name)()
        code, out, err = answer(self.folder, list(argv[1:]))
        if code == "hangs":
            raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
        if code and kw.get("check"):
            raise subprocess.CalledProcessError(code, argv, out, err)
        return subprocess.CompletedProcess(argv, code, out, err)


CLOSERS = ("surface.close", "workspace.close", "close-surface", "close-workspace")
OPENERS = ("new-surface", "new-workspace", "workspace create")


# ---- what an agent writes ---------------------------------------------------------------------------------------------------------

def you(text, at, **more):
    return {"type": "user", "timestamp": iso(at), "message": {"role": "user", "content": text}, **more}


def says(text, at, message=None, **more):
    return {"type": "assistant", "timestamp": iso(at), "message": {"id": message or uid(), "model": "claude-test", "role": "assistant", "content": [{"type": "text", "text": text}]}, **more}


def uses(tool, at, call="t1", message=None, **given):
    return {"type": "assistant", "timestamp": iso(at), "message": {"id": message or uid(), "model": "claude-test", "role": "assistant", "content": [{"type": "tool_use", "id": call, "name": tool, "input": given}]}}


def gets(text, at, call="t1"):
    return {"type": "user", "timestamp": iso(at), "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call, "content": text}]}}


def codex_event(kind, at, **more):
    return {"type": "event_msg", "timestamp": iso(at), "payload": {"type": kind, **more}}


def codex_item(kind, at, **more):
    return {"type": "response_item", "timestamp": iso(at), "payload": {"type": kind, **more}}


def codex_you(text, at):
    return codex_item("message", at, role="user", content=[{"type": "input_text", "text": text}])


def codex_turn(asked, reply, at):
    return [codex_event("task_started", at), codex_you(asked, at), codex_event("task_complete", at + 5, last_agent_message=reply)]


# ---- the test case ----------------------------------------------------------------------------------------------------------------

class Sandbox(unittest.TestCase):
    harmless = ("git", "/bin/sh")  # beside the stand-ins, what `subprocess.run` may really start

    def setUp(self):
        self.now = time.time()
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="agent-launcher-test-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.bin = os.path.join(self.home, "fake-bin")
        self.fake = FakeCmux(self.bin)
        for name in ("tccutil", "defaults", "osascript", "codesign", "claude", "codex"):
            self.program(name, STUB)
        self.program("launchctl", LAUNCHCTL)
        self.patch(mock.patch.dict(os.environ, {"HOME": self.home, "PATH": f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin", "CMUX_BIN": self.fake.path, "LANG": "en_US.UTF-8", "SHELL": "/bin/zsh",
                                                "TMPDIR": os.path.join(self.home, "fake-bin"), "PYTHONPYCACHEPREFIX": compiled()}, clear=True))
        self.patch(mock.patch.object(subprocess, "run", self.run_only_stand_ins))
        self.processes = {900: {"pid": 900, "ppid": 1, "tty": "??", "stat": "S", "age": 86400, "comm": "/Applications/cmux.app/Contents/MacOS/cmux"}}

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def program(self, name, text):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)
        return path

    def run_only_stand_ins(self, argv, **kw):
        if argv[0] == self.fake.path or argv[0] == "cmux":
            return self.fake.run(argv, kw)
        if argv[0] in self.harmless or str(argv[0]).startswith(self.home):
            return real_run(argv, **kw)
        raise AssertionError(f"a test wanted to run {argv}")

    def stubs(self):
        try:
            with open(os.path.join(self.bin, "stubs.log")) as f:
                return f.read().splitlines()
        except OSError:
            return []

    # -- processes

    def use(self, reader):
        """Let this module see only the processes of this test."""
        self.patch(mock.patch.object(reader, "ps", self.ps))
        self.patch(mock.patch.object(reader, "alive", lambda pid: pid in self.processes))
        self.patch(mock.patch.object(reader, "CMUX_APPS", ()))

    def ps(self, *args):
        self.assertEqual(args[0], "-axo")
        columns = [c.rstrip("=") for c in args[1].split(",")]
        out = []
        for p in self.processes.values():
            d, s = divmod(int(p["age"]), 86400)
            etime = (f"{d}-" if d else "") + f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"
            row = {"ppid": 1, "stat": "S+", "args": p["comm"], **p, "etime": etime}
            out.append(" ".join(str(row[c]) for c in columns))
        return out

    def process(self, pid, comm, **more):
        self.processes[pid] = {"pid": pid, "tty": "??", "age": 7200, "comm": comm, **more}

    # -- files

    def write(self, path, value, at=None):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(value if isinstance(value, str) else json.dumps(value))
        if at:
            os.utime(path, (at, at))
        return path

    def tree(self, *skip):
        """{path: what is there} of the whole home folder, without the stand-ins."""
        out = {}
        for folder, folders, files in os.walk(self.home):
            folders[:] = [f for f in folders if os.path.join(folder, f) not in (self.bin, *(os.path.join(self.home, s) for s in skip))]
            for name in folders + files:
                path = os.path.join(folder, name)
                if os.path.islink(path):
                    out[os.path.relpath(path, self.home)] = "-> " + os.readlink(path)
                elif os.path.isfile(path):
                    with open(path, "rb") as f:
                        out[os.path.relpath(path, self.home)] = f.read()
                else:
                    out[os.path.relpath(path, self.home)] = None
        return out

    # -- chats

    def transcript(self, chat, lines, at=None):
        if chat.agent == "claude":
            path = f"{chat.login}/projects/demo/{chat.session}.jsonl"
        else:
            path = f".codex/sessions/2026/01/02/rollout-2026-01-02T03-04-05-{chat.session}.jsonl"
        chat.lines = list(lines)
        times = [self.stamp(j) for j in lines]
        chat.path = self.write(path, "".join(json.dumps(j) + "\n" for j in lines), at or max(times, default=self.now))
        return chat.path

    @staticmethod
    def stamp(j):
        return datetime.fromisoformat(j["timestamp"].replace("Z", "+00:00")).timestamp() if j.get("timestamp") else 0

    def append(self, chat, *lines):
        self.transcript(chat, chat.lines + list(lines))

    def chat(self, name, lines=(), agent="claude", status="idle", ws=None, folder=None, age=2 * 86400, login=".claude"):
        """An agent in a tab of its own: cmux, the process table and the agent's files all know it."""
        number = len(self.processes) + 10
        c = SimpleNamespace(name=name, agent=agent, session=str(uuid.uuid4()), pid=1000 + number, tty=f"ttys{number:03d}", ws=ws or self.fake.workspace(name), login=login)
        c.folder = os.path.join(self.home, "code", folder or "demo")
        os.makedirs(c.folder, exist_ok=True)
        c.surface, c.ref = self.fake.tab(c.ws, name, c.tty)
        self.fake.put("boxes", c.surface, {"agent": agent, "state": "empty"})
        self.process(c.pid, f"/opt/tools/{agent}", tty=c.tty, age=age)
        self.transcript(c, lines)
        self.status(c, status)
        kind = {"agy": "antigravity"}.get(agent, agent)
        path = f".cmuxterm/{kind}-hook-sessions.json"
        old = {}
        if os.path.exists(os.path.join(self.home, path)):
            with open(os.path.join(self.home, path)) as f:
                old = json.load(f)["sessions"]
        c.hook = {"sessionId": c.session, "surfaceId": c.surface, "workspaceId": c.ws, "pid": c.pid, "cwd": c.folder, "updatedAt": self.now - 60, "agentLifecycle": "idle",
                  "launchCommand": {"arguments": [agent]}, **({} if agent == "claude" else {"transcriptPath": c.path})}
        self.write(path, {"sessions": {**old, c.session: c.hook}})
        return c

    def hook(self, chat, **more):
        """Change what cmux's hooks noted about a chat."""
        path = os.path.join(self.home, f".cmuxterm/{chat.agent}-hook-sessions.json")
        with open(path) as f:
            sessions = json.load(f)["sessions"]
        sessions[chat.session].update(more)
        self.write(path, {"sessions": sessions})

    def status(self, chat, status, **more):
        """What Claude Code's own file says about the running chat. None: there is no file."""
        path = f"{chat.login}/sessions/{chat.pid}.json"
        if chat.agent != "claude":
            return
        if status is None:
            return os.remove(os.path.join(self.home, path))
        self.write(path, {"pid": chat.pid, "sessionId": chat.session, "status": status, "name": chat.name, **more})

    def front(self, ref):
        self.fake.set(front=ref)


if __name__ == "__main__":
    code, out, err = answer(os.path.dirname(os.path.abspath(__file__)), sys.argv[1:])
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)
