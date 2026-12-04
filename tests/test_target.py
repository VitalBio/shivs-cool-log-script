"""
Checks on what glj is willing to attach.

A directory target is tarred *whole* -- every file under it, not only the
.txt files it counted first. That is fine for a run folder and dangerous for
anything above one: pointed at $HOME it would pack `~/.gl_jira_token` and
`~/.ssh` into an attachment that everyone on the ticket can download. One
mistyped argument is all that stands between those two cases, which is why
the refusal is pinned here rather than left to care.

The tests that matter are the ones proving the guard cannot be walked around
-- through a parent directory, or through a symlink -- and the two proving it
does not fire on the things people actually attach. A guard that refuses real
runs gets deleted, and then the first one stops protecting anything.

Nothing here talks to Jira. A stand-in curl on PATH answers the attachment
limit, so the real script runs end to end against an answer this file chose.

Run:  python3 tests/test_target.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
UPLOADER = os.path.join(REPO, "shivs_jira_upload.sh")

FAKE_CURL = """\
#!/bin/bash
url="${@: -1}"
cat > /dev/null
case "$url" in
  *attachment/meta*) printf '{"enabled": true, "uploadLimit": 10485760}\\n200' ;;
  *issue/*)          printf '{"fields":{"summary":"a ticket"}}\\n200' ;;
  *)                 printf '{}\\n200' ;;
esac
"""

TOKEN = "s3cret-token"


class Targets(unittest.TestCase):

    def setUp(self):
        # The fake home sits inside a scratch root so that the root itself is
        # a directory which *contains* the token without being $HOME -- the
        # case the second test needs.
        self.root = tempfile.mkdtemp(prefix="glj-target-test-")
        self.home = os.path.join(self.root, "home")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)

        curl = os.path.join(self.bin, "curl")
        with open(curl, "w") as handle:
            handle.write(FAKE_CURL)
        os.chmod(curl, 0o755)

        self.write(os.path.join(self.home, ".gl_jira"),
                   "JIRA_SITE=vitalbio.atlassian.net\nJIRA_EMAIL=a@b.com\n")
        self.write(os.path.join(self.home, ".gl_jira_token"), TOKEN)
        os.makedirs(os.path.join(self.home, ".ssh"))
        self.write(os.path.join(self.home, ".ssh", "id_ed25519"), "PRIVATE KEY")

        # A run folder shaped the way gl writes one.
        self.run_dir = os.path.join(self.home, "LOGS_12_04_26", "proto-0028",
                                    "12-04-26T10-00-00")
        os.makedirs(self.run_dir)
        self.write(os.path.join(self.run_dir, "proto-0028_cc_driver_log.txt"),
                   "a log line\n")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, path, body):
        with open(path, "w") as handle:
            handle.write(body)

    def glj(self, target):
        env = dict(os.environ)
        env["HOME"] = self.home
        env["PATH"] = self.bin + os.pathsep + env["PATH"]
        return subprocess.run([UPLOADER, "PROD-1234", target, "--dry-run"],
                              capture_output=True, text=True, timeout=60,
                              cwd=self.root, env=env)

    def refused(self, target):
        done = self.glj(target)
        said = done.stdout + done.stderr
        self.assertNotEqual(done.returncode, 0, said)
        self.assertIn("Refusing", said)
        return said

    # -- the targets that would publish a credential -------------------------

    def test_the_home_folder_is_refused(self):
        said = self.refused(self.home)
        self.assertIn("credentials included", said)

    def test_a_folder_above_home_is_refused_and_names_the_file(self):
        """Not $HOME itself, so the name check alone would wave it through.
        It still holds the token, two levels down."""
        said = self.refused(self.root)
        self.assertIn(".gl_jira_token", said)

    def test_the_root_of_the_disk_is_refused(self):
        self.refused("/")

    def test_a_symlink_to_home_is_refused(self):
        """`pwd -P` is what makes this fail. Comparing the names as given
        would see two different strings and pack the lot."""
        link = os.path.join(self.root, "shortcut")
        os.symlink(self.home, link)
        self.refused(link)

    def test_nothing_is_packed_when_a_target_is_refused(self):
        """The refusal has to land before the work, not after it: a tar of
        $HOME written to /tmp is a leak even if it is never uploaded."""
        before = set(os.listdir(tempfile.gettempdir()))
        self.refused(self.home)
        new = set(os.listdir(tempfile.gettempdir())) - before
        self.assertFalse([n for n in new if n.startswith("glj.")], new)

    # -- the targets people actually attach ----------------------------------

    def test_a_run_folder_is_attached_as_before(self):
        done = self.glj(self.run_dir)
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, said)
        self.assertNotIn("Refusing", said)
        self.assertIn("proto-0028_cc_driver_log.txt", said)

    def test_a_single_file_in_home_is_still_allowed(self):
        """The guard is about what a *directory* target sweeps up. One named
        file is only ever itself, so asking for one is not refused."""
        one = os.path.join(self.home, "notes.txt")
        self.write(one, "just this\n")
        done = self.glj(one)
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, said)
        self.assertNotIn("Refusing", said)

    def test_the_token_is_never_in_what_would_be_sent(self):
        """A backstop for all of the above: whatever glj reports it is about
        to attach, the saved token is not in it."""
        for target in (self.run_dir, os.path.join(self.home, "LOGS_12_04_26")):
            done = self.glj(target)
            self.assertNotIn(TOKEN, done.stdout + done.stderr, target)


if __name__ == "__main__":
    unittest.main(verbosity=2)
