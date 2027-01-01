#!/usr/bin/env python3
"""Install the cmux tools, one by one.

  ./install.py status                 what is installed, and whether it runs
  ./install.py add <piece>...         closing-lines, child-chats, recovery, peek, jump
  ./install.py remove <piece>...      stop it and take it off this Mac (its own settings and lists stay; --purge deletes them too)
  --dry-run                           say what would happen, and change nothing
  --no-start                          with add: copy the files only, without a LaunchAgent

Each piece is copied to ~/.local/share/agent-launcher/<piece>, so you can delete this folder afterwards, and gets a LaunchAgent of its own,
io.github.alectivism.agent-launcher.<piece>. Nothing needs sudo, nothing is downloaded. The sidebars have their own script, sidebars/build.sh.
"""
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.realpath(__file__))
SHARE = os.path.join(HOME, ".local/share/agent-launcher")
STATE = os.path.join(HOME, ".local/state/agent-launcher")
BIN = os.path.join(HOME, ".local/bin")
LOGS = os.path.join(HOME, "Library/Logs/agent-launcher")
AGENTS = os.path.join(HOME, "Library/LaunchAgents")
LABEL = "io.github.alectivism.agent-launcher."
PYTHON = "/usr/bin/python3"
CMUX = ("/Applications/cmux.app/Contents/Resources/bin/cmux", os.path.join(HOME, "Applications/cmux.app/Contents/Resources/bin/cmux"))
BUILT = "// Built from cmux-agent-chats/sidebars/src by build.sh."

PIECES = {
    "closing-lines": {"files": ["closing-lines/closing_lines.py", "shared/reader.py"], "run": ["closing_lines.py", "run"], "every": 15, "needs": ["sidebars"]},
    "child-chats": {"files": ["child-chats/child_chats.py", "shared/reader.py"], "run": ["child_chats.py", "run"], "every": 20, "command": ("child-chats", "child_chats.py"), "needs": ["automation"]},
    "recovery": {"files": [f"recovery/{n}" for n in ("chatstate.py", "snapshot.py", "recover.py", "watch.py", "ready-retry.zsh")], "run": ["watch.py"], "every": 60,
                 "command": ("chats-recover", "recover.py"), "needs": ["automation"]},
    "peek": {"app": "Chat Peek", "program": "cmux-peek", "swift": [f"peek/{n}.swift" for n in ("main", "Markdown", "Panel", "Rules", "SelfTest")], "resources": ["peek/peek.py", "shared/reader.py"],
             "needs": ["sidebars", "automation"]},
    "jump": {"app": "Jump to Bottom", "program": "cmux-jump", "swift": ["jump/main.swift"], "resources": [], "needs": []},
}
DRY = False


def say(text):
    print(("would: " if DRY else "") + text)


def do(text, action, *args, **more):
    say(text)
    return None if DRY else action(*args, **more)


def run(*args, **more):
    return subprocess.run(args, capture_output=True, text=True, **more)


def short(path):
    return path.replace(HOME, "~", 1)


def label(piece):
    return LABEL + piece


def plist(piece):
    return os.path.join(AGENTS, label(piece) + ".plist")


def folder(piece):
    return os.path.join(SHARE, piece)


def loaded(piece):
    return run("launchctl", "print", f"gui/{os.getuid()}/{label(piece)}").returncode == 0


def cmux():
    return shutil.which("cmux") or next((p for p in CMUX if os.path.exists(p)), "")


# ---- what a piece needs -----------------------------------------------------------------------------------------------------------

def answers_outside():
    """Does cmux answer a program that runs outside its tabs, as a LaunchAgent does? Asked by a process that has left this tab's family."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "answer")
        clean = {k: v for k, v in os.environ.items() if not k.startswith("CMUX_")}
        ask = '( ( sleep 0.5; "$1" identify >"$2.tmp" 2>&1; echo $? >>"$2.tmp"; mv "$2.tmp" "$2" ) & )'
        subprocess.run(["/bin/sh", "-c", ask, "sh", cmux(), out], env=clean, start_new_session=True, stdin=subprocess.DEVNULL)
        for _ in range(60):
            if os.path.exists(out):
                with open(out) as f:
                    return f.read().strip().endswith("0")
            time.sleep(0.25)
    return False


def missing(need):
    """Why this need isn't met, or ""."""
    if need == "sidebars":
        path = os.path.join(HOME, ".config/cmux/sidebars/chats-projects.js")
        try:
            with open(path, encoding="utf-8") as f:
                return "" if f.readline().startswith(BUILT) else "the file chats-projects.js in ~/.config/cmux/sidebars is not ours"
        except OSError:
            return "it needs the sidebars. Install them first: sidebars/build.sh"
    if need == "automation":
        if not cmux():
            return "it needs cmux 0.65 or newer: https://cmux.com"
        return "" if answers_outside() else ("cmux refuses programs that run outside its tabs. In cmux's Settings, under Automation, set Socket Control Mode to Automation. "
                                             "It then takes commands from any program that runs as you. (cmux also has to be open now.)")
    return ""


def tools(piece):
    if run("/usr/bin/xcode-select", "-p").returncode:
        return "it needs Apple's Command Line Tools: xcode-select --install"
    if "swift" in PIECES[piece] and not shutil.which("swiftc"):
        return "it is built on your Mac and needs swiftc, which comes with Apple's Command Line Tools: xcode-select --install"
    return ""


# ---- add --------------------------------------------------------------------------------------------------------------------------

def copy(source, target, mode):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(os.path.join(HERE, source), target)
    os.chmod(target, mode)


def same(a, b):
    try:
        with open(a, "rb") as x, open(b, "rb") as y:
            return x.read() == y.read()
    except OSError:
        return False


def build(piece):
    """The app, built here from the source. An unchanged one stays as it is, because macOS ties the Accessibility permission to the build."""
    spec = PIECES[piece]
    sources = spec["swift"] + ["shared/Permission.swift"]
    app, kept = os.path.join(folder(piece), spec["app"] + ".app"), os.path.join(folder(piece), "source")
    program = os.path.join(app, "Contents/MacOS", spec["program"])
    everything = sources + spec["resources"]
    if os.path.exists(program) and all(same(os.path.join(HERE, s), os.path.join(kept, os.path.basename(s))) for s in everything):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        fresh = os.path.join(tmp, spec["app"] + ".app")
        for sub in ("MacOS", "Resources"):
            os.makedirs(os.path.join(fresh, "Contents", sub))
        made = run("swiftc", "-O", *[os.path.join(HERE, s) for s in sources], "-o", os.path.join(fresh, "Contents/MacOS", spec["program"]))
        if made.returncode:
            sys.exit(f"{piece} could not be built:\n{made.stderr[-2000:]}")
        for s in spec["resources"]:
            shutil.copyfile(os.path.join(HERE, s), os.path.join(fresh, "Contents/Resources", os.path.basename(s)))
        with open(os.path.join(fresh, "Contents/Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleIdentifier": label(piece), "CFBundleName": spec["app"], "CFBundleExecutable": spec["program"], "CFBundlePackageType": "APPL",
                           "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "LSUIElement": True, "LSMinimumSystemVersion": "14.0"}, f)
        signed = run("codesign", "--force", "--sign", "-", fresh)
        if signed.returncode:
            sys.exit(f"{piece} could not be signed:\n{signed.stderr[-500:]}")
        test = run(os.path.join(fresh, "Contents/MacOS", spec["program"]), "--self-test")
        if test.returncode:
            sys.exit(f"{piece} failed its own test:\n{test.stdout[-1000:]}")
        again = os.path.exists(app)
        if again:
            shutil.rmtree(app)
        shutil.copytree(fresh, app, symlinks=True)
    for s in everything:
        copy(s, os.path.join(kept, os.path.basename(s)), 0o644)
    if again:  # else the old build's switch would stay on in System Settings, and do nothing
        run("tccutil", "reset", "Accessibility", label(piece))
    return True


def agent(piece):
    """The LaunchAgent, as a dictionary."""
    spec, log = PIECES[piece], os.path.join(LOGS, piece + ".log")
    job = {"Label": label(piece), "RunAtLoad": True, "LimitLoadToSessionType": "Aqua", "StandardOutPath": log, "StandardErrorPath": log,
           "ProcessType": "Interactive",  # else macOS slows it down until each pass takes minutes on a busy Mac
           "EnvironmentVariables": {"HOME": HOME, "PATH": f"{BIN}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}}
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        job["EnvironmentVariables"]["CLAUDE_CONFIG_DIR"] = os.environ["CLAUDE_CONFIG_DIR"]
    if os.environ.get("CODEX_HOME"):
        job["EnvironmentVariables"]["CODEX_HOME"] = os.environ["CODEX_HOME"]
    if "app" in spec:
        program = os.path.join(folder(piece), spec["app"] + ".app/Contents/MacOS", spec["program"])
        return {**job, "ProgramArguments": [program, "--agent"], "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 30}
    return {**job, "ProgramArguments": [PYTHON, os.path.join(folder(piece), spec["run"][0]), *spec["run"][1:]], "StartInterval": spec["every"]}


def stop(piece):
    run("launchctl", "bootout", f"gui/{os.getuid()}/{label(piece)}")
    for _ in range(40):  # launchctl answers before the job is gone, and a new one can't start until then
        if not loaded(piece):
            return
        time.sleep(0.25)


def start(piece):
    os.makedirs(AGENTS, exist_ok=True)
    os.makedirs(LOGS, mode=0o700, exist_ok=True)
    with open(plist(piece), "wb") as f:
        plistlib.dump(agent(piece), f)
    done = run("launchctl", "bootstrap", f"gui/{os.getuid()}", plist(piece))
    if done.returncode:
        sys.exit(f"macOS did not start {piece}: {done.stderr.strip()}")


def link(piece):
    name, target = PIECES[piece]["command"]
    path, target = os.path.join(BIN, name), os.path.join(folder(piece), target)
    if os.path.lexists(path) and os.path.realpath(path) != os.path.realpath(target):
        return print(f"{short(path)} is there already and is something else, so the command was not put there. Run it as {short(target)}")
    if DRY:
        return say(f"put the command {name} in {short(BIN)}")
    os.makedirs(BIN, exist_ok=True)
    if not os.path.lexists(path):
        os.symlink(target, path)
    if BIN not in os.environ.get("PATH", "").split(":"):
        print(f"{short(BIN)} is not on your PATH. Add this line to ~/.zshrc:  export PATH=\"$HOME/.local/bin:$PATH\"")


NEXT = {
    "closing-lines": "Ask your agents to end each reply with a closing line: README, \"Closing lines\".",
    "child-chats": "Closing by itself is off. See what it would close with `child-chats`, then turn it on with `child-chats on`.",
    "recovery": "Optional, for tabs that stay blank after a restart: add this line to ~/.zshrc:  source ~/.local/share/agent-launcher/recovery/ready-retry.zsh",
    "peek": "macOS asks for the Accessibility permission now: switch on Chat Peek. Then rest the pointer on a chat in a sidebar.",
    "jump": "macOS asks for the Accessibility permission now: switch on Jump to Bottom. Then scroll up in a chat that has a scroll bar.",
}


def add(piece, begin=True):
    spec = PIECES[piece]
    why = tools(piece) or next(filter(None, map(missing, spec["needs"])), "")
    if why:
        print(f"{piece}: not installed, {why}")
        return False
    if os.path.exists(plist(piece)):
        do(f"stop {piece}", stop, piece)
        if not begin:  # else it starts again at the next login
            do(f"delete {short(plist(piece))}", os.remove, plist(piece))
    if "app" in spec:
        say(f"build {spec['app']}.app in {short(folder(piece))}")
        if not DRY and not build(piece):
            print("It is unchanged, so it was not built again and keeps its permission.")
    else:
        say(f"copy {piece} to {short(folder(piece))}")
        for s in [] if DRY else spec["files"]:
            copy(s, os.path.join(folder(piece), os.path.basename(s)), 0o755 if s.endswith(".py") else 0o644)
    if not DRY and os.path.realpath(__file__) != os.path.realpath(os.path.join(SHARE, "install.py")):
        copy("install.py", os.path.join(SHARE, "install.py"), 0o755)  # so that it can be removed without the clone
    if "command" in spec:
        link(piece)
    if begin:
        do(f"start it with {short(plist(piece))}", start, piece)
    if not DRY:
        print(f"{piece} is installed. {NEXT[piece] if begin else ''}".rstrip())
    return True


# ---- remove -----------------------------------------------------------------------------------------------------------------------

def remove(piece, purge=False):
    spec = PIECES[piece]
    if not os.path.exists(folder(piece)) and not os.path.exists(plist(piece)):
        print(f"{piece} is not installed.")
    if os.path.exists(plist(piece)):
        do(f"stop {piece} and delete {short(plist(piece))}", lambda: (stop(piece), os.remove(plist(piece))))
    if piece == "closing-lines" and os.path.exists(os.path.join(folder(piece), "closing_lines.py")):
        do("take the chats' lines out of the sidebars", run, PYTHON, os.path.join(folder(piece), "closing_lines.py"), "clear")
    if "command" in spec:
        path = os.path.join(BIN, spec["command"][0])
        if os.path.islink(path) and os.path.realpath(path).startswith(os.path.realpath(folder(piece)) + "/"):
            do(f"delete {short(path)}", os.remove, path)
    if "app" in spec and os.path.exists(folder(piece)):
        do("take back its Accessibility permission", run, "tccutil", "reset", "Accessibility", label(piece))
        do("forget that it asked", run, "defaults", "delete", label(piece))
    if os.path.exists(folder(piece)):
        do(f"delete {short(folder(piece))}", shutil.rmtree, folder(piece))
    for path in (os.path.join(STATE, piece), os.path.join(LOGS, piece + ".log")) if purge else ():
        if os.path.isdir(path):
            do(f"delete {short(path)}", shutil.rmtree, path)
        elif os.path.exists(path):
            do(f"delete {short(path)}", os.remove, path)
    if piece == "recovery" and os.path.exists(os.path.join(HOME, ".zshrc")):
        with open(os.path.join(HOME, ".zshrc"), encoding="utf-8", errors="replace") as f:
            if "agent-launcher/recovery/ready-retry.zsh" in f.read():
                print("Take the line with ready-retry.zsh out of ~/.zshrc yourself.")
    if purge and not any(os.path.exists(folder(p)) for p in PIECES) and os.path.isdir(os.path.join(STATE, "shared")):
        do(f"delete {short(os.path.join(STATE, 'shared'))}, as no piece is left", shutil.rmtree, os.path.join(STATE, "shared"))
        if not DRY and not os.listdir(STATE):
            os.rmdir(STATE)
    if not DRY and os.path.isdir(SHARE) and os.listdir(SHARE) == ["install.py"]:
        shutil.rmtree(SHARE)
    if os.path.exists(os.path.join(STATE, piece)):
        print(f"Its settings and lists are still in {short(os.path.join(STATE, piece))}. Delete them too: remove {piece} --purge")
    return True


def status():
    for piece in PIECES:
        there = os.path.exists(folder(piece))
        print(f"{piece:<14} " + ("not installed" if not there else "installed, running" if loaded(piece) else "installed, not running"))
    if any(os.path.exists(folder(p)) and "automation" in PIECES[p]["needs"] for p in PIECES) and missing("automation"):
        print("\n" + missing("automation"))
    return True


def main(a):
    global DRY
    options = {x for x in a if x.startswith("--")}
    words = [x for x in a if not x.startswith("--")]
    if options - {"--dry-run", "--no-start", "--purge"} or not words or words[0] not in ("add", "remove", "status"):
        sys.exit(__doc__)
    if sys.platform != "darwin" or os.getuid() == 0:
        sys.exit("This is for macOS, and runs as you, without sudo.")
    DRY = "--dry-run" in options
    if words[0] == "status":
        return status()
    unknown = [w for w in words[1:] if w not in PIECES]
    if unknown or not words[1:]:
        sys.exit((f"No such piece: {', '.join(unknown)}. " if unknown else "") + "Pieces: " + ", ".join(PIECES))
    return all([add(w, "--no-start" not in options) if words[0] == "add" else remove(w, "--purge" in options) for w in words[1:]])


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1:]) else 1)
