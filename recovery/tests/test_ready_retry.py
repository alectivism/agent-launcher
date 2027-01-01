"""ready-retry.zsh in an interactive zsh, with a stand-in for the function that reports the prompt to cmux. No cmux, and no socket."""
import os
import pty
import select
import shutil
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../shared/tests"))
from fake_cmux import Sandbox  # noqa: E402

HOOK = os.path.join(HERE, "../ready-retry.zsh")


@unittest.skipUnless(shutil.which("zsh"), "zsh is missing")
class ReadyRetry(Sandbox):
    def shell(self, seconds, typed=b"", hook=True, **env):
        """(how often the prompt was reported, the retry log) of a shell that stood at its prompt this long."""
        reports = os.path.join(self.home, "reports")
        stand_in = f"_cmux_report_shell_activity_state() {{ print -r -- \"$1\" >> {reports} }}\n" if hook else ""
        self.write("zdot/.zshrc", f"{stand_in}source {HOOK!r}\n_cmux_rr_delays=(1 1 1)\n")
        log = os.path.join(self.home, ".local/state/agent-launcher/recovery/ready-retry.log")
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(self.home)
            os.execve("/bin/zsh", ["zsh", "-i"], {"HOME": self.home, "PATH": os.environ["PATH"], "TERM": "xterm-256color", "ZDOTDIR": os.path.join(self.home, "zdot"), "CMUX_SURFACE_ID": "TEST-SURFACE", **env})
        end, sent = time.time() + seconds, not typed
        while time.time() < end:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    os.read(fd, 65536)
                except OSError:
                    break
                if not sent:
                    os.write(fd, typed)
                    sent = True
        os.close(fd)
        os.kill(pid, 9)
        os.waitpid(pid, 0)
        return self.lines(reports), self.lines(log)

    def lines(self, path):
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    def test_the_report_is_sent_again_three_times(self):
        reports, log = self.shell(5)
        self.assertEqual(reports, ["prompt"] * 3)
        self.assertEqual([line.split()[1:] for line in log], [["retry", str(i), "TEST-SURFACE"] for i in range(3)])

    def test_a_command_ends_it(self):
        self.assertEqual(self.shell(2.5, typed=b"true\n"), ([], []))

    def test_outside_cmux_and_switched_off(self):
        self.assertEqual(self.shell(1.8, CMUX_SURFACE_ID=""), ([], []))
        self.assertEqual(self.shell(1.8, CMUX_NO_READY_RETRY="1"), ([], []))
        self.assertEqual(self.shell(1.8, hook=False), ([], []))


if __name__ == "__main__":
    unittest.main()
