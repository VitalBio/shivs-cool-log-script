"""
Checks for saving Jira credentials from the window.

Two of these are the reason this file exists rather than a manual try:

  the token must never reach an argument list, because every process on the
  machine can read one; and

  details Jira refuses must not replace details that work. Setting up again
  with a mistyped token used to overwrite a working token and then tell you
  it had failed, which is the worst of both.

Nothing here talks to Jira. A stand-in curl on PATH answers 200 for one
token and 401 for anything else, so the uploader's real code path runs --
the argument parsing, the stdin read, the file writing, the modes -- against
an answer this file chose.

Run:  python3 tests/test_jira_setup.py
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
UPLOADER = os.path.join(REPO, "shivs_jira_upload.sh")

FAKE_CURL = """\
#!/bin/bash
url="${@: -1}"
creds="$(cat)"
echo "$creds" > "$FAKE_CURL_SAW"
case "$url" in
  *attachment/meta*)
      if [[ "$creds" == *"good-token"* ]]; then
        printf '{"enabled": true, "uploadLimit": 10485760}\\n200'
      else
        printf '{"message":"unauthorized"}\\n401'
      fi ;;
  *) printf '{}\\n200' ;;
esac
"""

# Records how it was called, and answers nothing. For proving what does and
# does not reach an argument list.
NOSY = """\
#!/bin/bash
printf '%s\\n' "$@" > "$NOSY_ARGV"
cat > "$NOSY_STDIN"
exit 0
"""


class Saving(unittest.TestCase):

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="jira-setup-test-")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        self._write(os.path.join(self.bin, "curl"), FAKE_CURL)

        self.env = dict(os.environ)
        os.environ["HOME"] = self.home
        os.environ["PATH"] = self.bin + os.pathsep + os.environ["PATH"]
        os.environ["FAKE_CURL_SAW"] = os.path.join(self.home, "curl-saw")

        from data import scripts
        from ui import jira_setup
        self.scripts, self.setup = scripts, jira_setup
        scripts.JIRA_CONF = os.path.join(self.home, ".gl_jira")
        scripts.jira_script = lambda: UPLOADER

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.home, ignore_errors=True)

    def _write(self, path, body):
        with open(path, "w") as handle:
            handle.write(body)
        os.chmod(path, 0o755)

    def conf(self):
        with open(self.scripts.JIRA_CONF) as handle:
            return handle.read()

    def token_file(self):
        return os.path.join(self.home, ".gl_jira_token")

    # -- the happy path ------------------------------------------------------

    def test_details_jira_accepts_are_saved(self):
        ok, said = self.setup.save("vitalbio.atlassian.net", "a@b.com",
                                   "good-token")
        self.assertTrue(ok, said)
        self.assertIn("JIRA_SITE=vitalbio.atlassian.net", self.conf())
        self.assertIn("JIRA_EMAIL=a@b.com", self.conf())
        with open(self.token_file()) as handle:
            self.assertEqual(handle.read(), "good-token")

    def test_the_token_file_is_readable_only_by_its_owner(self):
        self.setup.save("vitalbio.atlassian.net", "a@b.com", "good-token")
        self.assertEqual(os.stat(self.token_file()).st_mode & 0o777, 0o600)

    def test_a_pasted_url_is_accepted_as_a_site(self):
        for typed in ("https://vitalbio.atlassian.net/",
                      "http://vitalbio.atlassian.net",
                      "vitalbio.atlassian.net"):
            ok, said = self.setup.save(typed, "a@b.com", "good-token")
            self.assertTrue(ok, said)
            self.assertIn("JIRA_SITE=vitalbio.atlassian.net", self.conf())

    def test_what_it_says_on_success_names_the_site(self):
        ok, said = self.setup.save("vitalbio.atlassian.net", "a@b.com",
                                   "good-token")
        self.assertTrue(ok)
        self.assertIn("vitalbio.atlassian.net", said)

    # -- the reason this is checked before it is written ---------------------

    def test_details_jira_refuses_are_not_saved(self):
        ok, said = self.setup.save("vitalbio.atlassian.net", "a@b.com", "wrong")
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(self.scripts.JIRA_CONF))
        self.assertIn("nothing was saved", said)

    def test_a_bad_second_attempt_leaves_the_working_one_alone(self):
        """Mistyping the token while changing a detail used to leave you with
        no working setup and a message saying so."""
        self.setup.save("vitalbio.atlassian.net", "a@b.com", "good-token")
        ok, _ = self.setup.save("vitalbio.atlassian.net", "a@b.com", "typo")
        self.assertFalse(ok)
        with open(self.token_file()) as handle:
            self.assertEqual(handle.read(), "good-token")
        self.assertIn("JIRA_EMAIL=a@b.com", self.conf())

    def test_a_missing_field_is_refused_without_a_request(self):
        for site, email, token in (("", "a@b.com", "good-token"),
                                   ("site", "", "good-token"),
                                   ("site", "a@b.com", "")):
            ok, said = self.setup.save(site, email, token)
            self.assertFalse(ok)
            self.assertIn("nothing saved", said)

    # -- the token's route ---------------------------------------------------

    def test_the_token_never_reaches_an_argument_list(self):
        """An argv is readable by every process on the machine. This stands a
        recorder in for the uploader and reads back exactly what it was
        handed."""
        nosy = os.path.join(self.bin, "nosy")
        self._write(nosy, NOSY)
        os.environ["NOSY_ARGV"] = os.path.join(self.home, "argv")
        os.environ["NOSY_STDIN"] = os.path.join(self.home, "stdin")
        self.scripts.jira_script = lambda: nosy

        self.setup.save("vitalbio.atlassian.net", "a@b.com", "s3cret-token")

        with open(os.environ["NOSY_ARGV"]) as handle:
            argv = handle.read()
        with open(os.environ["NOSY_STDIN"]) as handle:
            stdin = handle.read()
        self.assertNotIn("s3cret-token", argv)
        self.assertEqual(argv.strip(), "--save-credentials")
        self.assertIn("s3cret-token", stdin)

    def test_the_token_goes_to_curl_on_stdin_too(self):
        """The uploader hands it to curl the same way, for the same reason."""
        self.setup.save("vitalbio.atlassian.net", "a@b.com", "good-token")
        with open(os.environ["FAKE_CURL_SAW"]) as handle:
            self.assertIn("good-token", handle.read())

    # -- filling the dialog back in ------------------------------------------

    def test_the_two_harmless_fields_come_back_and_the_token_does_not(self):
        self.setup.save("vitalbio.atlassian.net", "a@b.com", "good-token")
        site, email = self.setup.saved_details()
        self.assertEqual((site, email), ("vitalbio.atlassian.net", "a@b.com"))

    def test_no_details_on_file_is_not_an_error(self):
        self.assertEqual(self.setup.saved_details(), ("", ""))

    def test_a_missing_uploader_is_reported_not_raised(self):
        self.scripts.jira_script = lambda: ""
        ok, said = self.setup.save("site", "a@b.com", "t")
        self.assertFalse(ok)
        self.assertIn("isn't installed", said)


class TheUploaderIsStillTheOnlyWriter(unittest.TestCase):
    """`glj --setup` in a terminal has to keep working, unchanged."""

    def test_the_interactive_flag_is_still_there(self):
        with open(UPLOADER) as handle:
            text = handle.read()
        self.assertIn('[[ "$1" == "--setup" ]]', text)
        self.assertIn('[[ "$1" == "--save-credentials" ]]', text)

    def test_the_script_parses(self):
        done = subprocess.run(["bash", "-n", UPLOADER], capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr.decode())


if __name__ == "__main__":
    unittest.main(verbosity=2)
