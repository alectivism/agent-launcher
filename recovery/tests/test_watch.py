"""After a restart of cmux: recover once after a crash, only report after a normal quit, and never type into a tab."""
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "shared/tests"), str(HERE.parent)]
import watch  # noqa: E402
from fake_cmux import Sandbox  # noqa: E402


class RestartTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.state = Path(self.home) / ".local/state/agent-launcher/recovery"
        self.commands, self.notes, self.results = [], [], []
        self.running = "2-200"
        self.source = SimpleNamespace(generation=lambda: self.running, sentinel_path=Path(self.home) / "sentinel")

        def run(argv, **_):
            self.assertEqual(argv[1], str(HERE.parent / "recover.py"))
            self.commands.append(argv[2:])
            return subprocess.CompletedProcess(argv, 0, json.dumps({"results": self.results}), "")
        for target, stand_in in (("watch.snapshot.take_snapshot", lambda *a: None), ("watch.ChatState", lambda: self.source), ("watch.subprocess.run", run), ("watch.notify", self.notes.append), ("watch.log", lambda *a: None)):
            self.patch(patch(target, stand_in))

    def go(self, unclean=None, before=None):
        self.write(self.state / "watch.json", before or {"generation": "1-100", "installed": 1})
        self.state.chmod(0o700)
        with patch("watch.previous_exit_unclean", lambda: unclean):
            watch.main()
            watch.main()  # once for each run of cmux

    def test_clean_restart_only_reports(self):
        self.results = [{"title": "a", "result": "would reopen in place"}, {"title": "b", "result": "already live"}]
        self.go(False)
        self.assertEqual(self.commands, [["--json"]])  # a dry run
        self.assertEqual(len(self.notes), 1)
        self.assertIn("1 chat(s)", self.notes[0])

    def test_clean_restart_with_everything_back_is_silent(self):
        self.results = [{"result": "already live"}]
        self.go(False)
        self.assertEqual(self.notes, [])

    def test_unclean_restart_recovers_once_and_in_new_tabs_only(self):
        self.go(True)
        self.assertEqual(self.commands, [["--yes", "--new-tabs-only", "--json"]])

    def test_tabs_that_stayed_blank_are_reported(self):
        self.results = [{"result": "new tab"}, {"result": "skipped, binding exists, new tabs only"}]
        self.go(True)
        self.assertEqual(len(self.notes), 1)
        self.assertIn("1 tab(s) still blank", self.notes[0])

    def test_when_cmux_cannot_say_how_it_ended(self):
        self.go(None, {"generation": "1-100", "installed": 1, "generation_seen": 50, "clean_quit_seen": 90})
        self.assertEqual(self.commands, [["--json"]])
        self.commands.clear()
        self.go(None, {"generation": "1-100", "installed": 1, "generation_seen": 50})
        self.assertEqual(self.commands, [["--yes", "--new-tabs-only", "--json"]])

    def test_the_first_run_after_the_install_recovers_nothing(self):
        watch.main()
        watch.main()
        self.assertEqual((self.commands, self.notes), ([], []))
        self.assertEqual(json.loads((self.state / "watch.json").read_text())["generation"], "2-200")

    def test_it_waits_until_cmux_has_settled(self):
        self.running = f"2-{int(time.time()) - 60}"
        self.go(True)
        self.assertEqual(self.commands, [])

    def test_no_cmux(self):
        self.running = None
        self.go(True)
        self.assertEqual(self.commands, [])
        self.assertIn("clean_quit_seen", json.loads((self.state / "watch.json").read_text()))

    def test_the_log_of_the_retries_stays_short(self):
        path = self.state / "ready-retry.log"
        self.write(path, "".join(f"{i}\n" for i in range(3000)))
        watch.trim_retry_log(self.state)
        self.assertEqual((len(path.read_text().splitlines()), path.read_text().splitlines()[-1]), (watch.RETRY_LOG_LINES, "2999"))


class AskingCmux(Sandbox):
    def test_how_the_last_run_ended(self):
        for answer, want in (('{"previous_exit_unclean": true}', True), ('{"previous_exit_unclean": false}', False), ("{}", None), ("no json", None), ((1, "", "access denied"), None), (("hangs", "", ""), None)):
            self.fake.says("session.agent_recovery.list", answer)
            self.assertIs(watch.previous_exit_unclean(), want, answer)


if __name__ == "__main__":
    unittest.main()
