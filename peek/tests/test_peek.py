"""The preview's helper: what it reads, when it asks first, what it closes and opens. The Swift side has its own test: cmux-peek --self-test."""
import contextlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../../shared/tests"), os.path.join(HERE, ".."), os.path.join(HERE, "../../shared")]
import peek  # noqa: E402
import reader  # noqa: E402
from fake_cmux import CLOSERS, OPENERS, Sandbox, codex_turn, real_run, says, uses, you  # noqa: E402

DONE = "It works.\n\nSafe to close: merged"


class Base(Sandbox):
    def setUp(self):
        super().setUp()
        self.use(reader)
        self.t = self.now - 600
        self.a = self.chat("Alpha", [you("Go", self.t), says(DONE, self.t + 60)])
        self.at = str(reader.last_turn(self.a.path, "claude")["reply_at"])

    def click(self, chat=None, path=None, at=None):
        """A click on Close, with the reply that the preview shows."""
        c = chat or self.a
        return peek.close(c.ws, c.surface, path or c.path, c.agent, at or self.at)

    def untouched(self):
        self.assertEqual(self.fake.calls(*CLOSERS), [])
        self.assertEqual(reader.closed_on_purpose(), set())


class Reading(Base):
    def test_reply(self):
        self.append(self.a, uses("Bash", self.t + 90))
        out = peek.reply(self.a.path, "claude")
        self.assertEqual((out["text"], out["you"], int(out["at"])), (DONE, "Go", int(self.t + 60)))
        path = self.write("agy.jsonl", json.dumps({"type": "PLANNER_RESPONSE", "content": "Hi", "created_at": "2026-01-02T03:04:05Z"}))
        self.assertEqual(peek.reply(path, "antigravity")["text"], "Hi")

    def test_find(self):
        b = self.chat("Beta", codex_turn("Go", DONE, self.t), agent="codex")
        self.assertEqual(peek.find(b.surface.lower()), {"path": b.path, "agent": "codex", "session": b.session})
        self.assertEqual(peek.find("nothing"), {})
        os.remove(self.a.path)
        self.assertEqual(peek.find(self.a.surface), {})
        self.assertEqual(self.fake.calls(), [])


class Closing(Base):
    def test_one_click(self):
        other, _ = self.fake.tab(self.a.ws, "a shell")
        self.assertEqual(self.click(), {"closed": True})
        self.assertEqual(self.fake.open_tabs(), {other})
        self.assertEqual(reader.closed_on_purpose(), {self.a.session})

    def test_the_last_tab_goes_with_its_workspace(self):
        self.assertEqual(self.click(), {"closed": True})
        self.assertEqual([c[0] for c in self.fake.calls(*CLOSERS)], ["workspace.close"])

    def test_it_asks_when_the_chat_went_on(self):
        for lines in ([you("More", self.t + 90)], [you("More", self.t + 90), says(DONE, self.t + 99)], [uses("Bash", self.t + 99)]):
            self.transcript(self.a, [you("Go", self.t), says(DONE, self.t + 60), *lines])
            self.assertEqual(self.click(), {"ask": "It went on since. Close anyway?"})
        self.untouched()

    def test_it_asks_when_another_chat_is_in_the_tab(self):
        other = self.write("other.jsonl", json.dumps(says(DONE, self.t + 60)))
        self.assertIn("Another chat", self.click(path=other)["ask"])
        del self.processes[self.a.pid]
        self.assertIn("Another chat", self.click()["ask"])
        self.untouched()

    def test_it_asks_when_the_chat_in_the_tab_has_no_transcript_yet(self):
        old = self.write("old.jsonl", self.read(self.a.path))
        os.remove(self.a.path)
        self.assertIn("ask", self.click(path=old))

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_it_asks_about_the_message_box(self):
        self.fake.put("boxes", self.a.surface, {"agent": "claude", "state": "draft"})
        self.assertIn("Unsent text", self.click()["ask"])
        for box in ({}, {"agent": "claude", "state": "dialog"}):
            self.fake.put("boxes", self.a.surface, box)
            self.assertIn("can't be read", self.click()["ask"])
        self.untouched()

    def test_after_a_yes_it_closes_whatever_is_there(self):
        self.append(self.a, you("More", self.t + 90))
        self.assertEqual(peek.close(self.a.ws, self.a.surface, "asked"), {"closed": True})
        self.assertNotIn(self.a.surface, self.fake.open_tabs())

    def test_only_whole_ids(self):
        for ws, tab in (("", ""), (self.a.ws, ""), ("workspace:1", self.a.surface), (self.a.ws, self.a.ref)):
            with self.assertRaises(ValueError):
                peek.close(ws, tab, "asked")
        self.assertEqual(self.fake.calls(), [])

    def test_a_tab_that_is_gone_or_elsewhere(self):
        other = self.chat("Beta", self.a.lines)
        self.assertEqual(peek.close(other.ws, self.a.surface, "asked"), {"error": "This tab isn't there any more."})
        self.untouched()

    def test_a_refusal_undoes_the_note(self):
        self.fake.refuses("workspace.close")
        with self.assertRaises(OSError):
            self.click()
        self.assertEqual(reader.closed_on_purpose(), set())

    def test_an_unreadable_second_count_never_closes_the_workspace(self):
        other = self.chat("Beta", self.a.lines, ws=self.a.ws)
        self.fake.says("surface.list", None, "{}")
        with contextlib.suppress(OSError, ValueError, KeyError):
            self.click()
        self.assertIn(other.surface, self.fake.open_tabs())


class Opening(Base):
    def closed(self, chat):
        self.assertEqual(peek.close(chat.ws, chat.surface, "asked"), {"closed": True})
        self.processes.pop(chat.pid)
        return f"{chat.agent}:{chat.session}"

    def test_once(self):
        key = self.closed(self.a)
        self.assertEqual(peek.reopen(key), {"opened": True})
        [(name, words)] = self.fake.calls(*OPENERS)
        self.assertEqual((name, words[words.index("--command") + 1]), ("new-workspace", f"env -u CLAUDE_CONFIG_DIR claude --resume {self.a.session}"))
        self.assertEqual(reader.closed_on_purpose(), set())
        self.assertEqual(peek.reopen(key), {"error": "It is open already."})
        self.assertEqual(len(self.fake.calls(*OPENERS)), 1)

    def test_not_while_another_piece_opens_it(self):
        key = self.closed(self.a)
        self.assertTrue(reader.claim(self.a.session))
        self.assertEqual(peek.reopen(key), {"error": "It is open already."})
        self.assertEqual(self.fake.calls(*OPENERS), [])

    def test_open_already_in_another_tab(self):
        key = self.closed(self.a)
        again = self.chat("Alpha", self.a.lines)
        self.hook(again, sessionId=self.a.session)
        self.write(f".claude/sessions/{again.pid}.json", {"pid": again.pid, "sessionId": self.a.session, "status": "idle"})
        self.assertEqual(peek.reopen(key), {"error": "It is open already."})

    def test_other_agents_and_logins_beside_their_folder(self):
        stays = self.chat("Stays", self.a.lines)
        for agent, login, want in (("codex", "", "codex resume {}"), ("agy", "", "agy --conversation {}"), ("grok", "", "grok --resume {}"), ("claude", ".claude-work", "env CLAUDE_CONFIG_DIR={home}/.claude-work claude --resume {}")):
            c = self.chat("Beta", codex_turn("Go", DONE, self.t) if agent != "claude" else self.a.lines, agent=agent, login=login or ".claude")
            key = self.closed(c)
            self.assertEqual(peek.reopen(key.replace("agy:", "antigravity:")), {"opened": True})
            name, words = self.fake.calls(*OPENERS)[-1]
            self.assertEqual(words[words.index("--command") + 1], want.replace("{home}", self.home).format(c.session))
            self.assertEqual(name, "new-surface")
        self.assertIn(stays.surface, self.fake.open_tabs())

    def test_what_it_did_not_close_and_a_folder_that_is_gone(self):
        self.assertIn("error", peek.reopen("claude:" + self.a.session))
        self.assertIn("error", peek.reopen("claude:$(x)"))
        c = self.chat("Gone", self.a.lines, folder="gone")
        key = self.closed(c)
        os.rmdir(c.folder)
        self.assertIn("error", peek.reopen(key))
        self.assertEqual(self.fake.calls(*OPENERS), [])


class Program(Base):
    """Run as the app runs it: one line of JSON whatever happens."""

    def program_says(self, *words):
        r = real_run(["/usr/bin/python3", os.path.join(HERE, "../peek.py"), *words], capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(len(r.stdout.splitlines()), 1)
        return json.loads(r.stdout)

    def test_answers(self):
        self.assertEqual(self.program_says("reply", self.a.path, "claude")["text"], DONE)
        for words in ((), ("what",), ("reply", "/nowhere", "claude"), ("reply", self.a.path), ("close", "x", "y", "asked"), ("reopen", "nothing")):
            self.assertEqual(list(self.program_says(*words)), ["error"], words)

    def test_a_refusal_says_what_to_switch_on(self):
        self.fake.refuses("surface.list", "ERROR: Access denied")
        self.assertEqual(self.program_says("close", self.a.ws, self.a.surface, "asked"), {"error": peek.REFUSED})
        self.fake.says("surface.list", (1, "", "not_found: workspace"), always=True)
        self.assertEqual(self.program_says("close", self.a.ws, self.a.surface, "asked"), {"error": "This tab isn't there any more."})
        self.fake.says("surface.list", (1, "", "busy"), always=True)
        self.assertEqual(self.program_says("close", self.a.ws, self.a.surface, "asked"), {"error": "cmux rpc: busy"})


if __name__ == "__main__":
    unittest.main()
