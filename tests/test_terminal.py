"""
Checks for handing a setup step to Terminal.

The interesting part is what is NOT here: no credential, no token, nothing
the person wouldn't paste into a terminal themselves. These are published
install commands written to a file so that Terminal can open it. The file is
the only thing this module creates, so the tests are mostly about that file --
what is in it, who can read it, and that a command never arrives mangled.

`open` is stood in for, so running this starts no windows.

Run:  python3 tests/test_terminal.py
"""

import os
import stat
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ui import terminal                  # noqa: E402


class Opening(unittest.TestCase):

    def setUp(self):
        self.seen = []
        self.real = subprocess.run

        def fake(argv, **kwargs):
            self.seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        subprocess.run = fake

    def tearDown(self):
        subprocess.run = self.real
        for path in getattr(self, "made", []):
            try:
                os.unlink(path)
            except OSError:
                pass

    def open_it(self, command, note="Doing a thing."):
        ok, detail = terminal.run(command, note)
        self.made = getattr(self, "made", []) + ([detail] if ok else [])
        return ok, detail

    def body(self, path):
        with open(path) as handle:
            return handle.read()

    def test_it_asks_the_system_to_open_the_file_with_terminal(self):
        ok, path = self.open_it("claude auth login")
        self.assertTrue(ok, path)
        self.assertEqual(self.seen[0][:3], ["/usr/bin/open", "-a", "Terminal"])
        self.assertEqual(self.seen[0][3], path)

    def test_the_command_is_in_the_script_exactly_as_given(self):
        """A pipe, a URL and quotes all survive. The install line has all
        three, and a mangled one fails in a way nobody could diagnose."""
        command = 'curl -fsSL https://claude.ai/install.sh | bash'
        ok, path = self.open_it(command)
        self.assertTrue(ok)
        self.assertIn(command, self.body(path))

    def test_the_note_is_shown_before_anything_runs(self):
        ok, path = self.open_it("claude auth login",
                                note="A browser will open.")
        self.assertIn("A browser will open.", self.body(path))

    def test_the_file_is_executable_and_private(self):
        ok, path = self.open_it("claude auth login")
        mode = os.stat(path).st_mode & 0o777
        self.assertEqual(mode, 0o700)

    def test_it_is_a_command_file_so_terminal_is_what_opens_it(self):
        ok, path = self.open_it("claude auth login")
        self.assertTrue(path.endswith(".command"), path)

    def test_the_window_says_what_to_do_next(self):
        ok, path = self.open_it("claude auth login")
        self.assertIn("The Lore Keeper", self.body(path))

    def test_a_failure_is_reported_rather_than_raised(self):
        def refuses(argv, **kwargs):
            raise OSError("Terminal is not installed")
        subprocess.run = refuses
        ok, detail = terminal.run("claude auth login", "note")
        self.assertFalse(ok)
        self.assertIn("Terminal", detail)

    def test_nothing_is_opened_for_an_empty_command(self):
        ok, detail = terminal.run("   ", "note")
        self.assertFalse(ok)
        self.assertEqual(self.seen, [])


class WhatTheCardOffers(unittest.TestCase):
    """Which steps get a Terminal button, and which deliberately do not."""

    def setUp(self):
        from data import analysis_setup
        self.setup = analysis_setup
        self.real_path, self.real_auth = (analysis_setup.claude_path,
                                          analysis_setup.claude_auth)
        analysis_setup.forget()

    def tearDown(self):
        self.setup.claude_path = self.real_path
        self.setup.claude_auth = self.real_auth
        self.setup.forget()

    def test_installing_claude_can_be_fired_off(self):
        self.setup.claude_path = lambda: ""
        check = self.setup.claude_check()
        self.assertTrue(check.terminal)
        self.assertIn("install.sh", check.command)

    def test_signing_in_names_the_binary_that_was_actually_found(self):
        """Terminal's PATH is the login shell's, which is usually right --
        but the app already knows where it is, so it says."""
        self.setup.claude_path = lambda: "/opt/homebrew/bin/claude"
        self.setup.claude_auth = lambda: (False, "not signed in")
        self.setup.forget()
        check = self.setup.claude_check()
        self.assertEqual(check.command, "/opt/homebrew/bin/claude auth login")
        self.assertTrue(check.terminal)

    def test_a_step_that_is_already_done_offers_nothing_to_run(self):
        self.setup.claude_path = lambda: "/opt/homebrew/bin/claude"
        self.setup.claude_auth = lambda: (True, "claude.ai, team")
        self.setup.forget()
        self.assertTrue(self.setup.claude_check().ok)

    def test_cloning_device_sw_is_not_fired_off_unattended(self):
        """23,000 commits into a folder someone should choose. It stays a
        command to copy."""
        check = self.setup.device_sw_check({"device_sw_enabled": True,
                                            "device_sw_path": "/nope"})
        self.assertFalse(check.ok)
        self.assertIn("git clone", check.command)
        self.assertFalse(check.terminal)


if __name__ == "__main__":
    unittest.main(verbosity=2)
