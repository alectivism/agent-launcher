"""What recovery opens, and above all what it leaves alone: closed chats, finished ones, tabs that are there, and any doubt."""
import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "shared/tests"), str(HERE.parents[1] / "shared"), str(HERE.parent)]
import reader  # noqa: E402
import recover as recovery  # noqa: E402
from fake_cmux import Sandbox, real_run  # noqa: E402
from recover import Cmux, Ledger, Skip, allowed, login_command, recover, route, shell_line, wanted_flags  # noqa: E402
from snapshot import lock  # noqa: E402

SESSION = "11111111-1111-4111-8111-111111111111"
SURFACE = "22222222-2222-4222-8222-222222222222"
WORKSPACE = "33333333-3333-4333-8333-333333333333"
KEY = f"claude/{SESSION}"
WRITES = ("send", "new-surface", "workspace", "rename-tab", "spinoff")


class Base(Sandbox):
    def setUp(self):
        super().setUp()
        self.root = Path(self.home)
        self.folder = self.root / "code/demo"
        self.folder.mkdir(parents=True)
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.calls = []
        self.record = {}
        self.workspaces = [{"id": WORKSPACE, "panes": [{"surfaces": [{"id": SURFACE, "type": "terminal", "tty": "/dev/ttys012"}]}]}]
        self.layout = [{"stableId": "stable", "workspaceId": WORKSPACE, "panels": []}]
        self.cmux = Cmux(self.root, self.run_cmux, "/fake/cmux", self.open_tab)
        self.live = "absent"
        self.status = "waiting"
        self.now_running = "2-321"
        self.source = SimpleNamespace(layout=lambda: self.layout, runner=self.run_ps, generation=lambda: self.now_running, transcript=lambda _: self.root / "t.jsonl", metadata_cache={},
                                      metadata=lambda _: {"status": self.status}, liveness=lambda *_: self.live)
        self.row = {"kind": "claude", "session_id": SESSION, "cwd": str(self.folder), "title": "An old tab", "workspace_id": "stable", "login": "default",
                    "launch_flags": ["--effort", "high", "--dangerously-skip-permissions"]}
        self.prompt = "worktree % "
        self.foreground = "123 123 /bin/zsh\n"
        self.saved = {"generations": {"1-123": {"started_at": 123, "frozen_at": 321, "best": {KEY: self.row}, "seen_live": [KEY]}, "2-321": {"started_at": 321, "frozen_at": None, "best": {}, "seen_live": []}}}
        self.patch(patch("recover.take_snapshot", lambda *a, **k: self.saved))
        self.patch(patch("recover.system_ready", lambda *a: True))
        self.patch(patch("recover.wait_for", lambda check, *a, **k: bool(check())))

    def run_cmux(self, argv, **kwargs):
        self.assertEqual(argv[0], "/fake/cmux")
        self.assertEqual(kwargs["timeout"], 15)
        self.calls.append(argv[1:])
        if argv[1:3] == ["rpc", "system.tree"]:
            content = json.dumps({"windows": [{"workspaces": self.workspaces}]})
        elif argv[1:3] == ["rpc", "surface.resume.get"]:
            content = json.dumps({"restore_record": self.record})
        elif argv[1] == "capture-pane":
            content = self.prompt
        else:
            content = json.dumps({"surface_ref": "surface:2"})
            self.live = "live"
        return subprocess.CompletedProcess(argv, 0, content, "")

    def run_ps(self, argv, **kwargs):
        self.assertEqual(argv[:3], ["/bin/ps", "-t", "ttys012"])
        return subprocess.CompletedProcess(argv, 0, self.foreground, "")

    def open_tab(self, cwd, command, focus, name):
        self.calls.append(["spinoff", cwd, command, focus, name])
        self.live = "live"
        return {"created_surface": SURFACE}

    def options(self, **more):
        return SimpleNamespace(**{"yes": True, "all": False, "new_tabs_only": False, "only": None, "retry_uncertain": False, "generation": None, "at": None, "in_place": False, "keep_permissions": False, **more})

    def results(self, **more):
        return [row["result"] for row in recover(self.options(**more), self.state, self.source, self.cmux)[1]]

    def writes(self):
        return [c for c in self.calls if c[0] in WRITES or c[0] == "--json"]

    def blank_tab(self, **launch):
        """Its tab came back and holds the chat, but shows an empty prompt."""
        self.record = {"kind": "claude", "checkpoint_id": SESSION, "launch_command": {"arguments": ["claude"], **launch}}


class Commands(Base):
    def test_login_commands(self):
        self.row["launch_flags"] = ["--effort", "high", "--name", "a chat's name"]
        args = login_command(self.row, self.root)
        self.assertEqual(args, ["env", "-u", "CLAUDE_CONFIG_DIR", "claude", "--resume", SESSION, "--effort", "high", "--name", "a chat's name"])
        self.assertEqual(shlex.split(shell_line(args)), args)
        self.row["login"] = "work"
        with self.assertRaisesRegex(Skip, "settings folder"):
            login_command(self.row, self.root)
        (self.root / ".claude-work").mkdir()
        self.assertEqual(login_command(self.row, self.root), ["env", f"CLAUDE_CONFIG_DIR={self.root}/.claude-work", "claude", *args[4:]])
        self.program("claude-work", "")
        self.assertEqual(login_command(self.row, self.root), ["claude-work", *args[4:]])
        own = self.write(".local/bin/claude-work", "")
        self.assertEqual(login_command(self.row, self.root), [own, *args[4:]])
        self.row["login"] = "unknown"
        with self.assertRaisesRegex(Skip, "unknown Claude account"):
            login_command(self.row, self.root)

    def test_flags_that_skip_permission_prompts(self):
        given = ["--model", "opus", "--dangerously-skip-permissions", "--permission-mode", "bypassPermissions", "--effort", "high"]
        self.assertEqual(wanted_flags(given, False), ["--model", "opus", "--effort", "high"])
        self.assertEqual(wanted_flags(given, True), given)
        self.assertEqual(wanted_flags(["--permission-mode", "plan"], False), ["--permission-mode", "plan"])
        self.assertNotIn("--dangerously-skip-permissions", login_command(self.row, self.root))
        self.assertIn("--dangerously-skip-permissions", login_command(self.row, self.root, True))

    def test_path_boundary_and_symlink(self):
        self.assertTrue(allowed(["/tmp/x"], SESSION, "/tmp/x/sub"))
        self.assertFalse(allowed(["/tmp/x"], SESSION, "/tmp/x2"))
        folder = self.root / "x"
        folder.mkdir()
        (folder / "escape").symlink_to(self.root / "elsewhere")
        self.assertFalse(allowed([str(folder)], SESSION, str(folder / "escape")))

    def test_mutation_refuses_all_nonallowlisted_targets(self):
        for action in ("send", "new-surface", "spinoff", "rename-tab"):
            with self.subTest(action=action), self.assertRaises(PermissionError):
                self.cmux.mutate(action, only=["/tmp/x"], row={**self.row, "cwd": "/tmp/x2"}, surface=SURFACE, workspace=WORKSPACE, command="claude")
        for command in ("claude\nrm x", "claude\\n rm x", "claude\x1b[A"):
            with self.assertRaises(PermissionError):
                self.cmux.mutate("send", only=None, row=self.row, surface=SURFACE, command=command)
        self.assertEqual(self.calls, [])
        self.cmux.mutate("send", only=[SESSION], row=self.row, surface=SURFACE, command="claude")
        self.assertEqual(self.calls, [["send", "--surface", SURFACE, "claude\\n"]])

    def test_a_workspace_that_is_gone_is_made_again(self):
        self.cmux.open_tab = None
        self.assertEqual(self.cmux.mutate("spinoff", only=None, row=self.row, command="claude"), "surface:2")
        [call] = self.calls
        self.assertEqual(call[:3], ["--json", "workspace", "create"])
        self.assertEqual(call[call.index("--focus") + 1], "false")


class Routes(Base):
    def test_without_in_place_nothing_is_typed(self):
        self.blank_tab()
        with self.assertRaisesRegex(Skip, "its tab is there and blank. Type this in it: env -u CLAUDE_CONFIG_DIR claude --resume " + SESSION + " --effort high . Or"):
            route(self.cmux, self.source, self.options(), self.row)
        bare = self.options()
        del bare.in_place  # what a caller that has never heard of it gives
        with self.assertRaisesRegex(Skip, "its tab is there and blank"):
            route(self.cmux, self.source, bare, self.row)
        self.assertIn("its tab is there and blank", self.results()[0])
        self.assertEqual(self.writes(), [])
        self.assertTrue(reader.claim(SESSION), "a chat that was only looked at is taken for one that opens")

    def test_in_place_needs_an_empty_prompt(self):
        self.blank_tab()
        with self.assertRaisesRegex(Skip, "new tabs only"):
            route(self.cmux, self.source, self.options(new_tabs_only=True, in_place=True), self.row)
        options = self.options(in_place=True)
        action, surface, _, command = route(self.cmux, self.source, options, self.row)
        self.assertEqual((action, surface), ("send", SURFACE))
        once = ["/fake/cmux", "restore", "--surface", SURFACE, "claude", SESSION]
        self.assertEqual(shlex.split(command), once + ["||"] + once)  # one retry after a cmux conflict
        for prompt in ("worktree % typed-text", "", "Continue? [y/N]"):
            self.prompt = prompt
            with self.assertRaisesRegex(Skip, "empty login-shell prompt"):
                route(self.cmux, self.source, options, self.row)
        self.prompt = "worktree % "
        self.foreground += "123 123 vim\n"
        with self.assertRaisesRegex(Skip, "empty login-shell prompt"):
            route(self.cmux, self.source, options, self.row)
        self.assertEqual(self.writes(), [])

    def test_in_place_types_once(self):
        self.blank_tab()
        self.assertEqual(self.results(in_place=True), ["reopened in place"])
        self.assertEqual([c[:3] for c in self.writes()], [["send", "--surface", SURFACE]])

    def test_in_place_on_another_login_starts_it_without_cmux_restore(self):
        self.blank_tab(arguments=["claude-work"])
        command = route(self.cmux, self.source, self.options(in_place=True), self.row)[3]
        self.assertEqual(shlex.split(command), ["env", "-u", "CLAUDE_CONFIG_DIR", "claude", "--resume", SESSION, "--effort", "high"])

    def test_in_place_on_another_login_with_keep_permissions(self):
        self.blank_tab(arguments=["claude-work"])
        command = route(self.cmux, self.source, self.options(in_place=True, keep_permissions=True), self.row)[3]
        self.assertIn("--dangerously-skip-permissions", command)

    def test_in_place_without_keep_permissions(self):
        self.blank_tab(arguments=["claude", "--dangerously-skip-permissions"])
        command = route(self.cmux, self.source, self.options(in_place=True), self.row)[3]
        self.assertNotIn(" restore ", command)

    def test_original_workspace_or_a_new_one(self):
        action, _, workspace, command = route(self.cmux, self.source, self.options(), self.row)
        self.assertEqual((action, workspace), ("new-surface", WORKSPACE))
        self.assertEqual(shlex.split(command), ["env", "-u", "CLAUDE_CONFIG_DIR", "claude", "--resume", SESSION, "--effort", "high"])
        self.assertIn("--dangerously-skip-permissions", route(self.cmux, self.source, self.options(keep_permissions=True), self.row)[3])
        self.layout.clear()
        self.assertEqual(route(self.cmux, self.source, self.options(), self.row)[0], "spinoff")

    def test_two_tabs_with_the_chat_or_another_folder(self):
        self.blank_tab()
        self.record["working_directory"] = "/elsewhere"
        with self.assertRaisesRegex(Skip, "folder differs"):
            route(self.cmux, self.source, self.options(in_place=True), self.row)
        self.workspaces[0]["panes"][0]["surfaces"].append({"id": SURFACE.replace("2", "4"), "type": "terminal"})
        with self.assertRaisesRegex(Skip, "multiple current surfaces"):
            route(self.cmux, self.source, self.options(in_place=True), self.row)

    def test_other_agents(self):
        for kind, want in (("codex", ["codex", "resume", SESSION]), ("antigravity", ["agy", "--conversation", SESSION])):
            self.assertEqual(shlex.split(route(self.cmux, self.source, self.options(), {**self.row, "kind": kind})[3]), want)


class LedgerTests(Base):
    def test_ledger_transitions_and_retry(self):
        generation = "1-123"
        ledger = Ledger(self.state)
        with self.assertRaises(ValueError):
            ledger.transition(generation, KEY, "dispatched")
        ledger.transition(generation, KEY, "reserved", "2-321")
        self.assertEqual(Ledger(self.state).pending(generation, KEY), "reserved")
        ledger.transition(generation, KEY, "dispatched")
        ledger.transition(generation, KEY, "uncertain")
        with self.assertRaises(ValueError):
            ledger.transition(generation, KEY, "reserved")
        ledger.transition(generation, KEY, "reserved", retry=True)
        ledger.transition(generation, KEY, "dispatched")
        ledger.transition(generation, KEY, "verified")
        with self.assertRaises(ValueError):
            ledger.transition(generation, KEY, "reserved", retry=True)

    def test_crash_reservations_are_uncertain_until_observed(self):
        generation = "1-123"
        ledger = Ledger(self.state)
        ledger.transition(generation, KEY, "reserved", "2-321")
        ledger.reconcile(SimpleNamespace(liveness=lambda *_: "absent"), "2-321")
        self.assertEqual(ledger.pending(generation, KEY), "uncertain")
        self.assertTrue(ledger.other_pending("3-456", KEY))
        ledger.reconcile(SimpleNamespace(liveness=lambda *_: "live"), "2-321")
        self.assertEqual(ledger.pending(generation, KEY), "verified")
        self.assertTrue(Ledger(self.state).seen("2-321", KEY))

    def test_flock_blocks_a_concurrent_process(self):
        program = ("import sys; from pathlib import Path; from snapshot import lock\n"
                   "try:\n"
                   "    with lock(Path(sys.argv[1]), blocking=False): print('acquired')\n"
                   "except BlockingIOError: print('blocked')\n")

        def contend():
            return real_run([sys.executable, "-c", program, str(self.state)], env={**os.environ, "PYTHONPATH": str(HERE.parent)}, text=True, timeout=10, capture_output=True).stdout.strip()
        with lock(self.state):
            self.assertEqual(contend(), "blocked")
        self.assertEqual(contend(), "acquired")


class Recovering(Base):
    def test_a_dry_run_opens_and_writes_nothing(self):
        before = self.tree()
        self.assertEqual(self.results(yes=False), ["would open new tab"])
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.tree(), before)

    def test_it_comes_back_once(self):
        self.assertEqual(self.results(), ["new tab"])
        [made, renamed] = self.writes()
        self.assertEqual(made[made.index("--command") + 1], f"env -u CLAUDE_CONFIG_DIR claude --resume {SESSION} --effort high")
        self.assertEqual(renamed, ["rename-tab", "--surface", "surface:2", "--title", "An old tab"])
        self.assertEqual(Ledger(self.state).pending("1-123", KEY), "verified")
        self.assertFalse(reader.claim(SESSION), "another piece could open it a second time now")
        self.calls.clear()
        self.assertEqual(self.results(), ["already live"])
        self.live = "absent"
        self.assertIn("already verified", self.results(retry_uncertain=True)[0])
        self.assertEqual(self.writes(), [])

    def test_keep_permissions(self):
        self.results(keep_permissions=True)
        self.assertIn("--dangerously-skip-permissions", self.writes()[0][self.writes()[0].index("--command") + 1])

    def test_what_was_closed_on_purpose_stays_closed(self):
        reader.note_closed(SESSION)
        for more in ({}, {"all": True}, {"only": [str(self.folder)]}, {"retry_uncertain": True}):
            self.assertEqual(self.results(**more), ["closed after its report, left closed"], more)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.results(only=[SESSION]), ["new tab"])

    def test_wanted_again(self):
        reader.note_closed(SESSION)
        reader.note_closed(SESSION, closed=False)
        self.assertEqual(self.results(), ["new tab"])

    def test_not_while_another_piece_opens_it(self):
        self.assertTrue(reader.claim(SESSION))
        self.assertEqual(self.results(), ["skipped, it is being opened already"])
        self.assertEqual(self.writes(), [])
        self.assertIsNone(Ledger(self.state).pending("1-123", KEY))
        self.write(f"{reader.SHARED}/opening.json", {SESSION: int(time.time()) - 121})
        self.assertEqual(self.results(), ["new tab"])

    def test_finished_chats_only_with_all(self):
        self.status = "done"
        self.assertEqual(self.results(), ["done, left closed"])
        self.assertEqual(self.results(all=True), ["new tab"])

    def test_doubts(self):
        for change, want in ((lambda: setattr(self, "live", "unknown"), "liveness unknown"), (lambda: self.row.update(cwd="/nowhere"), "working directory is missing"),
                             (lambda: self.row.update(login="unknown"), "unknown Claude account"), (lambda: self.row.update(session_id="not-an-id"), "invalid session id"),
                             (lambda: self.saved["generations"]["2-321"].update(seen_live=[KEY]), "seen live in this generation")):
            live, row, seen = self.live, dict(self.row), list(self.saved["generations"]["2-321"]["seen_live"])
            change()
            self.assertIn(want, self.results()[0])
            self.live = live
            self.row.clear()
            self.row.update(row)
            self.saved["generations"]["2-321"]["seen_live"] = seen
        self.assertEqual(self.writes(), [])

    def test_a_launch_that_cannot_be_confirmed_is_not_repeated(self):
        real = self.cmux.runner

        def dies(argv, **kw):
            out = real(argv, **kw)
            self.live = "absent"
            return out
        self.cmux.runner = dies
        self.assertEqual(self.results(), ["skipped, launch uncertain"])
        self.assertIn("uncertain previous launch", self.results()[0])
        self.assertEqual(sum("new-surface" in c for c in self.calls), 1)

    def test_chat_lost_across_two_restarts_is_found_while_its_tab_remains(self):
        """A branched chat stayed blank after one restart, and then a second restart hid it."""
        first, second, self.now_running = "1-100", "2-200", "3-300"
        self.saved = {"generations": {
            first: {"started_at": 100, "frozen_at": 200, "best": {KEY: self.row}, "seen_live": [KEY]},
            second: {"started_at": 200, "frozen_at": 300, "best": {}, "seen_live": []},
            self.now_running: {"started_at": 300, "frozen_at": None, "best": {}, "seen_live": []},
        }}
        self.blank_tab()
        self.layout[0]["panels"] = [{"id": SURFACE, "terminal": {"resumeBinding": {"kind": "claude", "checkpointId": SESSION}}}]
        self.assertEqual(self.results(yes=False, in_place=True), ["would reopen in place"])
        self.assertEqual(self.results(in_place=True), ["reopened in place"])
        self.assertEqual(Ledger(self.state).pending(first, KEY), "verified")
        self.live = "absent"
        self.assertIn("already verified", self.results(yes=False, in_place=True)[0])
        self.saved["generations"][second]["seen_live"] = [KEY]  # it came back, then was closed
        self.assertEqual(self.results(yes=False), [])
        self.saved["generations"][second]["seen_live"] = []
        self.layout[0]["panels"] = []  # its tab was closed
        self.assertEqual(self.results(yes=False), [])


class Main(Base):
    def run_main(self, *words):
        out, seen = io.StringIO(), []

        def fake(options, *_):
            seen.append(options)
            return "1-123", [{"kind": "claude", "session_id": SESSION, "status": "waiting", "cwd": str(self.folder), "title": "a|b", "result": "new tab"}], False
        with patch("recover.recover", fake), patch("recover.notify") as notify, contextlib.redirect_stdout(out):
            code = recovery.main(list(words))
        return code, out.getvalue(), seen[0], notify.call_args_list

    def test_what_has_to_be_asked_for(self):
        code, out, options, notes = self.run_main()
        self.assertEqual((code, options.yes, options.in_place, options.keep_permissions, options.all, notes), (0, False, False, False, False, []))
        self.assertIn("a\\|b", out)
        code, out, options, notes = self.run_main("--yes", "--in-place", "--keep-permissions", "--json")
        self.assertEqual((options.yes, options.in_place, options.keep_permissions, len(notes)), (True, True, True, 1))
        self.assertEqual(json.loads(out)["generation"], "1-123")
        self.assertIn("new tab", (self.root / ".local/state/agent-launcher/recovery/last-report.md").read_text())

    def test_the_pieces_share_one_folder(self):
        self.assertEqual(recovery.SHARED, reader.SHARED)


if __name__ == "__main__":
    unittest.main()
