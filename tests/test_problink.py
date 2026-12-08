"""
Checks for the problink session.

The script this builds becomes root on an instrument and types into a prompt,
having crossed a local shell, ssh and a root shell on the way. Each of those
would quote it differently, so most of what is worth pinning is that it comes
out the other end as exactly what was written -- and that the places where it
could guess instead refuse.

The remote half is run for real against a stub binary rather than matched
against a string: a script that reads correctly and does nothing is the thing
these tests exist to catch.

Run:  python3 tests/test_problink.py
"""

import base64
import collections
import fcntl
import os
import pty
import re
import select
import shlex
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import problink              # noqa: E402

# Stands in for problink, and refuses a pipe exactly as problink does. The
# real one dies with ENOTTY ("Inappropriate ioctl for device") before reading
# a byte, which is the bug these tests exist to keep out.
STUB = """\
#!/bin/bash
if [ ! -t 0 ]; then
  echo "stub: Errored during run: Inappropriate ioctl for device" >&2
  exit 25
fi
# ...and dies on a zero-width terminal the way linefeed does. A pty created
# without a window size reports 0, and problink divides by it.
size="$(stty size 2>/dev/null || echo '0 0')"
if [ "${size##* }" -eq 0 ] 2>/dev/null; then
  echo "stub: panicked at writer.rs: attempt to divide by zero" >&2
  exit 101
fi
sleep "${STUB_LOAD_SECONDS:-0}"
echo "problink REPL stub with 366 file descriptors loaded"
while IFS= read -r line; do echo "GOT: $line"; done
echo "stub: stdin closed"
"""

# Stands in for util-linux `script`, whose -c/-f flags macOS's own does not
# have. It is the real thing in the one way that matters: the child gets a
# genuine pty, and our pipe is copied into it.
FAKE_SCRIPT = """\
#!%s
import os, pty, select, sys

argv = sys.argv[1:]
command, log = "", ""
while argv:
    item = argv.pop(0)
    if item == "-c":
        command = argv.pop(0)
    elif item in ("-q", "-f", "-e"):
        continue
    else:
        log = item

pid, master = pty.fork()
if pid == 0:
    os.execv("/bin/bash", ["/bin/bash", "-c", command])

# pty.spawn() would do most of this, but it leaves the pty open when our own
# stdin ends, and the child then blocks on a read that can never return. A
# real terminal sends EOF at that point, so this one does too.
watching = [master, 0]
with open(log, "wb", buffering=0) as typescript:
    while master in watching:
        ready, _, _ = select.select(watching, [], [])
        if master in ready:
            try:
                data = os.read(master, 1024)
            except OSError:
                data = b""
            if not data:
                break
            os.write(1, data)
            typescript.write(data)
        if 0 in ready:
            data = os.read(0, 1024)
            if data:
                os.write(master, data)
            else:
                os.write(master, b"\\x04")      # ^D, as a terminal would
                watching.remove(0)
os.waitpid(pid, 0)
"""


class WhatGetsTyped(unittest.TestCase):

    def test_the_port_is_upper_and_the_script_is_lower(self):
        """The device names the port CC and the repo names the folder cc. One
        list, two spellings, and getting either wrong fails on the instrument
        rather than here."""
        self.assertEqual(problink.device("cc"), "/dev/ttyCC")
        self.assertEqual(problink.init_script("CC"), "scripts/cc_firmware/init")

    def test_a_subsystem_with_init_types_both_lines(self):
        self.assertEqual(problink.repl_lines("IA"), [
            "conn serial /dev/ttyIA 2000000",
            "exec scripts/ia_firmware/init",
        ])

    def test_ch_runs_its_init_like_the_rest(self):
        """CH used to connect and stop, on the belief that its init needed
        more than one exec. It does not."""
        self.assertEqual(problink.repl_lines("CH"), [
            "conn serial /dev/ttyCH 2000000",
            "exec scripts/ch_firmware/init",
        ])

    def test_every_subsystem_connects_and_inits(self):
        """No subsystem is half-done any more, and a new one that arrives
        without both lines is a mistake rather than a policy."""
        for name in problink.names():
            lines = problink.repl_lines(name)
            self.assertEqual(len(lines), 2, name)
            self.assertTrue(lines[0].startswith("conn serial "), name)
            self.assertTrue(lines[1].startswith("exec scripts/"), name)

    def test_every_offered_subsystem_produces_lines(self):
        for name in problink.names():
            self.assertTrue(problink.repl_lines(name))

    def test_an_unknown_subsystem_is_refused(self):
        for bad in ("XX", "", None, "cc; rm -rf /"):
            with self.assertRaises(ValueError):
                problink.repl_lines(bad)

    def test_a_missing_host_is_refused(self):
        with self.assertRaises(ValueError):
            problink.command("", "CC")


class TheRemoteScript(unittest.TestCase):
    """Run for real, with a stub standing in for problink.

    The stub goes on PATH, not in REPL_DIR, because that is where the real one
    is. The first version of this looked in the directory instead and passed
    its tests perfectly -- the device was the only thing that disagreed:

        problink: expected one problink-* in /etc/problink-repl,
                  found: problink-*

    /etc/problink-repl holds a scripts symlink and nothing else; the binary
    lives in /run/current-system/sw/bin. So these now put the stub where the
    device puts it.
    """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="problink-test-")
        self.bin = os.path.join(self.dir, "bin")
        self.repl = os.path.join(self.dir, "repl")
        os.makedirs(self.bin)
        os.makedirs(os.path.join(self.repl, "scripts"))
        self.real_root = problink.REPL_DIR
        problink.REPL_DIR = self.repl
        self.fake_script()

    def fake_script(self):
        path = os.path.join(self.bin, "script")
        with open(path, "w") as fh:
            fh.write(FAKE_SCRIPT % sys.executable)
        os.chmod(path, stat.S_IRWXU)

    def tearDown(self):
        problink.REPL_DIR = self.real_root

    def binary(self, name="problink-repl-4.20.13-b6584ad"):
        path = os.path.join(self.bin, name)
        with open(path, "w") as fh:
            fh.write(STUB)
        os.chmod(path, stat.S_IRWXU)
        return path

    def run_script(self, subsystem="CC", typed="", path=None, load=None):
        script = os.path.join(self.dir, "run.sh")
        with open(script, "w") as fh:
            fh.write(problink.remote_script(subsystem))
        env = dict(os.environ)
        # The stub's directory first, then the usual places -- the script
        # itself needs basename and cat, and a PATH holding only the stub
        # tests nothing except that coreutils exist.
        env["PATH"] = (path or self.bin) + ":/usr/bin:/bin"
        if load is not None:
            env["STUB_LOAD_SECONDS"] = str(load)
        return subprocess.run(["/bin/bash", script], input=typed, env=env,
                              capture_output=True, text=True, timeout=30)

    def test_the_two_lines_arrive_at_the_prompt(self):
        self.binary()
        out = self.run_script("CC").stdout
        self.assertIn("GOT: conn serial /dev/ttyCC 2000000", out)
        self.assertIn("GOT: exec scripts/cc_firmware/init", out)

    def test_they_arrive_in_order(self):
        """init on a port that was never connected is a different failure,
        and a confusing one."""
        self.binary()
        out = self.run_script("CC").stdout
        self.assertLess(out.index("GOT: conn serial"), out.index("GOT: exec"))

    def test_the_session_is_still_yours_afterwards(self):
        """The whole point. If the fed lines closed the input, you would land
        on a dead prompt."""
        self.binary()
        out = self.run_script("CC", typed="something I typed\n").stdout
        self.assertIn("GOT: something I typed", out)
        self.assertLess(out.index("GOT: exec"), out.index("GOT: something"))

    def test_the_binary_is_found_on_path_not_in_the_directory(self):
        """The bug this replaces: it looked in /etc/problink-repl, which holds
        only a scripts symlink. The real binary is on PATH."""
        self.binary("problink-repl-9.9.9-deadbee")
        out = self.run_script("CC").stdout
        self.assertIn("problink: using problink-repl-9.9.9-deadbee", out)

    def test_the_name_in_the_directory_is_not_mistaken_for_it(self):
        """A file of that name sitting in REPL_DIR must not satisfy the search
        -- that is exactly the wrong answer the first version gave."""
        stray = os.path.join(self.repl, "problink-repl-0.0.0-aaaaaaa")
        with open(stray, "w") as fh:
            fh.write(STUB)
        os.chmod(stray, stat.S_IRWXU)
        done = self.run_script("CC")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("expected one problink*", done.stderr)

    def test_either_naming_is_found(self):
        """It is problink-repl-* today and was described as problink-*. Both
        should work rather than one of them being a silent failure."""
        for name in ("problink-4.20.13-b6584ad", "problink-repl-4.20.13-b6584ad"):
            with self.subTest(name=name):
                self.setUp()
                self.binary(name)
                self.assertIn(f"problink: using {name}",
                              self.run_script("CC").stdout)

    def test_the_same_binary_on_PATH_twice_is_still_one(self):
        """PATH often lists a directory more than once, and on these devices
        several entries point at the same profile. Counting the name twice
        would refuse a device that is perfectly fine."""
        self.binary()
        twice = f"{self.bin}:{self.bin}"       # the duplicate PATH entry
        out = self.run_script("CC", path=twice).stdout
        self.assertIn("problink: using problink-repl-4.20.13-b6584ad", out)

    def test_two_binaries_stop_rather_than_pick(self):
        """Choosing between two builds is guessing which one you meant, and
        the wrong one talks to the instrument just as happily."""
        self.binary("problink-repl-4.20.13-b6584ad")
        self.binary("problink-repl-4.21.0-aaaaaaa")
        done = self.run_script("CC")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("expected one problink*", done.stderr)

    def test_no_binary_says_so(self):
        done = self.run_script("CC")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("expected one problink*", done.stderr)

    def test_a_missing_directory_says_so(self):
        """The cd still matters: exec's scripts/ path is relative to it."""
        problink.REPL_DIR = os.path.join(self.dir, "nowhere")
        done = self.run_script("CC")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no", done.stderr.lower())

    def test_a_file_that_is_not_executable_is_not_run(self):
        path = os.path.join(self.bin, "problink-repl-4.20.13-b6584ad")
        with open(path, "w") as fh:
            fh.write(STUB)
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        done = self.run_script("CC")
        self.assertNotEqual(done.returncode, 0)

    def test_problink_is_given_a_terminal_not_a_pipe(self):
        """The bug this replaces. Handed a pipe, problink gets as far as
        loading its descriptors and dies with ENOTTY before reading a byte:

            Errored during run: Io(Os { code: 25, ...
              message: "Inappropriate ioctl for device" })

        The stub refuses a pipe the same way, so a script that stopped using
        `script` would fail here rather than on an instrument."""
        self.binary()
        done = self.run_script("CC")
        self.assertNotIn("Inappropriate ioctl", done.stderr)
        self.assertIn("GOT: conn serial", done.stdout)

    def test_problink_gets_a_terminal_with_a_width(self):
        """The second thing that went wrong on a device. script(1) takes the
        window size from its own stdin, and ours is a pipe, so the pty came up
        0x0 -- and problink's line editor divides by the width:

            panicked at linefeed-0.6.0/src/writer.rs:887:28:
            attempt to divide by zero

        It survived the short "[no connection]" prompt and died on the longer
        one conn gives it, so the crash arrived only after the connection was
        already open. The pty here is 0x0 too unless the script sets it.
        """
        self.binary()
        # Without the fix the stub dies at once, the banner never lands and
        # the feeder waits out its full thirty seconds. Shorten that so this
        # fails with its own message instead of a timeout.
        real = problink.READY_TRIES
        try:
            problink.READY_TRIES = 5
            done = self.run_script("CC")
        finally:
            problink.READY_TRIES = real
        self.assertNotIn("divide by zero", done.stderr)
        self.assertIn("GOT: conn serial", done.stdout)

    def test_a_width_is_set_even_with_no_terminal_to_measure(self):
        """stty reads /dev/tty, which is there under ssh -t and not when
        something else runs this. A fallback matters more than the number."""
        body = problink.remote_script("CC")
        self.assertIn("rows=", body)
        self.assertIn("cols=", body)
        self.assertIn("stty rows", body)

    def test_it_waits_for_the_prompt_before_typing(self):
        """A pty swallows anything written before the program reads. With 366
        descriptors to load that window is real, and a delay guessed here is
        a delay wrong on somebody else's device."""
        self.binary()
        out = self.run_script("CC", load=2).stdout
        self.assertIn("GOT: conn serial /dev/ttyCC 2000000", out)
        self.assertIn("GOT: exec scripts/cc_firmware/init", out)

    def test_it_gives_up_waiting_rather_than_hanging(self):
        """If the banner never comes -- a reworded one, a version that says
        nothing -- the lines go anyway. A prompt you must paste into beats a
        window that never returns."""
        quiet = STUB.replace(
            'echo "problink REPL stub with 366 file descriptors loaded"', "true")
        path = os.path.join(self.bin, "problink-repl-4.20.13-b6584ad")
        with open(path, "w") as fh:
            fh.write(quiet)
        os.chmod(path, stat.S_IRWXU)
        real = problink.READY_TRIES
        try:
            problink.READY_TRIES = 2          # ~0.4s, not 30
            out = self.run_script("CC").stdout
        finally:
            problink.READY_TRIES = real
        self.assertIn("GOT: conn serial", out)

    def test_a_device_without_script_still_opens_a_session(self):
        """No pre-typing there, but a prompt is most of the value.

        PATH has to hold no `script` at all, not merely lose ours: macOS
        ships one of its own with different flags, and leaving /usr/bin on
        PATH meant this test was quietly exercising that instead -- it hung
        rather than failing, which is how it was noticed.
        """
        bare = os.path.join(self.dir, "bare")
        os.makedirs(bare)
        for tool in ("basename", "sleep", "grep", "cat", "mktemp", "rm"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, os.path.join(bare, tool))
        self.binary()
        shutil.copy2(os.path.join(self.bin, "problink-repl-4.20.13-b6584ad"),
                     os.path.join(bare, "problink-repl-4.20.13-b6584ad"))
        self.assertIsNone(shutil.which("script", path=bare))

        script = os.path.join(self.dir, "run.sh")
        with open(script, "w") as fh:
            fh.write(problink.remote_script("CC"))
        env = dict(os.environ, PATH=bare)
        done = subprocess.run(["/bin/bash", script], input="", env=env,
                              capture_output=True, text=True, timeout=30)
        self.assertIn("yours to", done.stderr)

    def test_ch_goes_all_the_way_through_like_the_rest(self):
        """It used to connect and stop, and say so on stderr."""
        self.binary()
        done = self.run_script("CH")
        self.assertIn("GOT: conn serial /dev/ttyCH 2000000", done.stdout)
        self.assertIn("GOT: exec scripts/ch_firmware/init", done.stdout)
        self.assertNotIn("not automated", done.stderr)


class TheLineTerminalIsHanded(unittest.TestCase):

    def test_it_asks_for_a_terminal_on_the_far_end(self):
        """Without -t there is no tty: sudo cannot ask, and problink has no
        prompt to draw."""
        line = problink.command("proto-0030", "CC")
        self.assertIn("ssh -t ", line)

    def test_the_payload_survives_the_journey_unchanged(self):
        """It crosses a local shell, ssh and a root shell. base64 is there so
        none of them has an opinion about it."""
        line = problink.command("proto-0030", "CC")
        blob = re.findall(r"\b[A-Za-z0-9+/]{40,}={0,2}", line)
        self.assertTrue(blob, line)
        back = base64.b64decode(blob[0]).decode()
        self.assertEqual(back, problink.remote_script("CC"))

    def test_the_remote_part_is_one_quoted_argument(self):
        """Split by a shell, the remote command has to arrive whole."""
        line = problink.command("proto-0030", "CC")
        parts = shlex.split(line)
        self.assertEqual(parts[0], "ssh")
        self.assertIn("mktemp", parts[-1])
        self.assertIn("sudo -i bash", parts[-1])

    def test_it_never_carries_a_password(self):
        """sudo may ask on the device. The person is sitting there; this app
        has no business holding the answer."""
        line = problink.command("proto-0030", "CC")
        for word in ("password", "passwd", "-S", "askpass"):
            self.assertNotIn(word, line.lower())

    def test_the_temporary_script_is_cleaned_up(self):
        self.assertIn("rm -f", problink.command("proto-0030", "CC"))

    def test_what_the_window_prints_is_readable(self):
        """`shown` is what a person reads before it runs. A base64 blob tells
        them nothing, which is the same as not showing it."""
        shown = problink.shown("proto-0030", "CC")
        self.assertIn("proto-0030", shown)
        self.assertNotIn("base64", shown)
        self.assertLess(len(shown), 160)

    def test_the_header_offers_the_lines_to_paste(self):
        """The fallback if problink ignores what was piped to it."""
        note = problink.note("proto-0030", "CC")
        for line in problink.repl_lines("CC"):
            self.assertIn(line, note)

    def test_the_header_no_longer_calls_anything_half_done(self):
        for name in problink.names():
            self.assertNotIn("isn't automated", problink.note("proto-0030", name))


class TheTerminalItBorrows(unittest.TestCase):
    """What happens to the terminal the session is handed.

    Every other test here gives the script a pipe for stdin. That is honest
    about everything except the terminal, and the terminal is where this one
    went wrong: you could open a session, watch the two lines land, and then
    not be able to type into it. Characters appeared and were wiped a moment
    later.

    The cause was the half of script(1) we had not replaced. Given a terminal
    for stdin it puts that terminal into raw mode, because it is relaying
    keystrokes to a program that does its own line editing. Given a pipe it
    does not -- and the only thing left on the ssh pty is `cat`, which never
    touches termios. So the pty kept sshd's settings:

        isig icanon iexten echo

    ICANON held every keystroke until Enter; ECHO drew them on a screen
    problink believed it owned, and problink wiped them on its next redraw.

    None of that is visible through a pipe, so these run the script on a real
    pty and read the line discipline off the other end of it.
    """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="problink-tty-")
        self.bin = os.path.join(self.dir, "bin")
        self.repl = os.path.join(self.dir, "repl")
        os.makedirs(self.bin)
        os.makedirs(os.path.join(self.repl, "scripts"))
        self.real_root = problink.REPL_DIR
        problink.REPL_DIR = self.repl
        for name, body in (("script", FAKE_SCRIPT % sys.executable),
                           ("problink-repl-4.20.13-b6584ad", STUB)):
            path = os.path.join(self.bin, name)
            with open(path, "w") as fh:
                fh.write(body)
            os.chmod(path, stat.S_IRWXU)

    def tearDown(self):
        problink.REPL_DIR = self.real_root
        shutil.rmtree(self.dir, ignore_errors=True)

    def session(self, typed="", subsystem="CC", timeout=25):
        """Run the script on a pty and report what the terminal looked like.

        Three samples: before it starts, once the second line has landed --
        the session live, with you sitting at the prompt -- and after it has
        exited. Bounded at every step, and it never waits on the child
        without a way out: an earlier version of this called waitpid with no
        timeout and hung instead of failing, which is the one outcome a test
        must not have.
        """
        script = os.path.join(self.dir, "run.sh")
        with open(script, "w") as fh:
            fh.write(problink.remote_script(subsystem))
        env = dict(os.environ)
        env["PATH"] = self.bin + ":/usr/bin:/bin"

        pid, master = pty.fork()
        if pid == 0:                                  # pragma: no cover
            try:
                os.execve("/bin/bash", ["/bin/bash", script], env)
            finally:
                os._exit(127)

        # A terminal has a size. Without one the stub dies the way linefeed
        # does, and this would be measuring that instead.
        fcntl.ioctl(master, termios.TIOCSWINSZ,
                    struct.pack("HHHH", 40, 120, 0, 0))

        before = termios.tcgetattr(master)
        during, output = None, ""
        typed_at, quit_at, reaped = None, None, False
        deadline = time.time() + timeout

        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:                       # the child let go
                    chunk = b""
                if chunk:
                    output += chunk.decode("utf-8", "replace")

            if during is None and "GOT: exec" in output:
                during = termios.tcgetattr(master)    # the session, live
                if typed:
                    os.write(master, typed.encode())
                    typed_at = time.time()
                else:
                    quit_at = self.quit(master)

            if quit_at is None and typed_at is not None and \
                    "GOT: " + typed.strip() in output:
                quit_at = self.quit(master)

            if quit_at is not None and os.waitpid(pid, os.WNOHANG)[0]:
                reaped = True
                break

        after = termios.tcgetattr(master)
        if not reaped:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        os.close(master)
        return self.Session(before, during, after, output, reaped)

    Session = collections.namedtuple(
        "Session", "before during after output exited")

    @staticmethod
    def quit(master):
        """^D at the prompt, which is how you leave problink.

        Nothing is sent after it on purpose. The window has to come back by
        itself; needing a keystroke to collect it is the bug below.
        """
        os.write(master, b"\x04")
        return time.time()

    def test_the_session_is_not_in_canonical_mode(self):
        """ICANON here means problink gets nothing until you press Enter, so
        its line editor, its history and its Ctrl-C are all dead."""
        run = self.session()
        self.assertIsNotNone(run.during, f"never got going:\n{run.output}")
        self.assertFalse(run.during[3] & termios.ICANON)

    def test_the_terminal_does_not_echo_while_problink_owns_it(self):
        """The visible half of the bug. Two things drawing the same line, and
        the one that redraws wins."""
        run = self.session()
        self.assertIsNotNone(run.during, f"never got going:\n{run.output}")
        self.assertFalse(run.during[3] & termios.ECHO)

    def test_what_you_type_is_not_echoed_twice(self):
        """The same thing from the outside, which is how it was reported."""
        run = self.session(typed="whoami\n")
        self.assertIn("GOT: whoami", run.output)
        self.assertEqual(run.output.count("whoami"), 2,
                         f"expected one echo and one GOT line:\n{run.output!r}")

    def test_the_window_closes_when_problink_does(self):
        """It used to not. The feeder was piped into script, so the shell
        waited for both halves, and the half holding `cat` was blocked on a
        terminal that never ends -- the window sat there until you pressed a
        key, which bought you `cat: stdout: Broken pipe` and an exit. Harmless
        on its own; with the terminal in raw mode it is a window that has
        stopped echoing and will not leave."""
        run = self.session()
        self.assertTrue(run.exited,
                        f"still running after ^D:\n{run.output}")
        self.assertNotIn("Broken pipe", run.output)

    def test_the_terminal_is_handed_back_the_way_it_was_lent(self):
        """A session that exits leaving raw mode on is worse than one that
        never opened: the shell underneath it stops echoing too, and nothing
        on screen says why."""
        run = self.session()
        self.assertIsNotNone(run.during, f"never got going:\n{run.output}")
        self.assertTrue(run.after[3] & termios.ECHO)
        self.assertTrue(run.after[3] & termios.ICANON)
        self.assertEqual(run.before, run.after)


if __name__ == "__main__":
    unittest.main(verbosity=2)
