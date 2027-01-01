"""install.py in an empty home folder: what it puts there, what it refuses, what is left when it is gone.

launchctl, swiftc, codesign, tccutil and defaults are stand-ins. AGENT_LAUNCHER_TEST_BUILD=1 builds one app with the real swiftc and codesign.
"""
import json
import os
import plistlib
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../shared/tests"))
from fake_cmux import REPO, STUB, Sandbox, real_run  # noqa: E402

PIECES = ("closing-lines", "child-chats", "recovery", "peek", "jump")
SHARE, STATE, AGENTS = ".local/share/agent-launcher", ".local/state/agent-launcher", "Library/LaunchAgents"
LABEL = "io.github.alectivism.agent-launcher."
SWIFTC = STUB + """while [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done
printf '#!/bin/sh\\necho ALL PASS\\n' > "$out"; chmod 755 "$out"
"""


class Base(Sandbox):
    def setUp(self):
        super().setUp()
        self.program("swiftc", SWIFTC)
        self.program("sleep", "#!/bin/sh\n")  # install.py lets its question to cmux wait half a second, each time
        self.sidebars()

    def sidebars(self):
        real_run([os.path.join(REPO, "sidebars/build.sh"), "--no-reload"], check=True, capture_output=True)

    def install(self, *words, code=0, script=None):
        r = real_run(["/usr/bin/python3", script or os.path.join(REPO, "install.py"), *words], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def jobs(self):
        folder = os.path.join(self.bin, "jobs")
        return sorted(j.replace(LABEL, "") for j in os.listdir(folder)) if os.path.isdir(folder) else []

    def there(self):
        return sorted(p for p in os.listdir(os.path.join(self.home, SHARE))) if os.path.isdir(os.path.join(self.home, SHARE)) else []

    def ours(self):
        """Every file that belongs to us, outside the sidebars' own folder."""
        return sorted(p for p, what in self.tree(".config").items() if what is not None)


class Adding(Base):
    def test_each_piece_alone_again_and_gone(self):
        for piece in PIECES:
            with self.subTest(piece=piece):
                before = self.tree()
                self.assertIn(f"{piece} is installed.", self.install("add", piece, "--no-start"))
                self.assertEqual(self.there(), sorted([piece, "install.py"]))
                self.assertFalse(os.path.exists(os.path.join(self.home, AGENTS)))
                first = self.tree()
                self.install("add", piece, "--no-start")
                self.assertEqual(self.tree(), first, "a second time changed something")
                self.assertIn("installed, not running", next(line for line in self.install("status").splitlines() if line.startswith(piece)))
                self.install("remove", piece)
                left = {p: v for p, v in self.tree().items() if p not in before}
                self.assertEqual([p for p, v in left.items() if v is not None], [], "files were left")
                self.assertIn(f"{piece} is not installed.", self.install("remove", piece, "--purge"))
                shutil.rmtree(os.path.join(self.home, ".local"), ignore_errors=True)
        self.assertEqual(self.jobs(), [])
        self.assertNotIn("launchctl bootstrap", " ".join(self.stubs()))

    def test_the_files(self):
        self.install("add", *PIECES, "--no-start")
        for name, source in {"closing-lines/closing_lines.py": "closing-lines/closing_lines.py", "closing-lines/reader.py": "shared/reader.py", "child-chats/reader.py": "shared/reader.py",
                             "recovery/ready-retry.zsh": "recovery/ready-retry.zsh", "peek/Chat Peek.app/Contents/Resources/reader.py": "shared/reader.py", "peek/Chat Peek.app/Contents/Resources/peek.py": "peek/peek.py"}.items():
            with open(os.path.join(self.home, SHARE, name)) as a, open(os.path.join(REPO, source)) as b:
                self.assertEqual(a.read(), b.read(), name)
        with open(os.path.join(self.home, SHARE, "jump/Jump to Bottom.app/Contents/Info.plist"), "rb") as f:
            info = plistlib.load(f)
        self.assertEqual((info["CFBundleIdentifier"], info["CFBundleExecutable"], info["LSUIElement"]), (LABEL + "jump", "cmux-jump", True))

    def test_the_commands_run(self):
        self.install("add", "child-chats", "recovery", "--no-start")
        for name, want in (("child-chats", "0 open. Closing by itself is off"), ("chats-recover", "no matching frozen generation")):
            path = os.path.join(self.home, ".local/bin", name)
            self.assertTrue(os.path.islink(path))
            r = real_run([path], capture_output=True, text=True, timeout=30)
            self.assertIn(want, r.stdout, r.stderr)
        self.assertEqual([c[0] for c in self.fake.calls() if c[0] not in ("identify", "tree")], [])

    def test_started(self):
        out = self.install("add", *PIECES)
        self.assertEqual(self.jobs(), sorted(PIECES))
        self.assertIn("Closing by itself is off", out)
        for piece in PIECES:
            with open(os.path.join(self.home, AGENTS, f"{LABEL}{piece}.plist"), "rb") as f:
                job = plistlib.load(f)
            self.assertEqual((job["Label"], job["EnvironmentVariables"]["HOME"]), (LABEL + piece, self.home))
            program = next(a for a in job["ProgramArguments"] if a.startswith(self.home))
            self.assertTrue(os.access(program, os.X_OK), program)
            self.assertNotIn(REPO, str(job), "it still needs the clone")
            self.assertNotIn("--yes", job["ProgramArguments"])
        self.assertEqual(self.install("status").count("installed, running"), 5)
        again = self.install("add", "child-chats", "jump")
        self.assertIn("stop child-chats", again)
        self.assertIn("It is unchanged", again)
        self.assertEqual(self.jobs(), sorted(PIECES))
        self.assertEqual(sum(line.startswith("swiftc") for line in self.stubs()), 2, "an unchanged app was built again and loses its permission")
        self.assertNotIn("tccutil", " ".join(self.stubs()))

    def test_further_settings_folders_go_into_the_job(self):
        os.environ.update(CLAUDE_CONFIG_DIR="/x/.claude-work", CODEX_HOME="/x/codex")
        self.install("add", "child-chats")
        with open(os.path.join(self.home, AGENTS, LABEL + "child-chats.plist"), "rb") as f:
            env = plistlib.load(f)["EnvironmentVariables"]
        self.assertEqual((env["CLAUDE_CONFIG_DIR"], env["CODEX_HOME"]), ("/x/.claude-work", "/x/codex"))

    def test_no_start_over_a_piece_that_runs(self):
        self.install("add", "child-chats")
        self.install("add", "child-chats", "--no-start")
        self.assertEqual(self.jobs(), [])
        self.assertFalse(os.path.exists(os.path.join(self.home, AGENTS, LABEL + "child-chats.plist")))

    def test_a_command_of_the_same_name_is_left_alone(self):
        own = self.write(".local/bin/child-chats", "#!/bin/sh\n# mine\n")
        self.assertIn("is something else", self.install("add", "child-chats", "--no-start"))
        self.install("remove", "child-chats", "--purge")
        with open(own) as f:
            self.assertIn("# mine", f.read())


class DryRuns(Base):
    def test_nothing_is_written(self):
        before = self.tree()
        out = self.install("add", *PIECES, "--dry-run")
        self.assertEqual(out.count("would: start it with"), 5)
        self.assertEqual(self.tree(), before)
        self.install("add", *PIECES)
        before, jobs = self.tree(), self.jobs()
        out = self.install("remove", *PIECES, "--purge", "--dry-run")
        self.assertEqual(out.count("would: stop"), 5)
        self.assertEqual((self.tree(), self.jobs()), (before, jobs))
        self.assertNotIn("is installed", out)


class Refusing(Base):
    def test_without_the_sidebars(self):
        shutil.rmtree(os.path.join(self.home, ".config"))
        before = self.tree()
        for piece in ("closing-lines", "peek"):
            self.assertIn("it needs the sidebars", self.install("add", piece, code=1))
        self.write(".config/cmux/sidebars/chats-projects.js", "// my own\n")
        self.assertIn("is not ours", self.install("add", "closing-lines", code=1))
        shutil.rmtree(os.path.join(self.home, ".config"))
        self.assertEqual(self.tree(), before)
        self.assertIn("jump is installed", self.install("add", "closing-lines", "jump", "--no-start", code=1), "one refusal stops the others")

    def test_when_cmux_refuses_programs_outside_its_tabs(self):
        self.fake.refuses("identify", "Access denied")
        before = self.tree()
        for piece in ("child-chats", "recovery", "peek"):
            self.assertIn("Socket Control Mode", self.install("add", piece, code=1))
        self.assertEqual(self.tree(), before)
        self.install("add", "closing-lines", "jump", "--no-start")

    def test_an_app_that_cannot_be_built_or_fails_its_test(self):
        self.program("swiftc", "#!/bin/sh\necho 'error: no' >&2\nexit 1\n")
        self.assertIn("could not be built", self.install("add", "jump", code=1))
        self.program("swiftc", SWIFTC.replace("echo ALL PASS", "echo 1 FAILED; exit 1"))
        self.assertIn("failed its own test", self.install("add", "jump", code=1))
        self.assertEqual((self.there(), self.jobs()), ([], []))

    def test_words_it_does_not_know(self):
        before = self.tree()
        for words in ((), ("add",), ("add", "sidebars"), ("remove",), ("add", "jump", "--force"), ("what", "jump")):
            self.assertTrue(self.install(*words, code=1))
        self.assertEqual(self.tree(), before)

    def test_macos_does_not_start_it(self):
        self.program("launchctl", "#!/bin/sh\n[ \"$1\" = bootstrap ] && echo 'Bootstrap failed: 5' >&2\nexit 1\n")
        self.assertIn("macOS did not start child-chats: Bootstrap failed: 5", self.install("add", "child-chats", code=1))


class Removing(Base):
    def setUp(self):
        super().setUp()
        before = self.ours()
        self.install("add", *PIECES)
        # What the pieces leave behind once they have run.
        for words in (["child-chats/child_chats.py", "on"], ["child-chats/child_chats.py", "run"], ["closing-lines/closing_lines.py", "run"]):
            real_run(["/usr/bin/python3", os.path.join(self.home, SHARE, *words[:1]), *words[1:]], check=True, capture_output=True, timeout=30)
        self.write(f"{STATE}/recovery/snapshot.json", {})
        self.write(f"{STATE}/peek/closed.json", {})
        self.write("Library/Logs/agent-launcher/child-chats.log", "x\n")
        self.before = before

    def feeds(self):
        folder = os.path.join(self.home, ".config/cmux/sidebars")
        out = []
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name)) as f:
                out.append("const FEED = null;" in f.read())
        return out

    def test_your_lists_stay(self):
        self.assertEqual(self.feeds(), [False] * 3)
        out = self.install("remove", *PIECES)
        self.assertEqual((self.jobs(), self.there(), self.feeds()), ([], [], [True] * 3))
        self.assertIn("Its settings and lists are still in ~/.local/state/agent-launcher/child-chats", out)
        with open(os.path.join(self.home, STATE, "child-chats/settings.json")) as f:
            self.assertTrue(json.load(f)["on"])
        self.assertEqual(os.listdir(os.path.join(self.home, AGENTS)), [])
        self.assertEqual(os.listdir(os.path.join(self.home, ".local/bin")), [])
        self.assertEqual(sorted(line for line in self.stubs() if line.startswith(("tccutil", "defaults"))),
                         sorted([f"tccutil reset Accessibility {LABEL}{p}" for p in ("peek", "jump")] + [f"defaults delete {LABEL}{p}" for p in ("peek", "jump")]))

    def test_one_piece_leaves_the_others(self):
        self.install("remove", "child-chats", "--purge")
        self.assertEqual(self.jobs(), sorted(set(PIECES) - {"child-chats"}))
        self.assertEqual(self.there(), sorted({*PIECES, "install.py"} - {"child-chats"}))
        self.assertEqual(self.feeds(), [False] * 3)

    def test_without_the_clone(self):
        self.install("remove", *PIECES, "--purge", script=os.path.join(self.home, SHARE, "install.py"))
        self.assertEqual((self.jobs(), self.there()), ([], []))

    def test_purge_takes_each_pieces_own_folder(self):
        self.install("remove", *PIECES, "--purge")
        left = [p for p in self.ours() if p not in self.before and not p.startswith(f"{STATE}/shared/")]
        self.assertEqual(left, [])

    def test_purge_of_everything_leaves_nothing(self):
        self.install("remove", *PIECES, "--purge")
        self.assertEqual([p for p in self.ours() if p not in self.before], [])

    def test_the_line_in_zshrc_is_yours_to_take_out(self):
        rc = self.write(".zshrc", "source ~/.local/share/agent-launcher/recovery/ready-retry.zsh\n")
        self.assertIn("ready-retry.zsh out of ~/.zshrc yourself", self.install("remove", "recovery"))
        self.assertTrue(os.path.getsize(rc))


@unittest.skipUnless(os.environ.get("AGENT_LAUNCHER_TEST_BUILD"), "set AGENT_LAUNCHER_TEST_BUILD=1 to build the apps with the real swiftc")
class RealBuild(Base):
    def test_both_apps(self):
        for name in ("swiftc", "codesign"):
            os.remove(os.path.join(self.bin, name))
        self.install("add", "peek", "jump", "--no-start")
        for path in ("peek/Chat Peek.app", "jump/Jump to Bottom.app"):
            real_run(["/usr/bin/codesign", "--verify", "--strict", os.path.join(self.home, SHARE, path)], check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
