"""Which chats close, which never do, and that a closed one opens again once. Every rule is tested alone, on a chat that would close without it."""
import contextlib
import glob
import importlib.util
import io
import json
import os
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../../shared/tests"), os.path.join(HERE, ".."), os.path.join(HERE, "../../shared")]
import child_chats as cc  # noqa: E402
import reader  # noqa: E402
from fake_cmux import CLOSERS, OPENERS, Sandbox, codex_event, codex_turn, gets, iso, says, uses, you  # noqa: E402

TASK = "Look into the blue button"
DONE = "I looked at the blue button: it is fine, and nothing in the code has to change for it.\n\nSafe to close: nothing is left to do"


def find_agent_chats():
    """chats.py of the agent-chats skill, where it is installed. AGENT_CHATS_SCRIPT names another one."""
    home = os.path.expanduser("~")
    places = [os.environ.get("AGENT_CHATS_SCRIPT") or "", f"{home}/.claude*/skills/agent-chats/scripts/chats.py", f"{home}/.claude*/plugins/cache/*/*/*/skills/agent-chats/scripts/chats.py",
              f"{home}/repos/*/*/skills/agent-chats/scripts/chats.py"]
    return next((p for place in places if place for p in sorted(glob.glob(place))), "")


AGENT_CHATS = find_agent_chats()  # looked up before the tests move HOME


class Base(Sandbox):
    def setUp(self):
        super().setUp()
        self.use(reader)
        self.patch(mock.patch.object(time, "sleep", lambda s: None))
        _, front = self.fake.tab(self.fake.workspace("front"), "a shell", "ttys500")
        self.front(front)
        self.command("on")

    def command(self, *words):
        """(what it printed, why it refused)"""
        out, why = io.StringIO(), ""
        with contextlib.redirect_stdout(out):
            try:
                cc.main(list(words))
            except SystemExit as e:
                why = str(e.code or "")
        return out.getvalue(), why

    def as_agent(self, chat, *words):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": chat.session}):
            return self.command(*words)

    def as_person(self, *words):
        """From a shell of its own: the process tree above the test may hold a real agent, but `ps` shows only ours."""
        return self.command(*words)

    def record(self, child, opener, signature=None, **more):
        r = {"id": child.session[:8], "state": "open", "opened": self.now - 900, "name": child.name, "agent": child.agent, "home": "", "session": child.session, "surface": child.surface, "folder": child.folder,
             "opener": {"session": opener.session, "surface": opener.surface}, "signature": signature or cc.signature(TASK), **more}
        self.write(f"{cc.OPENED}/chats/{r['id']}.json", r)
        return r

    def read_record(self, child):
        return reader.load(os.path.join(self.home, cc.OPENED, "chats", f"{child.session[:8]}.json"))

    def row(self, chat):
        return next(r for r in reader.chats() if r["session"] == chat.session)

    def look(self, chat):
        """(what it waits for, why it may close)"""
        return next((wait, why) for row, wait, why, _ in cc.survey() if row["session"] == chat.session)

    def closed(self, chat):
        """Did a pass close it? Everything that says so must agree."""
        gone = chat.surface not in self.fake.open_tabs()
        self.assertEqual(gone, chat.session in reader.closed_on_purpose(), "crash recovery and the tabs disagree")
        self.assertEqual(gone, chat.session in [e["session"] for e in cc.entries("closed.jsonl")], "the list of closed chats and the tabs disagree")
        return gone

    def passes(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cc.main(["run"])
        return out.getvalue()

    def stays(self, chat, reason=None):
        """Open after a pass, for this reason, and cmux was never told to close anything."""
        if reason:
            wait, why = self.look(chat)
            self.assertIn(reason, wait)
            self.assertEqual(why, "")
        self.passes()
        self.assertEqual(self.fake.calls(*CLOSERS), [])
        self.assertFalse(self.closed(chat))


class Child(Base):
    """A chat that another one opened, and that has read its result."""

    def setUp(self):
        super().setUp()
        t = self.t = self.now - 600
        self.child = self.chat("Blue button", [you(TASK, t), says(DONE, t + 60)])
        self.parent = self.chat("Main job", [you("Do it all", t - 60), uses("Bash", t - 30), gets(f'"Blue button" has finished its turn.\n\n{DONE}\n\nClosing line: x', t + 70), says("Good, it is fine.", t + 80)], status="busy")
        self.record(self.child, self.parent)

    def test_it_closes(self):
        wait, why = self.look(self.child)
        self.assertEqual((wait, why), ("", '"Main job" has its result'))
        out = self.passes()
        self.assertTrue(self.closed(self.child))
        self.assertFalse(self.closed(self.parent))
        self.assertIn(self.child.session[:8], out)
        self.assertEqual([c[0] for c in self.fake.calls(*CLOSERS)], ["workspace.close"])
        record = self.read_record(self.child)
        self.assertEqual((record["state"], record["session"]), ("closed", self.child.session))
        [entry] = cc.entries("closed.jsonl")
        self.assertEqual((entry["name"], entry["folder"], entry["line"]), ("Blue button", self.child.folder, "Safe to close: nothing is left to do"))

    def test_only_its_own_tab_goes_when_the_workspace_has_more(self):
        other, _ = self.fake.tab(self.child.ws, "a shell")
        self.passes()
        self.assertTrue(self.closed(self.child))
        self.assertIn(other, self.fake.open_tabs())
        [(name, words)] = self.fake.calls(*CLOSERS)
        self.assertEqual((name, json.loads(words[0])["surface_id"]), ("surface.close", self.child.surface))

    def test_a_codex_child(self):
        t = self.t
        child = self.chat("Green button", codex_turn(TASK, DONE, t), agent="codex")
        self.record(child, self.parent, session="")
        self.passes()
        self.assertTrue(self.closed(child))

    # -- off

    def test_it_is_off_until_switched_on(self):
        os.remove(cc.state("settings.json"))
        self.stays(self.child)
        self.assertIn("off", self.command("list")[0])
        for broken in ("{half", "[]", '{"on": false}'):
            self.write(cc.state("settings.json"), broken)
            self.stays(self.child)

    def test_off(self):
        self.command("off")
        self.stays(self.child)

    def test_not_right_after_cmux_has_started(self):
        self.processes[900]["age"] = 300
        self.stays(self.child)
        del self.processes[900]
        self.stays(self.child)

    # -- the opener

    def test_the_opener_has_not_read_the_result(self):
        t = self.t
        for lines in ([you("Do it all", t - 60), uses("Bash", t - 30)],
                      [you("Do it all", t - 60), gets(DONE, t + 70)],                                         # it has it, and has not gone on
                      [you("Do it all", t - 60), gets(DONE[:60], t + 70), says("Good.", t + 80)],            # only its beginning
                      [you("Do it all", t - 60), says("I expect: " + DONE, t + 70), says("Good.", t + 80)],  # its own words
                      [you("Do it all", t - 60), gets(DONE, t - 600), says("Good.", t - 500)]):              # the same words, before the reply was there
            self.transcript(self.parent, lines)
            self.stays(self.child, '"Main job" has not read its result yet')

    def test_half_a_minute_after_the_result_was_read(self):
        self.append(self.child, you("<task-notification>x</task-notification>", self.now - 30, origin={"kind": "task-notification"}), says(DONE.replace("fine", "fine now"), self.now - 25))
        self.append(self.parent, gets(DONE.replace("fine", "fine now"), self.now - 20), says("Good.", self.now - 10))
        self.stays(self.child, "half a minute after")

    def test_another_childs_equal_result_is_not_its_result(self):
        short = "Checked.\n\nSafe to close: nothing is left"
        self.transcript(self.child, [you(TASK, self.t), says(short, self.t + 60)])
        self.transcript(self.parent, [you("Do it all", self.t - 60), gets(f'"Red button" has finished its turn. Its final reply:\n\n{short}', self.t + 70), says("Red is fine, blue still runs.", self.t + 80)])
        self.record(SimpleNamespace(session="red", name="Red button", agent="claude", surface="RED", folder=self.home), self.parent, state="closed")
        self.stays(self.child, "has not read its result yet")
        self.append(self.parent, gets(f'"Blue button" has finished its turn. Its final reply:\n\n{short}', self.t + 90), says("Both are fine.", self.t + 95))
        self.passes()
        self.assertTrue(self.closed(self.child))

    def test_the_opener_is_gone_so_only_its_age_counts(self):
        del self.processes[self.parent.pid]
        self.stays(self.child, "more hours without use")

    def test_an_opener_known_by_its_tab(self):
        self.record(self.child, SimpleNamespace(session="", surface=self.parent.surface.lower()))
        self.passes()
        self.assertTrue(self.closed(self.child))

    # -- a person took part, so that only its age counts

    def test_a_person_typed_in_it(self):
        for line in (you("And the red one?", self.t + 30), {"type": "attachment", "timestamp": iso(self.t + 30), "attachment": {"type": "queued_command", "prompt": "And the red one?", "origin": {"kind": "human"}}}):
            self.transcript(self.child, [you(TASK, self.t), line, says(DONE, self.t + 60)])
            self.assertEqual(cc.only_agents(self.row(self.child), self.read_record(self.child)), "you typed in it")
            self.stays(self.child, "more hours without use")

    def test_a_person_ran_a_slash_command_in_it(self):
        self.transcript(self.child, [you(TASK, self.t), you("<command-name>/deploy</command-name>", self.t + 30), says(DONE, self.t + 60)])
        self.stays(self.child, "more hours without use")

    def test_a_person_answered_a_question_in_it(self):
        for tool in ("AskUserQuestion", "ExitPlanMode"):
            self.transcript(self.child, [you(TASK, self.t), uses(tool, self.t + 10, "q"), gets("yes", self.t + 30, "q"), says(DONE, self.t + 60)])
            self.assertEqual(cc.only_agents(self.row(self.child), self.read_record(self.child)), "you answered a question in it")
            self.stays(self.child, "more hours without use")

    def test_its_first_message_is_another_one(self):
        self.record(self.child, self.parent, signature=cc.signature("Something else"))
        self.stays(self.child, "more hours without use")
        self.record(self.child, self.parent)
        self.transcript(self.child, [says(DONE, self.t + 60)])
        self.stays(self.child, "more hours without use")

    def test_messages_of_other_agents_are_no_person(self):
        self.transcript(self.child, [you(TASK, self.t), you("From Main job: hurry", self.t + 30, origin={"kind": "peer"}, isMeta=True, promptSource="system"), says(DONE, self.t + 60)])
        self.passes()
        self.assertTrue(self.closed(self.child))

    # -- its own children

    def test_a_chat_that_it_opened_is_still_open(self):
        below = self.chat("Below", [you("Small task", self.t)], status="busy")
        self.record(below, self.child)
        self.stays(self.child, "a chat that it opened is still open")
        self.record(below, self.child, session="")
        self.stays(self.child, "a chat that it opened is still open")
        self.record(below, self.child, state="closed")
        self.passes()
        self.assertTrue(self.closed(self.child))

    def test_a_chat_that_it_opened_has_a_tab_and_no_agent_yet(self):
        surface, _ = self.fake.tab(self.fake.workspace(), "Below", "ttys600")
        self.record(SimpleNamespace(session="0" * 8 + "-below", name="Below", agent="claude", surface=surface, folder=self.home), self.child)
        self.stays(self.child, "a chat that it opened is still open")

    def test_a_chat_that_it_opened_has_moved_to_another_tab(self):
        below = self.chat("Below", [you("Small task", self.t)], status="busy")
        self.record(below, self.child, surface="AAAAAAAA-0000-4000-8000-000000000000")
        self.stays(self.child, "a chat that it opened is still open")


class Old(Base):
    """A chat of the user's own, finished and unused for more than a day: the other kind that closes."""

    def setUp(self):
        super().setUp()
        self.t = self.now - 30 * 3600
        self.old = self.chat("Old one", [you("Fix it", self.t), says(DONE, self.t + 60)])

    def test_it_closes(self):
        self.assertEqual(self.look(self.old), ("", "it was finished and unused for 24 hours"))
        self.passes()
        self.assertTrue(self.closed(self.old))

    def test_codex_too(self):
        codex = self.chat("Old codex", codex_turn("Fix it", DONE, self.t), agent="codex")
        self.passes()
        self.assertTrue(self.closed(codex))

    # -- waits()

    def test_kept(self):
        self.assertIn("Stays open: Old one", self.command("keep", "old one")[0])
        self.stays(self.old, "you keep it open")
        self.assertIn("May close again", self.command("unkeep", "old one")[0])
        self.passes()
        self.assertTrue(self.closed(self.old))

    def test_the_orchestrator(self):
        self.command("keep", self.old.session)
        for name, folder in (("Orchestrator", "x"), ("🟢 orchestrator for work", "x"), ("Other", "Orchestrator")):
            self.stays(self.chat(name, self.old.lines, folder=folder), "it is the Orchestrator")

    def test_other_agents(self):
        grok = self.chat("Grok chat", [{"role": "assistant", "message": {"content": DONE}}], agent="grok")
        self.command("keep", self.old.session)
        self.stays(grok, "not a Claude Code or Codex chat")
        self.assertIn("not a Claude Code or Codex chat", self.as_person("close", "Grok chat")[1])

    def test_no_transcript(self):
        os.remove(self.old.path)
        self.stays(self.old, "its transcript was not found")
        self.assertIn("its transcript was not found", self.as_person("close", "old one")[1])

    def test_an_unreadable_transcript(self):
        os.chmod(self.old.path, 0)
        self.stays(self.old, "can't be read")

    def test_an_unfinished_turn(self):
        end = self.t + 60
        for lines in ([uses("Bash", end + 1)], [uses("Bash", end + 1), gets("ok", end + 2)], [you("More", end + 1)], [you("More", end + 1), you("[Request interrupted by user]", end + 2)],
                      [you("More", end + 1), says("API Error: 529", end + 2, isApiErrorMessage=True)]):
            self.transcript(self.old, [you("Fix it", self.t), says(DONE, end), *lines])
            self.stays(self.old, "it is working, or its last turn was interrupted")
        codex = self.chat("Old codex", [*codex_turn("Fix it", DONE, self.t), codex_event("turn_aborted", self.t + 99)], agent="codex")
        self.stays(codex, "it is working, or its last turn was interrupted")

    def test_every_other_last_line(self):
        for line in ("Safe to close after CI passes", "Safe to close once you have merged it", "Safe to close: once you have merged it", "Is it safe to close?", "Safe to close?", "Not safe to close: CI runs", "Needs you: pick one",
                     "🟡 You: pick one", "Running: CI", "⏳ Waiting: on CI", "All done.", "Safe to close: yes\n\nBy the way, look at the log."):
            with self.subTest(line=line):
                self.transcript(self.old, [you("Fix it", self.t), says("Fixed.\n\n" + line, self.t + 60)])
                self.stays(self.old, "its last line doesn't say")

    def test_a_condition_after_the_colon(self):
        self.transcript(self.old, [you("Fix it", self.t), says("Fixed.\n\nSafe to close: once CI passes", self.t + 60)])
        self.stays(self.old, "its last line doesn't say")

    def test_used_within_a_day(self):
        self.transcript(self.old, self.old.lines, at=self.now - 3600)  # written to an hour ago, by whatever
        self.stays(self.old, "finished; 23 more hours without use")
        self.transcript(self.old, self.old.lines)
        self.processes[self.old.pid]["age"] = 23.5 * 3600  # opened again half a day ago, and not used
        self.stays(self.old, "finished; 30 more minutes without use")

    def test_after(self):
        self.assertIn("48 hours", self.command("after", "48")[0])
        self.stays(self.old, "more hours without use")
        self.assertIn("stay open", self.command("after", "never")[0])
        self.stays(self.old, "no other chat opened it, and closing by age is off")
        self.assertIn("child-chats after", self.command("after", "-1")[1])
        self.command("after", "1.5")
        self.passes()
        self.assertTrue(self.closed(self.old))

    def test_a_broken_setting(self):
        self.write(cc.state("settings.json"), {"on": True, "after": "soon"})
        self.stays(self.old, "can't be read")

    # -- resting()

    def test_another_program_has_the_tab(self):
        for change in ({"stat": "S"}, {"comm": "/usr/bin/vim"}, {"tty": "ttys700"}):
            before = dict(self.processes[self.old.pid])
            row = self.row(self.old)
            self.processes[self.old.pid].update(change)
            self.assertIn("its agent is not what runs in that tab now", cc.resting(row))
            self.assertIn("its agent is not what runs in that tab now", cc.shut(row, "test"))
            self.processes[self.old.pid] = before
        self.assertEqual(self.fake.calls(*CLOSERS), [])

    def test_claude_is_not_idle(self):
        for status, reason in {"busy": "it is working", "shell": "a command still runs in it", "waiting": "a question is open in it", None: "it is working", "new word": "it is working"}.items():
            self.status(self.old, status)
            self.stays(self.old, reason)
            self.status(self.old, "idle")

    def test_something_is_scheduled(self):
        end = self.t + 60
        plan = lambda *tools: self.transcript(self.old, [you("Fix it", self.t), *tools, says(DONE, end)])
        plan(uses("CronCreate", self.t + 1))
        self.stays(self.old, "something is scheduled in it")
        plan(uses("CronCreate", self.t + 1), uses("CronCreate", self.t + 2), uses("CronDelete", self.t + 3))
        self.stays(self.old, "something is scheduled in it")
        plan(uses("ScheduleWakeup", self.t + 1, delaySeconds=40 * 3600))
        self.stays(self.old, "something is scheduled in it")
        plan(uses("ScheduleWakeup", self.t + 1, delaySeconds="a while"))
        self.stays(self.old, "can't be read")
        plan(uses("CronCreate", self.t + 1), uses("CronDelete", self.t + 2), uses("ScheduleWakeup", self.t + 3, delaySeconds=40 * 3600), uses("ScheduleWakeup", self.t + 4, stop=True))
        self.passes()
        self.assertTrue(self.closed(self.old))

    def test_a_cron_job_that_has_run(self):
        self.transcript(self.old, [you("Fix it", self.t), uses("CronCreate", self.t + 1), says(DONE, self.t + 60)])
        self.status(self.old, "idle", cronRuns=[{"id": "a"}])
        self.passes()
        self.assertTrue(self.closed(self.old))

    def test_codex_still_runs_a_command(self):
        codex = self.chat("Old codex", codex_turn("Fix it", DONE, self.t), agent="codex")
        self.command("keep", self.old.session)
        self.process(3000, "/bin/zsh", ppid=codex.pid, args="/bin/zsh -lc ./serve")
        self.stays(codex, "a command still runs in it")

    # -- free()

    def test_its_message_box(self):
        for box, reason in (({"agent": "claude", "state": "draft"}, "there is unsent text in its message box"), ({"agent": "claude", "state": "dialog"}, "a question is open in it"),
                            ({"agent": "claude", "state": "empty", "waiting_on_human": True}, "a question is open in it"), ({"agent": None, "state": "empty"}, "its message box can't be read"),
                            ({"agent": "claude"}, "its message box can't be read"), ({}, "its message box can't be read")):
            self.fake.put("boxes", self.old.surface, box)
            self.stays(self.old, reason)

    def test_the_tab_in_front(self):
        self.front(self.old.ref)
        self.stays(self.old, "it is the tab in front")
        self.front("")  # cmux doesn't say
        self.stays(self.old, "can't be read")

    def test_a_queued_message(self):
        for state in ("queued", "delivered"):
            self.fake.put("inbox", self.old.surface, [{"id": "m", "state": "read", "recipient_surface_id": self.old.surface}, {"id": "n", "state": state, "recipient_surface_id": self.old.surface.lower()}])
            self.stays(self.old, "a message is waiting for it")
        self.fake.put("inbox", self.old.surface, [{"id": "m", "state": "read", "recipient_surface_id": self.old.surface}, {"id": "n", "state": "queued", "recipient_surface_id": "another tab"}])
        self.passes()
        self.assertTrue(self.closed(self.old))

    def test_an_inbox_answer_that_says_nothing(self):
        self.fake.says("inbox", '{"error": "busy"}', always=True)
        self.stays(self.old)

    def test_each_question_to_cmux_that_fails(self):
        for name in ("surface.input_state", "identify", "inbox"):
            for bad in ((1, "", "access denied"), (0, "", ""), (0, "no json", ""), (0, "[]", ""), ("hangs", "", "")):
                with self.subTest(name=name, bad=bad):
                    self.fake.says(name, bad, always=True)
                    self.stays(self.old, "can't be read")
            self.fake.says(name)
        self.passes()
        self.assertTrue(self.closed(self.old))

    def test_cmux_or_ps_gives_no_list(self):
        self.fake.refuses("tree")
        with self.assertRaises(OSError):
            self.passes()
        self.fake.says("tree")
        with mock.patch.object(reader, "ps", side_effect=OSError("ps gave no list")), self.assertRaises(OSError):
            self.passes()
        self.assertEqual(self.fake.calls(*CLOSERS), [])

    # -- shut(), between the first look and the close

    def between(self, change, chat=None):
        """Something happens after the pass has judged every chat, and before it closes this one."""
        real = cc.survey

        def survey():
            found = real()
            self.assertEqual([(w, r["session"]) for r, w, _, _ in found if not w], [("", self.old.session)])
            change()
            return found
        with mock.patch.object(cc, "survey", survey):
            self.stays(self.old)

    def test_it_went_on_in_between(self):
        self.between(lambda: self.status(self.old, "busy"))
        self.status(self.old, "idle")
        self.between(lambda: self.append(self.old, you("One more", self.now)))

    def test_it_went_on_in_between_and_now_asks_something(self):
        self.between(lambda: self.append(self.old, you("One more", self.now - 2), says("Which one?\n\nNeeds you: red or blue?", self.now - 1)))

    def test_it_went_on_during_the_last_looks(self):
        self.fake.before["inbox"] = lambda: self.fake.before.update(inbox=lambda: self.append(self.old, {"type": "user", "message": {"content": ""}}))
        self.stays(self.old)
        self.assertEqual(self.fake.before, {})

    def test_a_draft_a_message_or_the_front_in_between(self):
        self.between(lambda: self.fake.put("boxes", self.old.surface, {"agent": "claude", "state": "draft"}))
        self.fake.put("boxes", self.old.surface, {"agent": "claude", "state": "empty"})
        self.between(lambda: self.front(self.old.ref))
        self.front("surface:9999")
        self.between(lambda: self.fake.put("inbox", self.old.surface, [{"state": "queued", "recipient_surface_id": self.old.surface}]))

    def test_kept_in_between(self):
        self.between(lambda: self.command("keep", "old one"))

    def test_its_tab_moved_to_another_workspace(self):
        ws = self.old.ws
        self.fake.says("surface.list", json.dumps({"surfaces": [{"id": "ANOTHER"}]}))
        self.assertIn("the tab moved", self.passes())
        self.assertEqual(self.fake.calls(*CLOSERS), [])
        self.assertFalse(self.closed(self.old))
        self.assertIn(ws, [w["id"] for w in self.fake.load()["windows"][0]["workspaces"]])

    def test_cmux_refuses_to_close_it(self):
        self.fake.refuses("workspace.close")
        self.assertIn("not closed", self.passes())
        self.assertFalse(self.closed(self.old))

    def test_cmux_says_yes_and_does_nothing(self):
        self.fake.set(stuck=True)
        self.assertIn("cmux did not close it", self.passes())
        self.assertFalse(self.closed(self.old))

    def test_cmux_hangs(self):
        for name in ("surface.list", "workspace.close"):
            self.fake.says(name, ("hangs", "", ""), always=True)
            self.passes()
            self.assertFalse(self.closed(self.old))
            self.fake.says(name)

    def test_an_answer_of_another_form_undoes_the_note(self):
        self.fake.says("surface.list", '{"surfaces": null}', always=True)
        with contextlib.suppress(TypeError):
            self.passes()
        self.assertFalse(self.closed(self.old))

    def test_a_failure_does_not_stop_the_others(self):
        second = self.chat("Second", [you("Fix it", self.t), says(DONE, self.t + 60)])
        self.fake.says("workspace.close", (1, "", "busy"), None)
        self.passes()
        self.assertEqual(sorted([self.closed(self.old), self.closed(second)]), [False, True])

    def test_no_more_than_five_in_one_pass(self):
        chats = [self.old] + [self.chat(f"Chat {i}", self.old.lines) for i in range(6)]
        self.passes()
        self.assertEqual(sum(self.closed(c) for c in chats), cc.MOST)
        self.passes()
        self.assertEqual(sum(self.closed(c) for c in chats), 7)

    def test_it_closes_under_the_lock_of_agent_chats(self):
        held = []

        def look():
            import fcntl
            with open(os.path.join(self.home, cc.OPENED, "lock"), "a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    held.append(True)
        self.fake.before["workspace.close"] = look
        self.passes()
        self.assertEqual(held, [True])


class Commands(Base):
    def setUp(self):
        super().setUp()
        t = self.t = self.now - 600
        self.parent = self.chat("Main job", [you("Do it all", t - 60), uses("Bash", t)], status="busy")
        self.child = self.chat("Blue button", [you(TASK, t), says(DONE, t + 60)])
        self.mine = self.chat("My own", [you("Fix it", t), says(DONE, t + 60)])
        self.record(self.child, self.parent)

    def test_list_and_usage(self):
        out, _ = self.command()
        self.assertIn('stays: "Main job" has not read its result yet', out)
        self.assertIn("3 open. Closing by itself is on, after 24 hours", out)
        for words in (["what"], ["close"], ["reopen"], ["on", "now"], ["closed", "x"]):
            self.assertIn("child-chats [list]", self.command(*words)[1], words)
        self.assertEqual(self.fake.calls(*CLOSERS), [])

    def test_a_person_may_close_any_chat_that_is_at_rest(self):
        self.assertIn("Closed: My own", self.as_person("close", "my own")[0])
        self.assertTrue(self.closed(self.mine))
        self.assertIn("Not closed: it is working", self.as_person("close", "Main job")[1])
        self.assertFalse(self.closed(self.parent))

    def test_an_agent_closes_only_what_it_opened(self):
        for who, what in ((self.parent, "My own"), (self.parent, "Main job"), (self.mine, "Blue button"), (self.child, "Blue button")):
            self.assertIn("only a chat that it opened itself", self.as_agent(who, "close", what)[1])
        self.assertEqual(self.fake.calls(*CLOSERS), [])
        self.assertIn("Closed: Blue button", self.as_agent(self.parent, "close", "Blue button")[0])
        self.assertTrue(self.closed(self.child))
        self.assertEqual(self.read_record(self.child)["state"], "closed")

    def test_an_agent_does_not_close_what_a_person_typed_in(self):
        self.transcript(self.child, [you(TASK, self.t), you("And red?", self.t + 1), says(DONE, self.t + 60)])
        self.assertIn("you typed in it", self.as_agent(self.parent, "close", "Blue button")[1])
        self.assertFalse(self.closed(self.child))

    def test_an_agent_without_a_session_in_its_environment(self):
        codex = self.chat("Codex job", codex_turn("Do it", "Yes.", self.t), agent="codex")
        self.process(os.getpid(), "python3", ppid=codex.pid)
        self.assertEqual(cc.caller(), codex.session)
        self.assertIn("only a chat that it opened itself", self.command("close", "My own")[1])
        self.process(4000, "codex")  # a run without a screen: no chat of a tab
        self.processes[os.getpid()]["ppid"] = 4000
        self.assertIn("An agent runs this command", self.command("close", "My own")[1])
        self.assertEqual(self.fake.calls(*CLOSERS), [])

    def test_close_looks_again_too(self):
        self.fake.put("boxes", self.mine.surface, {"agent": "claude", "state": "draft"})
        self.assertIn("unsent text", self.as_person("close", "my own")[1])
        self.assertFalse(self.closed(self.mine))

    def test_a_name_that_fits_two_or_none(self):
        other = self.chat("My own too", self.mine.lines)
        out = self.as_person("close", "my own")[1]
        self.assertIn('2 chats match "my own"', out)
        self.assertIn(other.session[:8], out)
        self.assertIn("No chat matches", self.as_person("close", "nothing")[1])
        self.assertIn("Closed: My own too", self.as_person("close", other.session[:12])[0])
        self.assertFalse(self.closed(self.mine))

    # -- reopen

    def close_mine(self):
        self.as_person("close", "my own")
        self.assertTrue(self.closed(self.mine))
        self.processes.pop(self.mine.pid)

    def test_reopen(self):
        self.close_mine()
        self.assertIn("My own", self.command("closed")[0])
        self.assertIn("Opened again: My own", self.as_person("reopen", "1")[0])
        [(name, words)] = self.fake.calls(*OPENERS)
        self.assertEqual((name, words[words.index("--workspace") + 1]), ("new-surface", self.parent.ws))
        self.assertEqual(words[words.index("--command") + 1], f"env -u CLAUDE_CONFIG_DIR claude --resume {self.mine.session}")
        self.assertEqual(words[words.index("--working-directory") + 1], self.mine.folder)
        self.assertNotIn(self.mine.session, reader.closed_on_purpose(), "crash recovery would leave it closed")

    def test_an_agent_that_reopens_one_does_not_take_the_keyboard(self):
        self.close_mine()
        self.as_agent(self.parent, "reopen", "My own")
        words = self.fake.calls(*OPENERS)[0][1]
        self.assertEqual(words[words.index("--focus") + 1], "false")

    def test_reopen_on_another_login_and_codex(self):
        work = self.chat("At work", self.mine.lines, login=".claude-work")
        codex = self.chat("Codex job", codex_turn("Do it", DONE, self.t), agent="codex", folder="alone")
        for c in (work, codex):
            self.as_person("close", c.name)
            self.processes.pop(c.pid)
        self.as_person("reopen", "At work")
        self.as_person("reopen", "Codex job")
        a, b = self.fake.calls(*OPENERS)
        self.assertIn(f"env CLAUDE_CONFIG_DIR={self.home}/.claude-work claude --resume {work.session}", a[1])
        self.assertEqual((b[0], "codex resume " + codex.session in b[1]), ("new-workspace", True))

    def test_reopen_when_it_is_open_already(self):
        self.as_person("close", "my own")
        pid = self.mine.pid
        again = self.chat("My own", self.mine.lines)
        self.hook(again, sessionId=self.mine.session)
        self.processes.pop(pid)
        self.write(f".claude/sessions/{again.pid}.json", {"pid": again.pid, "sessionId": self.mine.session, "status": "idle", "name": "My own"})
        self.assertIn("It is open already", self.as_person("reopen", "1")[1])
        self.assertEqual(self.fake.calls(*OPENERS), [])

    def test_reopen_when_its_folder_is_gone(self):
        self.mine = self.chat("My own two", self.mine.lines, folder="gone")
        self.as_person("close", "my own two")
        self.processes.pop(self.mine.pid)
        os.rmdir(self.mine.folder)
        self.assertIn("Its folder is gone", self.as_person("reopen", "1")[1])
        self.assertEqual(self.fake.calls(*OPENERS), [])
        os.mkdir(self.mine.folder)
        self.assertIn("Opened again", self.as_person("reopen", "1")[0], "a refusal must not count as an opening")

    def test_reopen_something_unknown(self):
        self.assertIn("No chat matches", self.as_person("reopen", "1")[1])
        self.close_mine()
        self.assertIn("No chat matches", self.as_person("reopen", "2")[1])
        self.assertEqual(self.fake.calls(*OPENERS), [])

    def test_reopen_twice_at_once(self):
        self.write(cc.state("closed.jsonl"), json.dumps({"at": "2026-01-02T03:04:05", "name": "My own", "agent": "claude", "session": self.mine.session, "home": "", "folder": self.home, "why": "", "line": ""}) + "\n")
        os.remove(os.path.join(self.home, ".cmuxterm/claude-hook-sessions.json"))  # these two see the real process table, in which our chats don't run
        env = {**os.environ, "CLAUDE_CODE_SESSION_ID": "the-caller"}
        two = [subprocess.Popen(["/usr/bin/python3", os.path.join(HERE, "../child_chats.py"), "reopen", "1"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        said = sorted((p.communicate(timeout=30), p.returncode) for p in two)
        self.assertEqual(sorted(code for _, code in said), [0, 1], said)
        self.assertEqual(len(self.fake.calls(*OPENERS)), 1)
        self.assertIn("It is being opened already", str(said))

    def test_two_passes_at_once(self):
        with reader.locked("child-chats"), self.assertRaises(BlockingIOError):
            cc.main(["run"])
        self.assertEqual(self.fake.calls(), [])

    def test_a_broken_line_in_a_list(self):
        self.close_mine()
        with open(cc.state("closed.jsonl"), "a") as f:
            f.write('{"half\n[1]\n')
        self.assertIn("My own", self.command("closed", "5")[0])
        self.assertIn("Opened again", self.as_person("reopen", "1")[0])


@unittest.skipUnless(AGENT_CHATS, "the agent-chats skill is not installed: set AGENT_CHATS_SCRIPT to its chats.py")
class AgentChatsRecords(Base):
    """The records come from another tool, so here that tool writes one itself."""

    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location("agent_chats_script", AGENT_CHATS)
        self.chats = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.chats)
        self.patch(mock.patch.object(self.chats, "CMUX_APP", "/nowhere"))

    def test_a_chat_that_it_opened(self):
        t = self.now - 600
        parent = self.chat("Main job", [you("Do it all", t)], status="busy")
        folder = os.path.join(self.home, "code/demo")
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": parent.session, "CMUX_SURFACE_ID": parent.surface}), mock.patch.object(sys, "stdin", io.StringIO(TASK)):
            self.chats.open_chat(SimpleNamespace(dir=folder, name="Blue button", agent="claude", login=None, model=None, effort=None, focus=False))
        [made] = self.chats.records()
        [known] = cc.records()
        self.assertEqual({k: known[k] for k in made}, made)
        self.assertEqual((known["opener"]["session"], known["state"]), (parent.session, "open"))
        with open(os.path.join(self.home, cc.OPENED, "prompts", f"{made['id']}.md")) as f:
            first = f.read().rstrip("\n")

        # The chat starts in the tab that cmux made for it.
        child = self.chat("Blue button", [you(first, t + 5), says(DONE, t + 60)])
        self.hook(child, sessionId=made["session"], surfaceId=made["surface"])
        self.write(f".claude/sessions/{child.pid}.json", {"pid": child.pid, "sessionId": made["session"], "status": "idle", "name": "Blue button"})
        self.write(f".claude/projects/demo/{made['session']}.jsonl", "".join(json.dumps(j) + "\n" for j in child.lines), t + 60)
        state = self.fake.load()
        tab = next(s for ws in state["windows"][0]["workspaces"] for p in ws["panes"] for s in p["surfaces"] if s["id"] == made["surface"])
        tab["tty"] = child.tty
        state["boxes"][made["surface"]] = {"agent": "claude", "state": "empty"}
        self.fake.save(state)

        row = next(r for r in reader.chats() if r["session"] == made["session"])
        self.assertEqual(cc.only_agents(row, known), "", "its first message does not fit the record")
        self.passes()
        self.assertEqual(self.fake.calls(*CLOSERS), [], "closed before its result was read")
        self.append(parent, gets(DONE, t + 70), says("Good.", t + 80))
        self.passes()
        self.assertNotIn(made["surface"], self.fake.open_tabs())
        self.assertIsNone(self.chats.record_for(made["id"]), "agent-chats still takes it for open")
        self.assertEqual(self.chats.records()[0]["state"], "closed")


if __name__ == "__main__":
    unittest.main()
