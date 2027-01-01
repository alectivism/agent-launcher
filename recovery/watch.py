#!/usr/bin/env python3
"""Run every minute by its LaunchAgent. Two jobs:

1. Every 2 minutes, record which chats are open in cmux (snapshot.py), so a crash or a mass
   tab loss can't erase the list.
2. When cmux has started again after an unclean exit (crash, force quit, hang-kill), wait
   4 minutes for cmux's own restore and the shell's prompt-report retries
   (ready-retry.zsh), then reopen in new tabs the chats from before the crash
   that still have no tab (recover.py --yes --new-tabs-only), and post a notification.
   It never types into an existing tab; `chats-recover` lists anything left over.
   After a normal quit or reboot it reopens nothing, and only notifies about chats that
   did not come back (cmux never relaunches branched chats).

State: watch.json in the folder that snapshot.state_directory() names.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import snapshot  # noqa: E402
from chatstate import ChatState, cmux_binary  # noqa: E402

SNAPSHOT_EVERY = 110      # seconds; the agent runs every 60
SETTLE = 240              # wait after a cmux start before recovering
RETRY_LOG_LINES = 2000


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), message, flush=True)


def previous_exit_unclean():
    """cmux's own answer; None when cmux can't say (then the sentinel rule decides)."""
    try:
        out = subprocess.run([cmux_binary(), "rpc", "session.agent_recovery.list", "{}"],
                             capture_output=True, text=True, timeout=20, check=True).stdout
        value = json.loads(out).get("previous_exit_unclean")
        return value if isinstance(value, bool) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def trim_retry_log(directory):
    path = directory / "ready-retry.log"
    try:
        lines = path.read_text().splitlines()
        if len(lines) > RETRY_LOG_LINES:
            snapshot.atomic_text(path, "\n".join(lines[-RETRY_LOG_LINES:]) + "\n")
    except OSError:
        pass


def notify(text):
    subprocess.run(["/usr/bin/osascript", "-e",
                    f"display notification {json.dumps(text)} with title \"cmux chat recovery\""],
                   capture_output=True, timeout=15)


def blank_after_clean_restart():
    """Titles of chats cmux left closed after a normal quit or reboot. Read-only."""
    result = subprocess.run([sys.executable, str(HERE / "recover.py"), "--json"],
                            capture_output=True, text=True, timeout=300)
    try:
        results = json.loads(result.stdout).get("results", [])
    except ValueError:
        return []
    return [r.get("title") or r["session_id"][:8] for r in results
            if str(r.get("result", "")).startswith("would ")]


def main():
    directory = snapshot.state_directory()
    snapshot.ensure_state_directory(directory)
    watch_path = directory / "watch.json"
    try:
        watch = json.loads(watch_path.read_text())
    except (OSError, ValueError):
        watch = {}
    now = time.time()
    source = ChatState()
    generation = source.generation()

    if generation is None:
        # cmux is not running. A clean quit removes its sentinel; a crash leaves it.
        if not source.sentinel_path.exists():
            watch["clean_quit_seen"] = now
    elif watch.get("generation") != generation:
        if watch.get("generation") is None and not watch.get("installed"):
            # First run after install: remember this cmux, recover nothing.
            watch.update(generation=generation, handled=True, installed=now)
        else:
            unclean = previous_exit_unclean()
            if unclean is None:
                unclean = (watch.get("clean_quit_seen") or 0) < (watch.get("generation_seen") or 0)
            watch.update(generation=generation, generation_seen=now, handled=False,
                         unclean=unclean)
            log(f"new cmux generation {generation}, previous exit {'unclean' if unclean else 'clean'}")

    if now - watch.get("snapshot_at", 0) >= SNAPSHOT_EVERY:
        try:
            snapshot.take_snapshot(directory, source)
            watch["snapshot_at"] = now
        except BlockingIOError:
            pass  # recovery holds the lock
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            log(f"snapshot failed: {type(error).__name__}")
        trim_retry_log(directory)

    started = int(generation.split("-", 1)[1]) if generation else None
    if generation and not watch.get("handled") and started and now - started >= SETTLE:
        watch["handled"] = True
        snapshot.atomic_json(watch_path, watch)  # never run twice for one generation
        if not watch.get("unclean"):
            blank = blank_after_clean_restart()
            log(f"clean restart settled: {len(blank)} chat(s) did not come back")
            if blank:
                notify(f"{len(blank)} chat(s) did not come back after the restart: run chats-recover --yes.")
            snapshot.atomic_json(watch_path, watch)
            return 0
        log("unclean restart settled; recovering chats that have no tab")
        result = subprocess.run([sys.executable, str(HERE / "recover.py"), "--yes", "--new-tabs-only",
                                 "--json"], capture_output=True, text=True, timeout=3600)
        try:
            results = json.loads(result.stdout).get("results", [])
        except ValueError:
            results = []
        reopened = [r for r in results if r.get("result") in {"new tab", "reopened in place"}]
        left = [r for r in results if str(r.get("result", "")).startswith("skipped")
                and "binding exists" in str(r.get("result"))]
        log(f"recover exit {result.returncode}: {len(reopened)} reopened, {len(left)} still in blank tabs")
        if left:  # recover.py already announces what it reopened
            notify(f"{len(left)} tab(s) still blank after the cmux crash: run chats-recover.")

    snapshot.atomic_json(watch_path, watch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
