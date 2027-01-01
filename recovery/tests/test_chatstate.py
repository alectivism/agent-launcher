"""Which cmux runs, which chats live in it, whose login they use and how their transcripts end."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "shared/tests"), str(HERE.parent)]
import chatstate  # noqa: E402
from chatstate import ChatState, panel_binding  # noqa: E402
from fake_cmux import Sandbox  # noqa: E402

START = "Fri Jan 02 15:40:08 2026"


class ChatStateTests(Sandbox):
    def setUp(self):
        super().setUp()
        self.root = Path(self.home)
        self.state = ChatState(home=self.root, runner=self.table)
        self.process_rows = f"12 {START} /bin/zsh\n"
        self.cmux_start = START
        self.other_rows = ""

    def table(self, args, **kwargs):
        if args[1:] == ["-axo", "pid=,lstart=,comm="]:
            rows = "1 Fri Jan 02 15:00:00 2026 /sbin/launchd\n" + self.other_rows
            if self.cmux_start:
                rows += f"123 {self.cmux_start} /Applications/cmux.app/Contents/MacOS/cmux\n"
            return subprocess.CompletedProcess(args, 0, rows, "")
        if args[1:] == ["-axo", "pid=,lstart=,args="]:
            return subprocess.CompletedProcess(args, 0, self.process_rows, "")
        self.fail("unexpected ps call")

    def fixture(self, *entries):
        self.state.metadata_cache.clear()  # files written within one tick can have the same size and time
        return self.write("synthetic.jsonl", "".join(json.dumps(entry) + "\n" for entry in entries))

    @staticmethod
    def message(text, role="assistant", **extra):
        return {"type": role, "message": {"content": text}, **extra}

    def test_the_stand_in_is_the_only_cmux(self):
        self.assertEqual(chatstate.cmux_binary(), self.fake.path)

    def test_cmux_bin_names_the_cmux(self):
        os.environ["CMUX_BIN"] = "/elsewhere/cmux"
        self.assertEqual(chatstate.cmux_binary(), "/elsewhere/cmux")

    def test_final_assistant_paragraph(self):
        for text, expected in [
            ("This chat's work is done and it's safe to close.", "done"),
            ("🟢 **Safe to close:** merged", "done"),
            ("Not done: waiting on your reply", "waiting"),
            ("safe to close once you've checked X", "waiting"),
            ("Safe to close after CI passes", "waiting"),
            ("The migration is all done. Deployment still needs approval.", "waiting"),
            ("The first three are all done. Two remain.", "waiting"),
            ("The requested line was 'safe to close'.", "waiting"),
            ("Are we all done?", "waiting"),
            ("The checks passed.\n\nEverything is all done.", "done"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(self.state.metadata(self.fixture(self.message(text)))["status"], expected)

    def test_interrupted_user_or_tool_result_and_sidechain_ignored(self):
        for content in ["Please make the change", [{"type": "tool_result", "content": "yes"}]]:
            with self.subTest(content=content):
                path = self.fixture(self.message("All done."), self.message(content, role="user"), self.message("Safe to close.", isSidechain=True))
                self.assertEqual(self.state.metadata(path)["status"], "interrupted")

    def test_clean_exit_requires_explicit_record(self):
        path = self.fixture(self.message("All done."))
        self.assertFalse(self.state.metadata(path, classify=False)["clean_exit"])
        for record, clean in (({"type": "session-end", "reason": "exit"}, True), ({"type": "session-end", "reason": "crash"}, False), ({"type": "system", "subtype": "session_end"}, True)):
            path = self.fixture(self.message("All done."), record)
            self.assertEqual(self.state.metadata(path, classify=False)["clean_exit"], clean, record)
        path = self.fixture({"type": "session-end", "reason": "exit"}, self.message("I am back."))
        self.assertFalse(self.state.metadata(path, classify=False)["clean_exit"])

    def test_generation_uses_process_start_to_detect_reused_pid(self):
        self.write(self.state.sentinel_path, "pid=123\n")
        original = self.state.generation()
        self.assertTrue(original.startswith("123-"))
        self.cmux_start = "Fri Jan 02 15:40:10 2026"
        self.assertNotEqual(original, self.state.generation())
        self.cmux_start = None
        self.assertIsNone(self.state.generation())

    def test_generation_survives_a_second_cmux_that_overwrote_the_sentinel(self):
        self.write(self.state.sentinel_path, "pid=123\n")
        original = self.state.generation()
        self.write(self.state.sentinel_path, "pid=999\n")
        self.assertEqual(self.state.generation(), original)  # 999 is gone
        self.other_rows = "999 Sat Jan 03 01:00:00 2026 /usr/bin/python3\n"
        self.assertEqual(self.state.generation(), original)  # its pid was reused by another program
        self.state.sentinel_path.unlink()
        self.assertEqual(self.state.generation(), original)  # the second cmux quit cleanly and removed the file

    def test_sessions_use_process_start_and_wrapper_arguments(self):
        start = int(time.mktime(time.strptime(START)))
        self.process_rows += (
            f"123 {START} /bin/claude\n"
            f"456 {START} /usr/bin/env node /bin/codex resume codex-chat\n"
            f"457 {START} /bin/claude-work --resume work-chat\n"
            f"789 {START} /bin/agy\n"
        )
        path = self.write(".claude/sessions/123.json", {"pid": 123, "sessionId": "claude-chat", "startedAt": (start + 1) * 1000}, start + 2)
        self.write(".cmuxterm/antigravity-hook-sessions.json", {"sessions": {
            "stale": {"pid": 789, "pidStartSeconds": start - 60, "sessionId": "stale"},
            "agy-chat": {"pid": 789, "pidStartSeconds": start, "sessionId": "agy-chat"},
        }})
        self.assertEqual(self.state.live_sessions(), {("claude", "claude-chat"), ("codex", "codex-chat"), ("claude", "work-chat"), ("antigravity", "agy-chat")})
        self.assertEqual(self.state.liveness("agy", "agy-chat"), "live")
        os.utime(path, (start - 1, start - 1))
        self.assertEqual(self.state.liveness("claude", "claude-chat"), "absent")
        self.process_rows = ""
        self.assertEqual(self.state.liveness("claude", "claude-chat"), "unknown")

    def test_an_unreadable_file_makes_liveness_unknown(self):
        self.write(".cmuxterm/codex-hook-sessions.json", "{half")
        self.assertEqual(self.state.liveness("codex", "x"), "unknown")
        self.assertEqual(self.state.liveness("claude", "x"), "absent")
        self.assertEqual(self.state.liveness("claude", "../x"), "unknown")
        self.write(".claude/sessions/12.json", "{half")
        self.assertEqual(self.state.liveness("claude", "x"), "unknown")

    def test_layout_drops_browser_data_and_extracts_binding(self):
        panel = {"id": "fake-surface", "type": "terminal", "terminal": {
            "resumeBinding": {"kind": "claude", "checkpointId": "chat", "cwd": "/tmp/x"},
            "agent": {"launchCommand": {"arguments": ["claude", "--effort", "high", "--unknown", "x", "--model=opus"]}},
        }}
        self.write(self.state.layout_path, {"windows": [{"tabManager": {"workspaces": [{"stableId": "workspace", "panels": [{"type": "browser", "blob": "browser data"}, panel]}]}}]})
        [workspace] = self.state.layout()
        self.assertEqual(workspace["panels"], [panel])
        self.assertEqual(panel_binding(panel)["launch_flags"], ["--effort", "high", "--model", "opus"])
        for broken in ("[]", "{}", '{"windows": [{}]}', '{"windows": null}'):
            self.write(self.state.layout_path, broken)
            with self.assertRaises(ValueError):
                self.state.layout()

    def test_the_login_in_a_binding(self):
        def login(**more):
            return panel_binding({"terminal": {"resumeBinding": {"kind": "claude", "checkpointId": "chat", **more}}})["binding_login"]
        self.assertEqual(login(), "default")
        self.assertEqual(login(command="claude --resume chat"), "default")
        self.assertEqual(login(command="/x/bin/claude-work --resume chat"), "work")
        self.assertEqual(login(environment={"CLAUDE_CONFIG_DIR": "/Users/sam/.claude-work"}), "work")
        self.assertEqual(login(environment={"CLAUDE_CONFIG_DIR": "/Users/sam/.claude"}), "default")
        self.assertIsNone(panel_binding({"terminal": {"resumeBinding": {"kind": "claude", "checkpointId": "a b"}}}))
        self.assertIsNone(panel_binding({"terminal": {"resumeBinding": {"kind": "other", "checkpointId": "chat"}}}))

    def test_login_uses_transcript_owner_and_rechecks_changed_account_config(self):
        for path, owner in [(".claude.json", "first-owner"), (".claude-work/.claude.json", "second-owner")]:
            self.write(path, {"oauthAccount": {"accountUuid": owner}})
        path = self.write("owned.jsonl", json.dumps(self.message("Waiting.", ownerAccountUuid="second-owner")) + "\n")
        self.assertEqual(self.state.metadata(path)["login"], "work")
        self.write(".claude-work/.claude.json", {"oauthAccount": {"accountUuid": "somebody"}})
        self.assertEqual(self.state.metadata(path)["login"], "unknown")
        path = self.fixture({"type": "session-owner", "accountUuid": "first-owner"}, self.message("Hi"))
        self.assertEqual(self.state.metadata(path)["login"], "default")

    def test_with_one_login_every_chat_is_its(self):
        self.write(".claude.json", {"oauthAccount": {"accountUuid": "new-owner"}})
        path = self.fixture(self.message("Hi", ownerAccountUuid="earlier-owner"))
        self.assertEqual(self.state.metadata(path)["login"], "default")


if __name__ == "__main__":
    unittest.main()
