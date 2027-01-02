"""The list of open chats that recovery goes by: when a chat leaves it, and when it must not."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "shared/tests"), str(HERE.parent)]
import snapshot  # noqa: E402
from chatstate import ChatState  # noqa: E402
from fake_cmux import Sandbox  # noqa: E402
from snapshot import collect_rows, take_snapshot  # noqa: E402


class SnapshotTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.root = Path(self.home)
        self.state = self.root / "recovery-state"
        self.layout = self.root / "layout.json"
        self.sentinel = self.root / "running.sentinel"
        self.first, self.second, self.third = (f"aaaaaaaa-0000-0000-0000-00000000000{n}" for n in (1, 2, 3))
        self.started = int(time.time()) - 500
        self.now = self.started + 100
        self.running = {}
        self.set_generation(111, self.started)
        self.source = ChatState(home=self.root, layout_path=self.layout, sentinel_path=self.sentinel, runner=self.run_ps)
        self.write_session(21, self.first)
        self.write_session(22, self.second)
        self.write_layout(self.first, self.second)

    def set_generation(self, pid, started):
        self.running[pid] = (started, "/Applications/cmux.app/Contents/MacOS/cmux")
        self.sentinel.write_text(f"pid={pid}\n")

    def run_ps(self, args, **kwargs):
        self.assertEqual(args[0], "ps")
        stdout = "".join(f"{pid} {time.strftime('%a %b %e %H:%M:%S %Y', time.localtime(start))} {command}\n" for pid, (start, command) in self.running.items())
        return subprocess.CompletedProcess(args, 0, stdout, "")

    def write_session(self, pid, session_id):
        self.write(f".claude/sessions/{pid}.json", {"pid": pid, "sessionId": session_id, "cwd": self.home, "startedAt": (self.started + 10) * 1000})
        self.running[pid] = (self.started + 10, "claude")

    def write_layout(self, *ids):
        panels = [{"id": "shell", "title": "zsh", "type": "terminal"}]
        for session_id in ids:
            panels.append({"id": session_id, "type": "terminal", "title": "🔵\u00a0" + session_id, "directory": self.home,
                           "terminal": {"agent": {"kind": "claude", "sessionId": session_id, "workingDirectory": self.home}}})
        workspace = {"stableId": "workspace", "customTitle": "Synthetic", "panels": panels, "currentDirectory": self.home}
        self.write(self.layout, {"windows": [{"tabManager": {"workspaces": [workspace]}}]}, self.now)

    def snapshot(self):
        self.now += 1
        return take_snapshot(self.state, self.source, clock=lambda: self.now, load=lambda: (0, 0, 0), cpus=lambda: 1)

    def best(self, state):
        return set(state["generations"][state["current"]]["best"])

    def key(self, session):
        return f"claude/{session}"

    def test_a_state_mark_on_the_tab_is_not_saved(self):
        self.write_layout("one")
        rows, _ = collect_rows(self.source, self.source.layout())
        self.assertEqual([r["title"] for r in rows], ["one"])

    def test_partial_restore_never_shrinks_frozen_baseline(self):
        first = self.snapshot()
        first_generation = first["current"]
        best = first["generations"][first_generation]["best"]
        self.assertEqual(set(best), {self.key(self.first), self.key(self.second)})
        self.running.pop(111)
        self.running.pop(22)
        self.set_generation(112, self.started + 50)
        self.write_layout(self.first)
        restored = self.snapshot()
        self.assertNotEqual(restored["current"], first_generation)
        self.assertEqual(restored["generations"][first_generation]["best"], best)
        self.assertIsNotNone(restored["generations"][first_generation]["frozen_at"])
        self.assertEqual(self.best(restored), {self.key(self.first)})

    def test_a_run_frozen_by_mistake_goes_on(self):
        first = self.snapshot()
        cmux = self.running.pop(111)
        self.assertIsNone(self.snapshot()["current"])
        self.running[111] = cmux
        self.running.pop(22)
        self.write_layout(self.first)
        after = self.snapshot()
        self.assertEqual(after["current"], first["current"])
        self.assertIsNone(after["generations"][after["current"]]["frozen_at"])
        self.assertEqual(self.best(after), {self.key(self.first)})

    def test_chats_closed_during_a_blind_spell_are_not_reopened(self):
        """A day unrecorded, and then many closed chats looked like a crash."""
        self.write_session(23, self.third)
        self.write_layout(self.first, self.second, self.third)
        self.snapshot()
        cmux = self.running.pop(111)
        self.assertIsNone(self.snapshot()["current"])
        self.running[111] = cmux
        for pid in (22, 23):
            self.running.pop(pid)
        self.write_layout(self.first)
        self.assertEqual(self.best(self.snapshot()), {self.key(self.first)})

    def test_healthy_close_removes_the_chat_from_best(self):
        initial = self.snapshot()
        self.running.pop(22)
        self.write_layout(self.first)
        after = self.snapshot()
        current = after["generations"][after["current"]]
        self.assertEqual(set(current["best"]), {self.key(self.first)})
        self.assertIn(self.key(self.second), current["seen_live"])
        self.assertEqual(current["best"][self.key(self.first)]["first_seen_alive"], initial["generations"][initial["current"]]["best"][self.key(self.first)]["first_seen_alive"])

    def test_clean_exit_removes_chat_with_tab_still_present(self):
        transcript = Path(self.write(f".claude/projects/example/{self.first}.jsonl", '{"type":"assistant","message":{"content":"Waiting on a reply."}}\n'))
        first = self.snapshot()
        self.assertIn(str(transcript), first["transcript_cache"])
        self.running.pop(21)
        with transcript.open("a") as stream:
            stream.write('{"type":"session-end","reason":"user_exit"}\n')
        self.assertNotIn(self.key(self.first), self.best(self.snapshot()))

    def test_partial_restore_does_not_erase_same_generation_mass_loss(self):
        self.snapshot()
        self.running.pop(21)
        self.running.pop(22)
        self.write_layout()
        lost = self.snapshot()
        self.assertEqual(set(lost["generations"][lost["current"]]["mass_loss"]), {self.key(self.first), self.key(self.second)})
        self.write_session(23, self.first)
        self.write_layout(self.first)
        partial = self.snapshot()
        generation = partial["generations"][partial["current"]]
        self.assertEqual(generation["mass_loss"], [self.key(self.second)])
        self.assertIn(self.key(self.second), generation["best"])

    def lose_the_first_two(self):
        """Two of four vanish at once; the other two stay."""
        self.write_session(23, self.third)
        self.write_session(24, "aaaaaaaa-0000-0000-0000-000000000004")
        self.write_layout(self.first, self.second, self.third, "aaaaaaaa-0000-0000-0000-000000000004")
        self.snapshot()
        self.running.pop(21)
        self.running.pop(22)
        self.write_layout(self.third, "aaaaaaaa-0000-0000-0000-000000000004")
        state = self.snapshot()
        self.assertEqual(state["generations"][state["current"]]["mass_loss"], [self.key(self.first), self.key(self.second)])

    def test_a_close_after_a_bulk_loss_is_a_close(self):
        self.lose_the_first_two()
        self.write_session(25, "aaaaaaaa-0000-0000-0000-000000000005")
        ids = [self.third, "aaaaaaaa-0000-0000-0000-000000000004", "aaaaaaaa-0000-0000-0000-000000000005"]
        self.write_layout(*ids)
        self.snapshot()
        self.running.pop(25)
        self.write_layout(*ids[:2])
        self.assertEqual(self.best(self.snapshot()), {self.key(i) for i in (self.first, self.second, *ids[:2])})

    def test_a_bulk_loss_is_forgotten_after_half_a_day(self):
        self.lose_the_first_two()
        self.now += snapshot.KEEP_LOST
        self.write_layout(self.third, "aaaaaaaa-0000-0000-0000-000000000004")
        state = self.snapshot()
        self.assertEqual(state["generations"][state["current"]]["mass_loss"], [])
        self.assertEqual(self.best(state), {self.key(self.third), self.key("aaaaaaaa-0000-0000-0000-000000000004")})

    def test_an_unreadable_layout_loses_nothing(self):
        before = self.best(self.snapshot())
        self.write(self.layout, "{half")
        self.assertEqual(self.best(self.snapshot()), before)

    def test_the_folder_is_private_and_a_dry_run_writes_nothing(self):
        take_snapshot(self.state, self.source, write=False)
        self.assertFalse(self.state.exists())
        self.snapshot()
        self.assertEqual((self.state.stat().st_mode & 0o777, (self.state / "snapshot.json").stat().st_mode & 0o777), (0o700, 0o600))
        self.state.chmod(0o755)
        with self.assertRaises(PermissionError):
            self.snapshot()
        self.state.chmod(0o700)

    def test_import_of_a_layout_that_cmux_kept(self):
        old = self.write(f".claude/projects/example/{self.second}.jsonl", '{"type":"assistant","message":{"content":"x"}}\n', self.now - 13 * 3600)
        self.assertTrue(os.path.exists(old))
        archive = self.write("archive.json", {**json.loads(self.layout.read_text()), "createdAt": self.now})
        key, count, stale = snapshot.import_archive(self.state, archive, ChatState(home=self.root, layout_path=archive, runner=self.run_ps))
        self.assertEqual((key, count, stale), (f"archive-{int(self.now)}", 1, 1))
        self.assertEqual(list(snapshot.read_state(self.state)["generations"][key]["best"]), [self.key(self.first)])

    def test_state_folder(self):
        self.assertEqual(snapshot.state_directory(), self.root / ".local/state/agent-launcher/recovery")
        os.environ["CHAT_RECOVERY_STATE_DIR"] = "~/other"
        self.assertEqual(snapshot.state_directory(), self.root / "other")


if __name__ == "__main__":
    unittest.main()
