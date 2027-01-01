"""What is written into the sidebars, into which files, and that the sidebars understand it."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../../shared/tests"), os.path.join(HERE, ".."), os.path.join(HERE, "../../shared")]
import closing_lines as cl  # noqa: E402
import reader  # noqa: E402
from fake_cmux import REPO, Sandbox, codex_event, codex_turn, real_run, says, uses, you  # noqa: E402

NODE = shutil.which("node")
# lib.js with a stand-in for cmux's runtime, as in sidebars/tests/states.test.js. Prints {tab: [list, the line beside it]}.
LISTS = """
const fs = require("node:fs");
const { file, workspaces, now } = JSON.parse(process.argv[1]);
const source = fs.readFileSync(file, "utf8").split("\\n// ---- test: end of lib.js")[0];
const signal = (value) => [() => value, (next) => { value = next; }];
const data = { workspaces: () => workspaces, clock: () => ({ epoch: now }) };
const lib = new Function("data", "computed", "signal", "cmux", source + "\\nreturn { allChats, buckets };")(data, (fn) => fn, signal, () => {});
const out = {};
for (const [name, chats] of Object.entries(lib.buckets(lib.allChats()))) for (const c of chats) out[c.surfaceId] = [name, c.why, c.project];
console.log(JSON.stringify(out));
"""


class Base(Sandbox):
    harmless = (*Sandbox.harmless, os.path.join(REPO, "sidebars/build.sh"))

    def setUp(self):
        super().setUp()
        self.use(reader)
        self.t = self.now - 600
        self.folder = os.path.join(self.home, ".config/cmux/sidebars")
        with open(os.path.join(REPO, "sidebars/src/lib.js"), encoding="utf-8") as f:
            self.source = f"{cl.BUILT}\n{f.read()}\n// ---- test: end of lib.js\n"
        self.path = self.write(os.path.join(self.folder, "chats-projects.js"), self.source)

    def feed(self, path=None):
        with open(path or self.path, encoding="utf-8") as f:
            return json.loads(cl.LINE.search(f.read())[1])

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def said(self, line, name="Alpha", **more):
        return self.chat(name, [you("Go", self.t), says("The work.\n\n" + line, self.t + 60)], **more)


class Files(Base):
    def test_every_sidebar_that_build_sh_built(self):
        shutil.rmtree(self.folder)
        subprocess.run([os.path.join(REPO, "sidebars/build.sh"), "--no-reload"], check=True, capture_output=True)
        before = {n: self.read(os.path.join(self.folder, n)) for n in cl.NAMES}
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(cl.NAMES))
        a = self.said("Safe to close: merged")
        self.assertEqual(sorted(cl.run()), sorted(cl.NAMES))
        for name in cl.NAMES:
            path = os.path.join(self.folder, name)
            self.assertEqual(self.feed(path)["chats"][a.surface]["kind"], "done")
            self.assertEqual(cl.LINE.sub("const FEED = null;", self.read(path)), before[name], "more than one line changed")
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600, "others can read what your chats said")
        self.assertEqual(sorted(cl.clear()), sorted(cl.NAMES))
        self.assertEqual({n: self.read(os.path.join(self.folder, n)) for n in cl.NAMES}, before)
        self.assertEqual(cl.clear(), [])
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(cl.NAMES))
        self.assertEqual(os.listdir(os.path.dirname(self.folder)), ["sidebars"], "something was left beside the folder")

    def test_a_foreign_file_and_a_link_are_left_alone(self):
        self.said("Safe to close: merged")
        target = self.write("elsewhere/chats-details.js", self.source)
        os.symlink(target, os.path.join(self.folder, "chats-details.js"))
        foreign = self.write(os.path.join(self.folder, "chat-details.js"), "// My own sidebar\nconst FEED = null;\n")
        other = self.write(os.path.join(self.folder, "mine.js"), self.source)
        before = [self.read(p) for p in (target, foreign, other)]
        self.assertEqual(cl.run(), ["chats-projects.js"])
        self.assertEqual(cl.clear(), ["chats-projects.js"])
        self.assertEqual([self.read(p) for p in (target, foreign, other)], before)
        self.assertTrue(os.path.islink(os.path.join(self.folder, "chats-details.js")))

    def test_without_sidebars_it_reads_nothing(self):
        shutil.rmtree(self.folder)
        with mock.patch.object(reader, "chats", side_effect=AssertionError("read")):
            self.assertEqual(cl.run(), [])
        self.assertFalse(os.path.exists(self.folder))

    def test_no_write_when_nothing_has_changed(self):
        a = self.said("Safe to close: merged")
        self.assertEqual(len(cl.run()), 1)
        before = os.stat(self.path)
        self.assertEqual(cl.run(), [])
        self.assertEqual((os.stat(self.path).st_ino, os.stat(self.path).st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.append(a, you("More", self.t + 90), says("Needs you: pick one", self.t + 99))
        self.assertEqual(len(cl.run()), 1)
        self.assertEqual(self.feed()["chats"][a.surface]["kind"], "asks")

    def test_an_old_reading_is_written_again(self):
        self.said("Safe to close: merged")
        cl.run()
        text = self.read(self.path)
        feed = self.feed()
        old = {**feed, "read": feed["read"] - cl.REFRESH - 1}
        self.write(self.path, cl.LINE.sub(lambda m: f"const FEED = {json.dumps(old, sort_keys=True)};", text))
        self.assertEqual(len(cl.run()), 1)

    def test_a_build_while_it_writes_wins(self):
        self.said("Safe to close: merged")
        new = self.source + "// a newer build\n"
        real = json.dumps

        def dumps(*a, **k):  # between the look at the file and the write
            os.remove(self.path)
            self.write(self.path, new)
            return real(*a, **k)
        with mock.patch.object(cl.json, "dumps", dumps):
            self.assertEqual(cl.run(), [])
        self.assertEqual(self.read(self.path), new)
        self.assertEqual(os.listdir(os.path.dirname(self.folder)), ["sidebars"])

    def test_a_build_while_it_reads_the_chats_wins(self):
        self.said("Safe to close: merged")
        new, real = self.source + "// a newer build\n", reader.chats

        def chats(**k):
            self.write(self.path, new)
            return real(**k)
        with mock.patch.object(reader, "chats", chats):
            cl.run()
        self.assertIn("// a newer build", self.read(self.path))

    def test_words_that_look_like_code_stay_words(self):
        line = 'Needs you: is `const FEED = null;` right? \\1 \\g<0> </script> "quoted" end'
        a = self.said(line)
        cl.run()
        cl.run()
        self.assertEqual(len(cl.LINE.findall(self.read(self.path))), 1)
        self.assertIn('\\1 \\g<0> </script> "quoted"', self.feed()["chats"][a.surface]["why"])

    def test_it_asks_cmux_nothing(self):
        self.said("Safe to close: merged")
        cl.run()
        self.assertEqual(self.fake.calls(), [])

    def test_two_passes_at_once(self):
        with reader.locked("closing-lines"), self.assertRaises(BlockingIOError):
            cl.main(["run"])
        with self.assertRaises(SystemExit):
            cl.main(["what"])


class Kinds(Base):
    def kind(self, chat):
        entry = cl.look(reader.chats(ask_cmux=False)).get(chat.surface)
        return entry and (entry["kind"], entry["why"])

    def test_each_line(self):
        for line, want in {"Safe to close: merged": ("done", "merged"), "🟡 **You:** red or blue?": ("asks", "red or blue?"), "Running: CI": ("running", "CI"), "Waiting: on CI": ("waiting", "on CI"), "All good.": ("unknown", "")}.items():
            self.assertEqual(self.kind(self.said(line)), want, line)

    def test_while_it_works(self):
        a = self.said("Safe to close: merged")
        self.status(a, "busy")
        self.assertEqual(self.kind(a), ("working", ""))
        self.append(a, uses("Bash", self.t + 90))
        self.assertEqual(self.kind(a), ("working", ""))
        b = self.said("Needs you: red or blue?")
        for status in ("busy", "shell"):
            self.status(b, status)
            self.assertEqual(self.kind(b), ("asked", "red or blue?"))
        self.status(b, "waiting")
        self.assertEqual(self.kind(b)[0], "prompt")

    def test_stopped_and_interrupted(self):
        a = self.said("Safe to close: merged")
        self.append(a, you("More", self.t + 90), says("API Error: 529", self.t + 99, isApiErrorMessage=True))
        self.assertEqual(self.kind(a), ("stopped", "Stopped: API Error: 529"))
        b = self.chat("Beta", [*codex_turn("Go", "Safe to close: x", self.t), codex_event("turn_aborted", self.t + 90)], agent="codex")
        self.assertEqual(self.kind(b), ("unknown", ""))

    def test_stalled(self):
        for line, hours in (("Running: CI", 6), ("Waiting: on CI", 24)):
            a = self.said(line)
            word = line.split(":")[0].lower()
            self.transcript(a, a.lines, at=self.now - hours * 3600 + 60)
            self.assertEqual(self.kind(a)[0], word)
            self.transcript(a, a.lines, at=self.now - hours * 3600 - 60)
            self.assertEqual(self.kind(a)[0], "stalled")
            self.assertTrue(self.kind(a)[1].startswith("Stalled: "))

    def test_length_and_addresses(self):
        kind, why = self.kind(self.said("Needs you: see [this](https://a.example/b) " + "x" * 500))
        self.assertEqual(len(why), cl.LONG)
        self.assertTrue(why.startswith("see this xxx"))
        self.assertEqual(len(self.kind(self.said("Running: " + "x" * 500))[1]), cl.SHORT)

    def test_an_unreadable_chat_is_left_out_and_the_others_are_not(self):
        a, b = self.said("Safe to close: merged"), self.said("Safe to close: merged", "Beta")
        os.chmod(a.path, 0)
        self.assertIsNone(self.kind(a))
        self.assertEqual(self.kind(b)[0], "done")


@unittest.skipUnless(NODE, "node is missing")
class InTheSidebar(Base):
    """What lib.js makes of a feed that was written here."""

    def lists(self, *chats, **more):
        # lib.js lists chats of a temporary folder apart, and here every folder is one, unless it is shown as the user's.
        folder = lambda c: c.folder if more.get("as_it_is") else c.folder.replace(self.home, "/Users/sam")
        workspaces = [{"id": c.ws, "directory": folder(c), "title": c.name, "selected": False, "tabs": [{"id": c.surface, "surfaceId": c.surface, "title": c.name, **more.get("tab", {})}],
                       "agents": [{"id": c.session, "kind": c.agent, "panelId": c.surface, "status": "idle", "lastActivityAt": self.t + 61, **more.get("agent", {})}]} for c in chats]
        r = real_run([NODE, "-e", LISTS, "--", json.dumps({"file": self.path, "workspaces": workspaces, "now": time.time()})], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_each_kind_has_its_list(self):
        chats = {line: self.said(line, f"Chat {i}") for i, line in enumerate(("Safe to close: merged", "Needs you: red or blue?", "Running: CI", "Waiting: on CI", "All good."))}
        codex = self.chat("Codex", codex_turn("Go", "You: pick one", self.t), agent="codex")
        cl.run()
        found = self.lists(*chats.values(), codex)
        self.assertEqual({line: found[c.surface][:2] for line, c in chats.items()},
                         {"Safe to close: merged": ["done", "merged"], "Needs you: red or blue?": ["you", "red or blue?"], "Running: CI": ["running", "CI"], "Waiting: on CI": ["waits", "on CI"], "All good.": ["none", ""]})
        self.assertEqual(found[codex.surface][:2], ["you", "pick one"])

    def test_new_work_in_cmux_beats_the_file(self):
        a = self.said("Safe to close: merged")
        cl.run()
        self.assertEqual(self.lists(a, agent={"status": "working", "lastActivityAt": time.time() + 5})[a.surface][0], "running")
        self.assertEqual(self.lists(a, tab={"latestAt": time.time() + 5})[a.surface][0], "unchecked")
        self.assertEqual(self.lists(a, agent={"id": "another session"})[a.surface][0], "none")

    def test_an_idle_claude_that_cmux_takes_for_working(self):
        a = self.said("Safe to close: merged")
        cl.run()
        self.assertEqual(self.lists(a, agent={"status": "working"})[a.surface][0], "done")

    def test_a_workspace_folder_that_is_a_link(self):
        a = self.said("Safe to close: merged", folder="real-name")
        link = os.path.join(self.home, "code/old-name")
        os.symlink(a.folder, link)
        a.folder = link
        self.hook(a, cwd=link)
        cl.run()
        self.assertEqual(self.feed()["folders"], {link: os.path.join(self.home, "code/real-name")})
        self.assertEqual(self.lists(a, as_it_is=True)[a.surface][2], "real-name")

    def test_after_clear_the_sidebar_goes_by_cmux_alone(self):
        a = self.said("Needs you: red or blue?")
        cl.run()
        cl.clear()
        self.assertEqual(self.lists(a)[a.surface][:2], ["none", ""])


if __name__ == "__main__":
    unittest.main()
