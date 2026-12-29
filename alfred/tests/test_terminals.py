"""Every terminal path: the note, folder and PATH reach the agent unchanged, and only the script path leaves Python.
Run: /usr/bin/python3 -m unittest discover -s alfred/tests -v (no terminal apps needed: they are stood in for)."""
import json
import os
import plistlib
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))
import agentchats as ac  # noqa: E402

AGENT = '#!/bin/sh\nprintf "PWD:%s\\n" "$(pwd -P)"\nfor a in "$@"; do printf "%s\\n" "$a"; done\n'


def make_bin(folder, name, body=AGENT):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class Terminals(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.pwned = os.path.join(self.tmp, "pwned")
        # a hostile folder name, cache path and PATH entry, beside the hostile notes
        self.folder = os.path.join(self.tmp, f"it's $(touch {self.pwned}) `touch {self.pwned}` \"q\" -x")
        os.makedirs(self.folder)
        self.bin = os.path.join(self.tmp, f"bin $(touch {self.pwned})'")
        for a in ac.AGENTS.values():
            make_bin(self.bin, a["bin"])
        cache = os.path.join(self.tmp, "Workflow Data", "it's $(x)")
        self.env = mock.patch.dict(os.environ, {"alfred_workflow_cache": cache, "HOME": self.tmp})
        self.env.start()
        ac.ENV, ac.CACHE, ac.HOME = os.environ, cache, self.tmp
        self.notes = [n.replace("{p}", self.pwned) for n in (
            "it's $(touch {p}) `touch {p}` ; touch {p} && echo \\n \"quoted\" \\'x\\' $HOME *", "-starts-with-dash", "{bin} {command}")]

    def tearDown(self):
        self.env.stop()
        ac.HOME = os.path.expanduser("~")

    def run_script(self, argv):
        """What the terminal would run, with a bare PATH: the script must find the agent through its own PATH line."""
        res = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                             env={"PATH": "/usr/bin:/bin", "HOME": self.tmp}, cwd=self.tmp)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(lines[0], "PWD:" + self.folder)
        return lines

    def launch(self, term, note, agent="claude"):
        """Open a window in `term` with every outside program stood in for; returns the command the terminal got."""
        calls = []
        run = lambda argv, **kw: calls.append(("run", argv, kw.get("input"))) or mock.Mock(returncode=1 if "cli" in argv else 0, stdout="", stderr="")
        popen = lambda argv, **kw: calls.append(("popen", argv, None)) or mock.Mock()
        with mock.patch.object(ac, "app_path", return_value="/Applications/X.app"), \
                mock.patch.object(ac, "path_for", return_value=[self.bin, "/usr/bin", "/bin"]), \
                mock.patch.object(ac.subprocess, "run", side_effect=run), mock.patch.object(ac.subprocess, "Popen", side_effect=popen):
            cmd = ac.open_window(term, self.folder, agent, ac.new_chat_argv(agent, note, "t"))
        return cmd, calls

    def test_every_terminal_runs_the_note_verbatim(self):
        for term in ("terminal", "iterm", "ghostty", "warp", "kitty", "wezterm", "alfred"):
            for agent in ac.AGENTS:
                for note in self.notes:
                    cmd, calls = self.launch(term, note, agent)
                    if term == "alfred":
                        argv = shlex.split(cmd)
                    elif term == "terminal":
                        argv = [calls[0][1][-1]]  # open -a Terminal <file>.command
                        self.assertTrue(argv[0].endswith(".command") and os.access(argv[0], os.X_OK))
                    elif term in ("iterm", "ghostty"):
                        _, osa, script = calls[0]
                        self.assertEqual(osa[:2], ["osascript", "-"])
                        self.assertNotIn(note, script, "user text never becomes AppleScript")
                        argv = ["/bin/sh", osa[2]]
                    elif term == "warp":
                        config = [c for c in os.listdir(os.path.join(self.tmp, ".warp", "launch_configurations"))][0]
                        text = open(os.path.join(self.tmp, ".warp", "launch_configurations", config)).read()
                        self.assertNotIn(note, text)
                        exec_line = [l for l in text.splitlines() if "exec:" in l][0]
                        argv = shlex.split(json.loads(exec_line.split("exec:", 1)[1]))
                        self.assertIn(("run", ["open", "warp://launch/" + config[:-5]], None), calls)
                    else:
                        argv = calls[-1][1][-2:] if term == "kitty" else [a for a in calls[-1][1] if a != "--"][-2:]
                    lines = self.run_script(argv)
                    self.assertEqual(lines[-1], note, (term, agent))
                    if term == "warp":
                        self.assertEqual(os.listdir(os.path.join(self.tmp, ".warp", "launch_configurations")), [],
                                         "the script deletes its Warp launch configuration")
        self.assertFalse(os.path.exists(self.pwned), "nothing in a note, folder or PATH runs as a command")

    def test_missing_terminal_is_named(self):
        with mock.patch.object(ac, "app_path", return_value=""):
            with self.assertRaises(ac.TerminalError) as e:
                ac.open_window("kitty", self.folder, "claude", ["--", "hi"])
        self.assertIn("kitty is not installed", str(e.exception))

    def test_automation_denial_is_explained(self):
        denied = mock.Mock(returncode=1, stderr="execution error: Not authorized to send Apple events to iTerm. (-1743)", stdout="")
        with mock.patch.object(ac.subprocess, "run", return_value=denied):
            with self.assertRaises(ac.TerminalError) as e:
                ac.osascript(ac.ITERM, "/x")
        self.assertIn("Automation", str(e.exception))

    def test_unanswered_permission_box_is_explained(self):
        hung = ac.subprocess.TimeoutExpired(["osascript"], 60)
        with mock.patch.object(ac.subprocess, "run", side_effect=hung):
            with self.assertRaises(ac.TerminalError) as e:
                ac.osascript(ac.GHOSTTY, "/x", "/y")
        self.assertIn("Click OK", str(e.exception))

    def test_route_keeps_errors_away_from_the_terminal(self):
        self.assertEqual(json.loads(ac.act_output("cmux is not running", ""))["alfredworkflow"]["variables"]["route"], "notify")
        out = json.loads(ac.act_output("", "/bin/sh '/x y/chat.sh'"))["alfredworkflow"]
        self.assertEqual((out["arg"], out["variables"]["route"]), ("/bin/sh '/x y/chat.sh'", "terminal"))


class DefaultTerminal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.plist = os.path.join(self.tmp, "ls.plist")

    def detect(self, handlers, installed=("iterm", "ghostty", "terminal")):
        with open(self.plist, "wb") as f:
            plistlib.dump({"LSHandlers": handlers}, f)
        with mock.patch.object(ac, "LS_PLIST", self.plist), mock.patch.object(ac, "cmux_path", return_value=""), \
                mock.patch.object(ac, "app_path", side_effect=lambda t: "/A.app" if t in installed else ""):
            return ac.default_terminal()

    def test_shell_role_then_all(self):
        self.assertEqual(self.detect([{"LSHandlerContentType": "public.unix-executable", "LSHandlerRoleShell": "com.googlecode.iTerm2"}]), "iterm")
        self.assertEqual(self.detect([{"LSHandlerContentType": "com.apple.terminal.shell-script", "LSHandlerRoleAll": "com.mitchellh.ghostty"}]), "ghostty")

    def test_editors_missing_apps_and_no_choice_mean_terminal(self):
        self.assertEqual(self.detect([{"LSHandlerContentType": "public.unix-executable", "LSHandlerRoleAll": "com.microsoft.VSCode"}]), "terminal")
        self.assertEqual(self.detect([{"LSHandlerContentType": "public.unix-executable", "LSHandlerRoleAll": "net.kovidgoyal.kitty"}]), "terminal")
        self.assertEqual(self.detect([]), "terminal")
        with mock.patch.object(ac, "LS_PLIST", os.path.join(self.tmp, "none")), mock.patch.object(ac, "cmux_path", return_value=""):
            self.assertEqual(ac.default_terminal(), "terminal")
        with mock.patch.object(ac, "LS_PLIST", os.path.join(self.tmp, "none")), mock.patch.object(ac, "cmux_path", return_value="/x/cmux"):
            self.assertEqual(ac.default_terminal(), "cmux", "people who used this with cmux keep it")

    def test_setting_wins(self):
        with mock.patch.dict(os.environ, {"terminal": "wezterm"}):
            self.assertEqual(ac.terminal_choice(), "wezterm")
        with mock.patch.dict(os.environ, {"terminal": "auto"}), mock.patch.object(ac, "default_terminal", return_value="warp"):
            self.assertEqual(ac.terminal_choice(), "warp")


ANSWER = None  # set per test: what the stand-in model answers


class Brief(unittest.TestCase):
    """Add Context: the note goes out word for word, a model's context below it, and any failure sends the note as typed."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.a, self.b = os.path.join(self.tmp, "web"), os.path.join(self.tmp, "api")
        os.makedirs(self.a)
        os.makedirs(self.b)
        self.answer = {"folder": self.b, "goal": "An empty cart checks out without a 500.", "cover": ["the cart total code", 5],
                       "further": [], "done": ["an empty cart reaches the receipt page"], "effort": "high"}

    def cli(self, body):
        return make_bin(os.path.join(self.tmp, "cli"), "claude", "#!/bin/sh\ncat >/dev/null\n" + body)

    def answering(self, data):
        return self.cli("printf '%s' " + shlex.quote(json.dumps(data)) + "\n")

    def test_answer_json_tolerates_fences_and_chatter(self):
        self.assertEqual(ac.answer_json('```json\n{"goal": "x"}\n```'), {"goal": "x"})
        self.assertEqual(ac.answer_json('Sure! {"goal": "y", "folder": ""} hope that helps'), {"goal": "y", "folder": ""})
        self.assertEqual(ac.answer_json("no json"), {})
        self.assertEqual(ac.answer_json("[1, 2]"), {})

    def test_context_folder_and_effort(self):
        context, folder, effort, why = ac.expand("claude", self.answering(self.answer), "cart 500", "", [self.a, self.b])
        self.assertEqual((folder, effort, why), (self.b, "high", ""))
        self.assertEqual(context, ac.ADDED + "\nFinished means: An empty cart checks out without a 500.\n"
                                  "Look at:\n- the cart total code\nCheck it by:\n- an empty cart reaches the receipt page")
        self.answer.update(folder="/etc", effort="ultra-max")
        _, folder, effort, _ = ac.expand("claude", self.answering(self.answer), "n", "", [self.a])
        self.assertEqual((folder, effort), ("", ""), "a folder outside the list and an unknown effort are ignored")

    def test_failures_fall_back(self):
        self.assertIn("expected shape", ac.expand("claude", self.cli("echo nonsense\n"), "n", "", [self.a])[3])
        self.assertIn("longer than 1", ac.expand("claude", self.cli("sleep 5\n"), "n", "", [self.a], timeout=1)[3])
        self.assertIn("error", ac.expand("claude", self.cli("echo boom >&2; exit 3\n"), "n", "", [self.a])[3])
        self.assertIn("could not start", ac.expand("claude", os.path.join(self.tmp, "nope"), "n", "", [self.a])[3])

    def serve(self, handler_body):
        """A stand-in Messages API on 127.0.0.1 that records requests."""
        import http.server
        import threading
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("content-length", 0))
                seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}, json.loads(self.rfile.read(length) or b"{}")))
                handler_body(self)

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/v1/messages", seen

    def test_api_key_path(self):
        reply = json.dumps({"content": [{"type": "text", "text": json.dumps(self.answer)}]}).encode()

        def ok(h):
            h.send_response(200)
            h.end_headers()
            h.wfile.write(reply)
        url, seen = self.serve(ok)
        with mock.patch.dict(os.environ, {"AGENT_LAUNCHER_API_URL": url}), mock.patch.object(ac, "read_key", return_value="sk-ant-test-123"):
            context, folder, _, why = ac.expand("anthropic", "", "cart 500", "", [self.a, self.b])
        self.assertEqual((folder, why), (self.b, ""))
        self.assertIn("Finished means:", context)
        self.assertEqual(seen[0][1].get("x-api-key"), "sk-ant-test-123")
        self.assertTrue(seen[0][2]["model"].startswith("claude-"))

    def test_api_errors_and_redirects_keep_the_key_home(self):
        def deny(h):
            h.send_response(401)
            h.end_headers()
        url, _ = self.serve(deny)
        with mock.patch.dict(os.environ, {"AGENT_LAUNCHER_API_URL": url}), mock.patch.object(ac, "read_key", return_value="sk-ant-x"):
            self.assertIn("check your key", ac.expand("anthropic", "", "n", "", [self.a])[3])
        other, elsewhere = self.serve(lambda h: (h.send_response(200), h.end_headers()))

        def move(h):
            h.send_response(307)
            h.send_header("Location", other)
            h.end_headers()
        url, _ = self.serve(move)
        with mock.patch.dict(os.environ, {"AGENT_LAUNCHER_API_URL": url}), mock.patch.object(ac, "read_key", return_value="sk-ant-x"):
            self.assertIn("307", ac.expand("anthropic", "", "n", "", [self.a])[3])
        self.assertEqual(elsewhere, [], "a redirect never carries the key anywhere")
        with mock.patch.object(ac, "read_key", return_value=""):
            self.assertIn("no Anthropic API key", ac.expand("anthropic", "", "n", "", [self.a])[3])

    def test_end_to_end_in_the_window(self):
        exe = self.answering(self.answer)
        agent_dir = os.path.join(self.tmp, "agents")
        make_bin(agent_dir, "claude")
        job = os.path.join(self.tmp, "job.json")
        note = "the cart `id` $(rm -rf /) returns 500"
        with open(job, "w") as f:
            json.dump({"agent": "claude", "argv": ac.new_chat_argv("claude", ac.NOTE_SLOT, "t"), "note": note,
                       "selection": "Error: 500 at /checkout", "folder": "", "folders": [self.a, self.b],
                       "how": "claude", "cli_path": exe, "model": "", "effort": ""}, f)
        res = subprocess.run(["/usr/bin/python3", ac.__file__, "brief", job], capture_output=True, text=True,
                             env={"PATH": f"{agent_dir}:/usr/bin:/bin", "HOME": self.tmp}, cwd=self.tmp, stdin=subprocess.DEVNULL)
        out = res.stdout
        self.assertIn("PWD:" + self.b, out)
        args = out.split("PWD:" + self.b + "\n", 1)[1]
        self.assertIn("--effort\nhigh\n--\n" + note + "\n\nSelected text (copied from another app", args, "note first, verbatim")
        self.assertTrue(args.rstrip("\n").endswith("Check it by:\n- an empty cart reaches the receipt page"))
        self.assertFalse(os.path.exists(job), "the job file holds the note: it is deleted")

    def test_effort_never_overrides_the_person(self):
        argv = ac.new_chat_argv("claude", ac.NOTE_SLOT, "t")
        self.assertEqual(ac.with_effort(argv, "claude", "xhigh")[-4:], ["--effort", "xhigh", "--", ac.NOTE_SLOT])
        self.assertEqual(ac.with_effort(["--effort", "low", "--", ac.NOTE_SLOT], "claude", "high"), ["--effort", "low", "--", ac.NOTE_SLOT])
        self.assertEqual(ac.with_effort(["-i", ac.NOTE_SLOT], "agy", "high"), ["-i", ac.NOTE_SLOT], "Antigravity takes no effort")

    def test_rows(self):
        with mock.patch.dict(os.environ, {"enhance": "off", "default_agent": "claude"}):
            self.assertEqual(ac.brief_row("fix it", self.a), [])
        with mock.patch.dict(os.environ, {"enhance": "codex", "default_agent": "claude"}):
            row = ac.brief_row("fix it", self.a)[0]
        self.assertEqual(row["variables"]["action"], "brief")
        self.assertNotIn("selection", row["variables"], "a row must not blank the Universal Action's selection")
        with mock.patch.dict(os.environ, {"enhance": "anthropic"}), mock.patch.object(ac, "has_key", return_value=False):
            self.assertEqual(ac.brief_row("fix it")[0]["variables"]["action"], "set_key")

    def test_saving_the_key_keeps_it_out_of_arguments(self):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw.get("input") or ""))
            out = "sk-ant-api03-" + "a" * 40 + "\n" if argv[0] == "osascript" else ""
            return mock.Mock(returncode=0, stdout=out, stderr="")
        with mock.patch.object(ac.subprocess, "run", side_effect=run), mock.patch.object(ac, "read_key", return_value="sk-ant-api03-" + "a" * 40):
            self.assertIn("Saved", ac.save_key())
        self.assertFalse(any("sk-ant" in " ".join(argv) for argv, _ in calls), "the key never appears in a process list")
        self.assertIn("sk-ant-api03-", calls[-1][1])
        with mock.patch.object(ac.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="hello world\n", stderr="")):
            self.assertIn("doesn't look like", ac.save_key())
        with mock.patch.object(ac.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr="User canceled. (-128)")):
            self.assertEqual(ac.save_key(), "No key saved")

    def test_opening_message(self):
        self.assertEqual(ac.opening("fix it"), "fix it")
        self.assertEqual(ac.opening("fix it", "", ac.ADDED + "\nLook at:\n- x"), "fix it\n\n" + ac.ADDED + "\nLook at:\n- x")


class Paths(unittest.TestCase):
    def test_nvm_newest_by_number(self):
        tmp = tempfile.mkdtemp()
        for v in ("v9.11.0", "v22.1.0", "v18.0.0"):
            make_bin(os.path.join(tmp, ".nvm", "versions", "node", v, "bin"), "codex")
        with mock.patch.object(ac, "HOME", tmp):
            self.assertEqual([d.split("/")[-2] for d in ac.nvm_dirs()], ["v22.1.0", "v18.0.0", "v9.11.0"])

    def test_login_path_skips_other_shells(self):
        with mock.patch.dict(os.environ, {"SHELL": "/opt/homebrew/bin/fish"}):
            self.assertEqual(ac.login_path(), "")


if __name__ == "__main__":
    unittest.main()
