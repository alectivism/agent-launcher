"""Tests for the last reply in the chat list. Run: /usr/bin/python3 -m unittest discover -s alfred/tests -v"""
import os
import unittest
from unittest import mock

from test_agentfiles import A, B, PROJ, Files, af, user  # puts the workflow folder on sys.path
import agentchats as ac


def said(text, model="m", mid=None, **extra):
    message = {"role": "assistant", "model": model, "content": [{"type": "text", "text": text}]}
    if mid:
        message["id"] = mid
    return dict({"type": "assistant", "message": message}, **extra)


def codex_said(role, text):
    kind = "output_text" if role == "assistant" else "input_text"
    return {"type": "response_item", "payload": {"type": "message", "role": role,
                                                 "content": [{"type": kind, "text": text}]}}


def grok_said(role, *blocks):
    return {"role": role, "message": {"content": [{"type": "text", "text": b} if isinstance(b, str) else b
                                                  for b in blocks]}}


class LastReply(Files):
    def last(self, agent, sid=A, cwd=PROJ, env=None):
        return af.last_reply(agent, sid, cwd, home=self.home, env=env or {})

    def test_claude(self):
        self.claude(A, [user("old"), said("old reply"), user("Fix it"),
                        said("First part", mid="m1"),
                        {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use"}]}},
                        said("Second part", mid="m1"),
                        user([{"type": "tool_result", "content": "output"}]),
                        said("side", isSidechain=True), user("side ask", isSidechain=True), user("meta", isMeta=True),
                        said("No response requested.", model="<synthetic>"), user("<command-name>/x</command-name>"),
                        "{broken"])
        self.assertEqual(self.last("claude"), ("Fix it", "First part\n\nSecond part"))
        self.assertEqual(self.last("claude", cwd="/elsewhere"), ("Fix it", "First part\n\nSecond part"))

    def test_claude_folder_of_the_cwd_wins_and_config_dir(self):
        self.claude(A, [said("right one")])
        self.claude(A, [said("other folder")], slug="-aaa")
        self.assertEqual(self.last("claude")[1], "right one")
        self.claude(B, [said("other login")], root="other")
        self.assertEqual(self.last("claude", B, env={"CLAUDE_CONFIG_DIR": os.path.join(self.home, "other")})[1],
                         "other login")

    def test_codex(self):
        self.codex(A, [codex_said("user", "Add a test"), codex_said("assistant", "Done."),
                       codex_said("user", "<environment_context>x"), codex_said("developer", "rules"), "junk"])
        self.assertEqual(self.last("codex"), ("Add a test", "Done."))
        self.assertEqual(self.last("codex", env={"CODEX_HOME": os.path.join(self.home, "none")}), ("", ""))

    def test_agy(self):
        self.write(f".gemini/antigravity-cli/brain/{A}/.system_generated/logs/transcript_full.jsonl", [
            {"type": "USER_INPUT", "content": "<USER_REQUEST>\nWhy?\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x"},
            {"type": "PLANNER_RESPONSE", "content": "Because."},
            {"type": "PLANNER_RESPONSE", "tool_calls": []},
            {"type": "GENERIC", "content": "tool output"}])
        self.assertEqual(self.last("agy"), ("Why?", "Because."))

    def test_grok(self):
        self.write(f".grok/agent-host/projects/p/agent-transcripts/{A}/{A}.jsonl", [
            grok_said("user", "<timestamp>now</timestamp>\n<user_query>\nHello\n</user_query>"),
            grok_said("assistant", "Hi there", {"type": "tool_use"}),
            grok_said("assistant", {"type": "tool_use"}),
            grok_said("user", "<system_reminder>x</system_reminder>")])
        self.assertEqual(self.last("grok"), ("Hello", "Hi there"))

    def test_capped_and_only_the_tail_is_read(self):
        self.claude(A, [user("too far back"), {"type": "system", "text": "z" * af.TAIL}, said("w\ud800\x1b" * 5000)])
        self.assertEqual(self.last("claude"), ("", "w" * 4000))

    def test_unknown_or_unreadable(self):
        self.claude(A, b"\x00\xff\xfe\x80garbage\n\x9c{{{\n" + b"[" * 100000)
        os.makedirs(os.path.join(self.home, f".claude/projects/-Users-x-proj/{B}.jsonl"))
        for args in (("claude", A), ("claude", B), ("claude", "../../x"), ("nope", A), ("codex", A), ("agy", A),
                     ("grok", A)):
            self.assertEqual(self.last(*args), ("", ""), args)


class Rows(Files):
    def setUp(self):
        super().setUp()
        cache = os.path.join(self.home, "cache")
        for patch in (mock.patch.object(ac, "CACHE", cache),
                      mock.patch.object(ac, "VAULT_CACHE", os.path.join(cache, "recent-chats.json"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.row = {"key": f"claude:{A}", "agent": "claude", "id": A, "cwd": PROJ, "title": "Login", "ts": 1000.0}

    def test_row_without_a_reply(self):
        row = ac.chat_row(self.row)
        self.assertEqual(row["mods"]["cmd"]["subtitle"], "Copy the session ID")
        self.assertEqual(row["mods"]["cmd"]["variables"]["action"], "copy_id")
        self.assertEqual(row["text"], {"copy": A, "largetype": "Login"})
        self.assertNotIn("quicklookurl", row)
        self.assertTrue(row["subtitle"].endswith(ac.ago(1000.0)))

    def test_row_with_a_reply(self):
        reply = "All\nfixed " + "r" * 3000
        row = ac.chat_row(dict(self.row, user="Fix it", reply=reply))
        self.assertTrue(row["subtitle"].endswith("  ·  " + ac.short(reply, 100)))
        self.assertEqual(row["mods"]["cmd"]["subtitle"], "Copy the last reply")
        self.assertEqual(row["mods"]["cmd"]["variables"]["action"], "copy_reply")
        self.assertNotIn(reply, row["mods"]["cmd"]["variables"].values())
        self.assertEqual(row["text"], {"copy": reply, "largetype": reply[:2000]})
        hinted = ac.chat_row(dict(self.row, reply=reply), "type your message")
        self.assertTrue(hinted["subtitle"].endswith("type your message"))
        self.assertNotIn("fixed", hinted["subtitle"])

    def test_quick_look_page_is_written_once(self):
        r = dict(self.row, user="Fix it", reply="Fixed.")
        with mock.patch.object(ac, "ago", return_value="2d ago"):
            path = ac.chat_row(r)["quicklookurl"]
            self.assertEqual(path, os.path.join(ac.CACHE, "replies", f"claude-{A}.md"))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), f"# Login\n\n{PROJ} · {ac.label('claude')} · 2d ago\n\n"
                                           "## You\n\nFix it\n\n## Reply\n\nFixed.\n")
            self.assertEqual(os.stat(os.path.dirname(path)).st_mode & 0o777, 0o700)
            os.utime(path, (1, 1))
            ac.chat_row(r)
            self.assertEqual(os.stat(path).st_mtime, 1)
            ac.chat_row(dict(r, reply="Changed."))
            self.assertNotEqual(os.stat(path).st_mtime, 1)

    def test_refresh_keeps_replies_for_the_newest_rows_and_open_chats_use_them(self):
        rows = [dict(self.row, key=f"claude:{i}", id=f"{i:08d}", ts=float(i)) for i in range(45)]

        def fake(agent, sid, cwd):
            if int(sid) == 44:
                raise OSError("unreadable")
            return "u" * 5000, "reply " + sid

        with mock.patch.object(ac, "cmux_path", return_value=""), mock.patch.object(ac, "project_folders", return_value=[]), \
                mock.patch.object(af, "recent_chats", return_value=rows), mock.patch.object(af, "last_reply", fake):
            ac.refresh_vault()
        saved = ac.load_json(ac.VAULT_CACHE, {})["rows"]
        self.assertEqual([int(r["id"]) for r in saved if "reply" in r], list(range(5, 44)))
        self.assertEqual(len(saved[43]["user"]), 4000)
        bare = {k: v for k, v in saved[43].items() if k not in ("user", "reply")}
        self.assertEqual(ac.chat_row(bare)["text"]["copy"], "reply 00000043")

    def test_copy_reply(self):
        with mock.patch.object(af, "last_reply", return_value=("q", "Réponse")) as read, \
                mock.patch.object(ac.subprocess, "run") as run:
            self.assertEqual(ac.do_chat("copy_reply", "claude", A, PROJ), ("Copied the last reply", ""))
        read.assert_called_once_with("claude", A, PROJ)
        self.assertEqual(run.call_args[0][0], ["pbcopy"])
        self.assertEqual(run.call_args[1]["input"], "Réponse")
        with mock.patch.object(af, "last_reply", return_value=("", "")), mock.patch.object(ac.subprocess, "run") as run:
            self.assertEqual(ac.do_chat("copy_reply", "claude", A, PROJ), ("No reply to copy", ""))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
