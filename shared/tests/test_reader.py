"""What runs in the tabs, how each agent's transcript ends, and what its last line says."""
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
import reader  # noqa: E402
from fake_cmux import Sandbox, codex_event, codex_item, codex_turn, codex_you, gets, iso, says, uses, you  # noqa: E402

T = 1_790_000_000


class Base(Sandbox):
    def setUp(self):
        super().setUp()
        self.use(reader)

    def last(self, agent, *lines):
        return reader.last_turn(self.write("t.jsonl", "".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines)), agent)


class Times(unittest.TestCase):
    def test_any_number_of_digits_after_the_second(self):
        for digits in ("1", "12", "123", "123456", "123456789"):
            with self.subTest(digits=len(digits)):
                self.assertAlmostEqual(reader.epoch(f"2026-01-02T03:04:05.{digits}Z"), 1767323045 + float("0." + digits), places=5)
        self.assertEqual(reader.epoch("2026-01-02T03:04:05Z"), 1767323045)
        self.assertEqual(reader.epoch("2026-01-02T05:04:05.5+02:00"), 1767323045.5)

    def test_numbers_and_nonsense(self):
        self.assertEqual(reader.epoch(1767323045), 1767323045)
        self.assertEqual(reader.epoch(1767323045500), 1767323045.5)
        for stamp in (None, "", "yesterday", [], {}):
            self.assertEqual(reader.epoch(stamp), 0, stamp)

    def test_age_of_a_process(self):
        self.assertEqual([reader.age(x) for x in ("00:07", "02:03", "01:02:03", "2-01:02:03")], [7, 123, 3723, 2 * 86400 + 3723])


class ClosingLines(unittest.TestCase):
    def check(self, want, *lines):
        for line in lines:
            with self.subTest(line=line):
                self.assertEqual(reader.closing("The work.\n\n" + line)[0], want)

    def test_done(self):
        self.check("done", "Safe to close: all merged", "🟢 Safe to close: all merged", "🟢\ufe0f **Safe to close:** all merged", "**Safe to close**: all merged", "**🟢 Safe to close: all merged**",
                   "SAFE TO CLOSE: x", "Safe to close.", "Safe to close", "_Safe to close!_", "Safe to close: all merged\n\n")
        self.assertEqual(reader.closing("🟢 **Safe to close:** all *merged*.")[1], "all *merged*.")

    def test_it_waits_for_you(self):
        self.check("asks", "Needs you: pick one", "**Needs you:** pick one", "🟡 You: pick one", "🔴 **You:** pick one", "You: pick one", "⏳ Waiting: on you to sign in", "Waiting: for your answer", "Waiting: your answer")
        self.assertEqual(reader.closing("🟡 **You:** Merge it? Reply \"yes\".")[1], 'Merge it? Reply "yes".')

    def test_it_goes_on_or_waits_for_others(self):
        self.check("running", "Running: the build", "🔴 Running: the build", "**Running:** the build")
        self.check("waiting", "Waiting: on CI, then I merge", "⏳ Waiting: on the other chat", "Waiting: on yours truly, the bot")

    def test_ordinary_sentences(self):
        self.check("", "You can now run it.", "You're all set.", "You", "Your turn: run it", "Running the tests now.", "Waiting for CI.", "Waiting.", "Needs your review.", "Nothing is running: good", "")
        self.assertEqual(reader.closing(None), ("", ""))

    def test_safe_to_close_with_a_condition_or_a_question_is_not_done(self):
        self.check("", "Safe to close after CI passes", "Safe to close once you have merged it", "Safe to close: once you have merged it", "Safe to close: merged, unless you want the other fix too",
                   "Is it safe to close?", "Safe to close?", "Safe to close: is that right?", "Not safe to close: CI runs", "It is safe to close: yes", "It's not yet safe to close.", "🔴 Not safe to close")

    def test_only_the_last_line_counts(self):
        self.assertEqual(reader.closing("Safe to close: yes\n\nOne more thing: look at the log.")[0], "")
        self.assertEqual(reader.closing("You: pick one\nSafe to close: merged")[0], "done")

    def test_a_condition_after_the_colon_that_names_no_person(self):
        self.check("", "Safe to close: once CI passes", "Safe to close: after the deploy has finished")

    def test_a_no_after_the_colon(self):
        self.check("", "Safe to close: no, the build still runs", "Safe to close: not yet")

    def test_plain(self):
        self.assertEqual(reader.plain("See [the **page**](https://a.example/b), `x` and https://www.b.example/c?d", 99), "See the page, x and b.example")
        self.assertEqual(reader.plain("one two three", 8), "one two…")
        self.assertEqual(reader.plain(None, 8), "")


class Claude(Base):
    def test_a_reply_on_several_lines_of_the_file_is_one(self):
        turn = self.last("claude", you("Go", T), says("First part.", T + 1, "m1"), says("Second part.\nSafe to close: x", T + 2, "m1"))
        self.assertEqual(turn["text"], "First part.\n\nSecond part.\nSafe to close: x")
        self.assertEqual((turn["at"], turn["reply_at"], turn["you"], turn["you_at"]), (T + 2, T + 2, "Go", T))
        other = self.last("claude", you("Go", T), says("First.", T + 1, "m1"), says("Second.", T + 2, "m2"))
        self.assertEqual(other["text"], "Second.")

    def test_a_tool_after_the_text_means_the_turn_goes_on(self):
        turn = self.last("claude", you("Go", T), says("Safe to close: x", T + 1, "m1"), uses("Bash", T + 2, message="m1"))
        self.assertEqual((turn["text"], turn["pending"], turn["reply"]), ("", True, "Safe to close: x"))
        turn = self.last("claude", you("Go", T), uses("Bash", T + 1), gets("Safe to close: x", T + 2))
        self.assertEqual((turn["text"], turn["pending"]), ("", False))

    def test_esc(self):
        turn = self.last("claude", you("Go", T), says("Safe to close: x", T + 1), you("Go on", T + 2), you([{"type": "text", "text": "[Request interrupted by user]"}], T + 3))
        self.assertEqual((turn["text"], turn["over"], turn["reply"], turn["you"]), ("", True, "Safe to close: x", "Go on"))

    def test_an_api_error(self):
        turn = self.last("claude", you("Go", T), says("API Error: 529 Overloaded", T + 1, isApiErrorMessage=True))
        self.assertEqual((turn["text"], turn["error"], turn["over"], turn["reply"]), ("", "API Error: 529 Overloaded", True, ""))
        turn = self.last("claude", says("API Error", T, isApiErrorMessage=True), you("Again", T + 1), says("Done.", T + 2))
        self.assertEqual((turn["text"], turn["error"]), ("Done.", ""))

    def test_messages_no_person_typed(self):
        for line in (you("Stop hook feedback: go on", T + 2, isMeta=True), you("<task-notification>x</task-notification>", T + 2, origin={"kind": "task-notification"}, promptSource="system"),
                     you("From another chat: hi", T + 2, origin={"kind": "peer"}, promptSource="system", isMeta=True), you("Caveat: the messages below", T + 2), you("[Request interrupted by user]", T + 2),
                     you("This session is being continued from", T + 2, isCompactSummary=True), you("<system-reminder>date</system-reminder>", T + 2), {**you("A side task", T + 2), "isSidechain": True},
                     you("<local-command-stdout>x</local-command-stdout>", T + 2)):
            with self.subTest(line=line["message"]["content"]):
                self.assertEqual(self.last("claude", you("Go", T), says("Done.", T + 1), line)["you"], "Go")

    def test_a_background_task_that_reports_begins_a_turn(self):
        turn = self.last("claude", you("Go", T), says("Safe to close: x", T + 1), you("<task-notification>x</task-notification>", T + 2, origin={"kind": "task-notification"}, promptSource="system"))
        self.assertEqual(turn["text"], "")

    def test_a_message_from_another_chat_begins_a_turn(self):
        turn = self.last("claude", you("Go", T), says("Safe to close: x", T + 1), you("One more task", T + 2, origin={"kind": "peer"}, promptSource="system", isMeta=True))
        self.assertEqual(turn["text"], "")

    def test_a_message_sent_while_it_was_working(self):
        queued = {"type": "attachment", "timestamp": iso(T + 2), "attachment": {"type": "queued_command", "prompt": "And this", "origin": {"kind": "human"}}}
        turn = self.last("claude", you("Go", T), uses("Bash", T + 1), queued)
        self.assertEqual((turn["you"], turn["you_at"], turn["text"]), ("And this", T + 2, ""))

    def test_a_reminder_inside_a_message_is_left_out(self):
        self.assertEqual(self.last("claude", you("<system-reminder>a\nb</system-reminder>\nGo", T))["you"], "Go")

    def test_a_slash_command_was_typed_by_a_person(self):
        self.assertNotEqual(self.last("claude", you("<command-name>/deploy</command-name>\n<command-args></command-args>", T))["you"], "")

    def test_a_message_that_starts_with_a_tag(self):
        self.assertEqual(self.last("claude", you("<div> is broken", T, origin={"kind": "human"}, promptSource="typed"))["you"], "<div> is broken")

    def test_claude_codes_own_filler_is_no_reply(self):
        line = says("No response requested.", T + 1)
        line["message"]["model"] = "<synthetic>"
        self.assertEqual(self.last("claude", you("Go", T), line)["reply"], "")

    def test_broken_lines_are_skipped(self):
        turn = self.last("claude", "{half", "[1]", "null", '{"type": "user", "message": null}', '{"type": "assistant", "message": {"content": null}}', you("Go", T), says("Done.", T + 1), '{"type": "assist')
        self.assertEqual(turn["text"], "Done.")

    def test_an_empty_and_a_missing_file(self):
        self.assertEqual(self.last("claude")["text"], "")
        with self.assertRaises(OSError):
            reader.last_turn(os.path.join(self.home, "none"), "claude")

    def test_of_a_long_file_only_whole_lines_of_the_end_are_read(self):
        path = self.write("long.jsonl", "".join(json.dumps(says(f"reply {i} " + "é" * 50, T + i)) + "\n" for i in range(50)))
        found = list(reader.lines(path, size=1000))
        self.assertTrue(0 < len(found) < 10)
        self.assertEqual(found[-1]["message"]["content"][0]["text"][:8], "reply 49")


class OtherAgents(Base):
    def test_codex(self):
        turn = self.last("codex", *codex_turn("Go", "One.\n\nSafe to close: x", T))
        self.assertEqual((turn["text"], turn["at"], turn["over"], turn["you"]), ("One.\n\nSafe to close: x", T + 5, True, "Go"))

    def test_codex_while_it_works(self):
        done = codex_turn("Go", "Safe to close: x", T)
        self.assertEqual(self.last("codex", *done, codex_event("task_started", T + 9))["text"], "")
        for kind in ("function_call", "local_shell_call", "custom_tool_call"):
            turn = self.last("codex", *done, codex_event("task_started", T + 9), codex_item(kind, T + 10))
            self.assertEqual((turn["text"], turn["pending"], turn["over"], turn["reply"]), ("", True, False, "Safe to close: x"), kind)

    def test_codex_esc_and_a_turn_without_a_reply(self):
        for end in (codex_event("turn_aborted", T + 9), codex_event("task_complete", T + 9, last_agent_message=None)):
            turn = self.last("codex", *codex_turn("Go", "Safe to close: x", T), codex_event("task_started", T + 8), end)
            self.assertEqual((turn["text"], turn["over"], turn["pending"]), ("", True, False))

    def test_codex_messages_no_person_typed(self):
        for text in ("# AGENTS.md instructions for /x", "<environment_context>x</environment_context>", "<hook_prompt>go on</hook_prompt>"):
            self.assertEqual(self.last("codex", codex_you("Go", T), codex_you(text, T + 1))["you"], "Go", text)

    def test_the_line_that_wakes_codex_was_typed_by_a_script(self):
        line = "A message from another agent chat is waiting (a script typed this line, not a person). Read it with: cmux agent inbox"
        self.assertEqual(self.last("codex", codex_you("Go", T), codex_you(line, T + 1))["you"], "Go")

    def agy(self, kind, text, at, **more):
        return {"type": kind, "created_at": iso(at), "content": text, **more}

    def test_agy(self):
        asked = self.agy("USER_INPUT", "<USER_REQUEST>\nGo\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>", T)
        turn = self.last("agy", asked, self.agy("PLANNER_RESPONSE", "One.\nSafe to close: x", T + 1, status="DONE"))
        self.assertEqual((turn["text"], turn["at"], turn["you"]), ("One.\nSafe to close: x", T + 1, "Go"))
        turn = self.last("agy", asked, self.agy("PLANNER_RESPONSE", "I look.", T + 1, status="DONE", tool_calls=[{"name": "view"}]))
        self.assertEqual((turn["text"], turn["pending"], turn["reply"]), ("", True, "I look."))
        self.assertEqual(self.last("agy", asked, self.agy("PLANNER_RESPONSE", "Half of", T + 1, status="RUNNING"))["text"], "")
        self.assertEqual(self.last("agy", self.agy("USER_INPUT", "plain", T), self.agy("PLANNER_RESPONSE", None, T + 1))["you"], "plain")

    def grok(self, role, text, *more):
        return {"role": role, "message": {"content": [{"type": "text", "text": text}, *more]}}

    def test_grok(self):
        asked = self.grok("user", "<user_info>x</user_info>\n<user_query>\nGo\n</user_query>")
        turn = self.last("grok", asked, self.grok("assistant", "One.\nSafe to close: x"))
        self.assertEqual((turn["text"], turn["you"], turn["at"]), ("One.\nSafe to close: x", "Go", 0))
        turn = self.last("grok", asked, self.grok("assistant", "I look.", {"type": "tool_use", "name": "Read"}))
        self.assertEqual((turn["text"], turn["pending"]), ("", True))
        self.assertEqual(self.last("grok", asked, self.grok("user", "<system_reminder>x</system_reminder>"))["you"], "Go")

    def test_a_grok_line_without_content(self):
        self.assertEqual(self.last("grok", {"role": "assistant", "message": {}}, self.grok("assistant", "Done."))["text"], "Done.")


class Tabs(Base):
    def test_every_terminal_tab_and_no_browser(self):
        ws = self.fake.workspace()
        a, ref = self.fake.tab(ws, "🔴\u00a0🟡\u00a0Fix it", "ttys001")
        self.fake.tab(ws, "a page", kind="browser")
        self.assertEqual(reader.tabs(), {a: {"surface": a, "ref": ref, "title": "Fix it", "ws": ws, "tty": "ttys001"}})

    def test_message_box(self):
        box = lambda **info: (self.fake.says("surface.input_state", json.dumps(info)), reader.message_box("X"))[1]
        self.assertEqual(box(agent="claude", state="empty"), "empty")
        self.assertEqual(box(agent="claude", state="draft"), "draft")
        self.assertEqual(box(agent="claude", state="dialog"), "question")
        self.assertEqual(box(agent="claude", state="empty", waiting_on_human=True), "question")
        for info in ({}, {"state": "empty"}, {"agent": "claude"}, {"agent": "claude", "state": "busy"}):
            self.assertEqual(box(**info), "unknown", info)

    def test_tab_in_front(self):
        surface, ref = self.fake.tab(self.fake.workspace(), "a")
        self.front(ref)
        self.assertEqual(reader.tab_in_front(), surface)
        self.front("surface:9999")  # a browser tab
        self.assertEqual(reader.tab_in_front(), "")
        self.front("")
        with self.assertRaises(reader.CmuxError):
            reader.tab_in_front()

    def test_errors_of_cmux(self):
        for bad in ((1, "", "access denied"), (0, "no json", ""), ("hangs", "", "")):
            self.fake.says("identify", bad)
            with self.assertRaises(reader.CmuxError):
                reader.cmux_json("identify")
        with mock.patch.dict(os.environ, {"CMUX_BIN": "", "PATH": "/nowhere"}), self.assertRaises(reader.CmuxError):
            reader.cmux_path()

    def test_the_stand_in_is_what_runs_and_it_learns_nothing_of_the_callers_tab(self):
        self.assertEqual(reader.cmux_path(), self.fake.path)
        self.program("cmux", '#!/bin/sh\nprintf "%s" "{\\"v\\": \\"${CMUX_SURFACE_ID:-}|${CMUX_SOCKET_PATH:-}|${CMUX_QUIET:-}\\"}"\n')
        with mock.patch.object(subprocess, "run", sys.modules["fake_cmux"].real_run), mock.patch.dict(os.environ, {"CMUX_SURFACE_ID": "mine", "CMUX_SOCKET_PATH": "/s"}):
            self.assertEqual(reader.cmux_json("identify"), {"v": "|/s|1"})


class Chats(Base):
    def test_one_entry_for_each_tab_with_an_agent(self):
        a = self.chat("Alpha", [you("Go", T), says("Done.", T + 1)], login=".claude-work")
        b = self.chat("Beta", codex_turn("Go", "Done.", T), agent="codex")
        self.fake.tab(self.fake.workspace(), "a shell", "ttys077")
        rows = {r["name"] or r["title"]: r for r in reader.chats()}
        self.assertEqual(set(rows), {"Alpha", "Beta"})
        self.assertEqual({k: rows["Alpha"][k] for k in ("surface", "ref", "ws", "tty", "agent", "session", "pid", "home", "folder", "state", "path")},
                         {"surface": a.surface, "ref": a.ref, "ws": a.ws, "tty": a.tty, "agent": "claude", "session": a.session, "pid": a.pid, "home": os.path.join(self.home, ".claude-work"), "folder": a.folder,
                          "state": "idle", "path": a.path})
        self.assertEqual((rows["Beta"]["session"], rows["Beta"]["path"], rows["Beta"]["state"]), (b.session, b.path, "idle"))
        calls = len(self.fake.calls())
        self.assertEqual({r["surface"] for r in reader.chats(ask_cmux=False)}, {a.surface, b.surface})
        self.assertEqual(len(self.fake.calls()), calls, "ask_cmux=False asked cmux")

    def test_states(self):
        a = self.chat("Alpha")
        for status, want in {"idle": "idle", "shell": "background", "waiting": "question", "busy": "working", "": "unknown"}.items():
            self.status(a, status)
            self.assertEqual(reader.chats()[0]["state"], want, status)
        self.status(a, None)
        self.assertEqual(reader.chats()[0]["state"], "unknown")
        b = self.chat("Beta", agent="codex")
        for status, want in {"running": "working", "needsInput": "question", "idle": "idle", "": "unknown"}.items():
            self.hook(b, agentLifecycle=status)
            self.assertEqual(next(r for r in reader.chats() if r["agent"] == "codex")["state"], want, status)

    def test_what_is_not_a_chat(self):
        for change in ("headless", "sdk", "ended", "behind", "elsewhere", "no tab"):
            with self.subTest(change=change):
                a = self.chat("Alpha")
                if change == "headless":
                    self.hook(a, launchCommand={"arguments": ["claude", "-p", "x"]})
                elif change == "sdk":
                    self.status(a, "idle", entrypoint="sdk-py")
                elif change == "ended":
                    del self.processes[a.pid]
                elif change == "behind":
                    self.processes[a.pid]["stat"] = "S"
                elif change == "elsewhere":
                    self.processes[a.pid]["tty"] = "ttys500"
                else:
                    self.fake.set(windows=[{"workspaces": []}])
                self.assertNotIn(a.session, [r["session"] for r in reader.chats()])

    def test_a_run_that_claude_started_in_its_tab_does_not_hide_it(self):
        a = self.chat("Alpha")
        for updated in (self.now, self.now - 9000):
            b = self.chat("Run", agent="codex", ws=a.ws)
            self.processes[b.pid]["tty"] = a.tty
            self.hook(b, surfaceId=a.surface, updatedAt=updated)
        self.assertEqual([r["session"] for r in reader.chats()], [a.session])

    def test_codex_with_a_profile_is_a_chat(self):
        b = self.chat("Beta", agent="codex")
        self.hook(b, launchCommand={"arguments": ["codex", "-p", "fast"]})
        self.assertEqual([r["session"] for r in reader.chats()], [b.session])

    def test_broken_files_are_skipped(self):
        a = self.chat("Alpha")
        self.write(".cmuxterm/codex-hook-sessions.json", "{half")
        self.write(".cmuxterm/grok-hook-sessions.json", {"sessions": {"x": None, "y": {}}})
        self.write(".claude/sessions/1.json", "[1]")
        self.assertEqual([r["session"] for r in reader.chats()], [a.session])

    def test_transcript_takes_no_pattern_for_an_id(self):
        a = self.chat("Alpha")
        self.assertEqual(reader.transcript("claude", a.session), a.path)
        for bad in ("*", "", None, "../../etc", "????????", "a b c d e f"):
            self.assertEqual(reader.transcript("claude", bad), "")
        self.assertEqual(reader.transcript("other", a.session), "")

    def test_processes_of_a_tab(self):
        a = self.chat("Alpha", agent="codex", age=100)
        self.assertEqual(reader.agent_processes(a.tty, "codex"), {a.pid: 100})
        self.assertEqual(reader.agent_processes(a.tty, "claude"), {})
        self.assertEqual(reader.agent_processes("", "codex"), {})
        self.process(2001, "/bin/zsh", ppid=a.pid, args="/bin/zsh -lc run-mcp-server")
        self.assertFalse(reader.command_below([a.pid]))
        self.process(2002, "helper", ppid=a.pid)
        self.process(2003, "/bin/bash", ppid=2002, args="/bin/bash -lc sleep 9")
        self.assertTrue(reader.command_below([a.pid]))
        self.assertFalse(reader.command_below([a.pid + 5000]))


class RealProcesses(unittest.TestCase):
    def test_ps_and_alive(self):
        child = subprocess.Popen(["/bin/sleep", "30"])
        try:
            self.assertTrue(reader.alive(child.pid))
            self.assertIn(str(child.pid), [line.split()[0] for line in reader.ps("-axo", "pid=,comm=")])
        finally:
            child.terminate()
            child.wait()
        self.assertFalse(reader.alive(child.pid))
        self.assertFalse(reader.alive(None))
        with self.assertRaises(OSError):
            reader.ps("-p", str(child.pid), "-o", "pid=")


class Shared(Base):
    def test_closed_on_purpose_and_wanted_again(self):
        reader.note_closed("one")
        reader.note_closed("two")
        reader.note_closed("one", closed=False)
        self.assertEqual(reader.closed_on_purpose(), {"two"})
        path = os.path.join(self.home, reader.SHARED, "closed.json")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.write(path, {"old": int(time.time()) - 31 * 86400})
        reader.note_closed("new")
        self.assertEqual(reader.closed_on_purpose(), {"new"})

    def test_only_one_may_open_a_chat(self):
        got = []
        threads = [threading.Thread(target=lambda: got.append(reader.claim("one"))) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(got), [False] * 7 + [True])
        self.assertTrue(reader.claim("two"))
        self.assertTrue(reader.claim("one", seconds=-1), "an old claim has run out")

    def test_a_lock_is_held_until_closed(self):
        with reader.locked("x"):
            with self.assertRaises(BlockingIOError):
                reader.locked("x", wait=False)
        reader.locked("x", wait=False).close()


if __name__ == "__main__":
    unittest.main()
