"""
Checks on which machine a fetch actually lands on.

Some devices answer to two names: the short one you type, and a longer lab
name with a mainboard number on the end. The script picks between them, and
getting it wrong is not a small bug -- every service in the run fails against
a box that isn't there, and the output blames ssh rather than the choice.

The check used to be "does the longer name resolve?". It does not: a lab DNS
record outlives the lease it was made for, so proto-0028-3725-007 resolved
beautifully to a 10.x address the instrument had given up days ago, and every
fetch went there while the device sat answering on its short name. So the
question asked now is whether something is listening on 22, and the first test
below is that exact situation.

The other half is cost. A black-holed address is the slow case, and macOS's
nc bounds a *connect* only with -G; -w there bounds idle reads, and the wait
is 75 seconds. Two tests pin the flag, because getting it wrong costs nothing
visible until someone is sitting in front of a window that looks hung.

Nothing here touches the network. Fakes for dscacheutil and nc on PATH answer
whatever each test decides, so the real script runs end to end against it.

Run:  python3 tests/test_ssh_name.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FETCH = os.path.join(REPO, "shivs_cool_log_script.sh")
BASH = shutil.which("bash") or "/bin/bash"

# A device the script knows a longer name for, and that longer name.
SHORT, LONG = "proto-0028", "proto-0028-3725-007"

FAKE_DSCACHEUTIL = """\
#!/bin/bash
# dscacheutil -q host -a name <name>
name="${@: -1}"
case " $FAKE_RESOLVE " in *" $name "*) echo "ip_address: 10.0.0.1" ;; esac
exit 0
"""

FAKE_NC = """\
#!/bin/bash
echo "$*" >> "$FAKE_NC_LOG"
if [[ "$1" == "-h" ]]; then
  echo "   -w secs     Timeout for connects and final net reads"
  [[ "${FAKE_NC_HAS_G:-1}" == "1" ]] && echo "   -G conntimo Connection timeout in seconds"
  exit 1                      # the real nc -h exits 1, which is the point
fi
name="${@: -2:1}"
case " $FAKE_ANSWER " in *" $name "*) exit 0 ;; esac
exit 1
"""


class Harness(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.home = os.path.join(self.dir, "home")
        self.bin = os.path.join(self.dir, "bin")
        os.makedirs(self.home)
        os.makedirs(self.bin)
        self.nc_log = os.path.join(self.dir, "nc.log")
        self._write("dscacheutil", FAKE_DSCACHEUTIL)
        self._write("nc", FAKE_NC)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _write(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as fh:
            fh.write(body)
        os.chmod(path, 0o755)

    def run_gl(self, *args, resolve=(SHORT, LONG), answer=(SHORT,), **extra):
        env = dict(os.environ)
        env.update({
            "HOME": self.home,
            "PATH": self.bin + os.pathsep + env["PATH"],
            "FAKE_RESOLVE": " ".join(resolve),
            "FAKE_ANSWER": " ".join(answer),
            "FAKE_NC_LOG": self.nc_log,
        })
        env.pop("GL_HOME", None)
        env.update({k: str(v) for k, v in extra.items()})
        out = subprocess.run([BASH, FETCH, *args], capture_output=True,
                             text=True, env=env, timeout=60)
        return out.stdout.strip()

    def probes(self):
        """Every argument list the fake nc was called with, minus `nc -h`."""
        try:
            with open(self.nc_log) as fh:
                return [ln.strip() for ln in fh if not ln.startswith("-h")]
        except OSError:
            return []

    def flag(self):
        return os.path.join(self.home, ".gl_home")


class WhichNameGetsUsed(Harness):
    def test_a_name_that_resolves_but_does_not_answer_is_not_used(self):
        # The bug, exactly: the long name resolves, nothing is there.
        self.assertEqual(self.run_gl("--ssh-target", SHORT), SHORT)

    def test_a_name_that_answers_is_used(self):
        self.assertEqual(
            self.run_gl("--ssh-target", SHORT, answer=(SHORT, LONG)), LONG)

    def test_a_device_with_no_longer_name_is_left_alone(self):
        self.assertEqual(self.run_gl("--ssh-target", "beast"), "beast")

    def test_a_name_that_does_not_resolve_is_never_probed(self):
        # Resolving is the cheap question; it comes first so the slow one is
        # only asked when it can matter.
        self.assertEqual(self.run_gl("--ssh-target", SHORT, resolve=(SHORT,)), SHORT)
        self.assertEqual(self.probes(), [])

    def test_the_longer_name_is_the_one_probed(self):
        self.run_gl("--ssh-target", SHORT)
        self.assertTrue(any(LONG in p for p in self.probes()), self.probes())


class WorkingFromHome(Harness):
    def test_the_flag_file_stops_the_substitution(self):
        open(self.flag(), "w").close()
        # Even with the long name answering, the name you typed is the one used.
        self.assertEqual(
            self.run_gl("--ssh-target", SHORT, answer=(SHORT, LONG)), SHORT)

    def test_nothing_is_probed_from_home(self):
        open(self.flag(), "w").close()
        self.run_gl("--ssh-target", SHORT, answer=(SHORT, LONG))
        self.assertEqual(self.probes(), [])

    def test_the_env_var_turns_it_on_without_the_file(self):
        self.assertEqual(
            self.run_gl("--ssh-target", SHORT, answer=(SHORT, LONG), GL_HOME=1),
            SHORT)

    def test_the_env_var_turns_it_off_despite_the_file(self):
        open(self.flag(), "w").close()
        self.assertEqual(
            self.run_gl("--ssh-target", SHORT, answer=(SHORT, LONG), GL_HOME=0),
            LONG)

    def test_on_and_off_are_remembered_in_a_file(self):
        # A file rather than a line in the script, so an upgrade that replaces
        # the script doesn't quietly switch it back off.
        self.assertEqual(self.run_gl("--home"), "off")
        self.run_gl("home", "on")
        self.assertTrue(os.path.exists(self.flag()))
        self.assertEqual(self.run_gl("--home"), "on")
        self.run_gl("home", "off")
        self.assertFalse(os.path.exists(self.flag()))
        self.assertEqual(self.run_gl("--home"), "off")

    def test_turning_it_on_twice_is_not_an_error(self):
        self.run_gl("home", "on")
        self.assertIn("on", self.run_gl("home", "on").lower())
        self.assertEqual(self.run_gl("--home"), "on")


class TheProbeIsBounded(Harness):
    def test_macos_netcat_is_given_a_connect_timeout(self):
        # -w alone bounds idle reads on macOS, not the connect: a black-holed
        # address hangs for 75 seconds. -G is what makes it 2.
        self.run_gl("--ssh-target", SHORT, FAKE_NC_HAS_G=1)
        self.assertTrue(any("-G" in p for p in self.probes()), self.probes())

    def test_linux_netcat_is_given_w_instead(self):
        self.run_gl("--ssh-target", SHORT, FAKE_NC_HAS_G=0)
        probes = self.probes()
        self.assertTrue(probes)
        self.assertFalse(any("-G" in p for p in probes), probes)
        self.assertTrue(any("-w" in p for p in probes), probes)

    def test_the_help_text_is_read_without_a_pipeline(self):
        """`nc -h` exits 1. Piped into grep under `set -o pipefail` that fails
        the pipeline however well the grep matched, so every Mac would be told
        it has no -G and would wait 75 seconds on a dead address."""
        with open(FETCH) as fh:
            body = fh.read()
        start = body.index("host_answers()")
        probe = body[start:body.index("\n}", start)]
        self.assertNotIn("| grep", probe)

    def test_without_nc_the_short_name_wins(self):
        os.remove(os.path.join(self.bin, "nc"))
        for tool in ("grep", "cat", "sed"):
            real = shutil.which(tool)
            if real:
                os.symlink(real, os.path.join(self.bin, tool))
        env = dict(os.environ)
        env.update({"HOME": self.home, "PATH": self.bin,
                    "FAKE_RESOLVE": f"{SHORT} {LONG}", "FAKE_ANSWER": LONG,
                    "FAKE_NC_LOG": self.nc_log})
        env.pop("GL_HOME", None)
        out = subprocess.run([BASH, FETCH, "--ssh-target", SHORT],
                             capture_output=True, text=True, env=env, timeout=60)
        # Can't tell, so don't gamble on the longer name.
        self.assertEqual(out.stdout.strip(), SHORT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
