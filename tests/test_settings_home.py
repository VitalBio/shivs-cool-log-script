"""
Checks on the "Work from home" switch in Settings.

The switch decides which machine an ssh lands on, so two things have to hold:
the checkbox has to say what the script says -- not what it said when the page
was built, since `gl home on` in a terminal is just as valid a way to change it
-- and flipping it has to go through the script rather than keeping a second
copy of the answer in the window.

The card is also the one place that names the devices with two names and what
each is currently reached as. That is the part worth not breaking silently: a
page that raises while it is drawing takes Settings out entirely, and Settings
is where the switch lives.

Nothing here runs the shell script; scripts.* is stood in for.

Run:  python3 tests/test_settings_home.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication                   # noqa: E402

from data import scripts                                   # noqa: E402
from ui.settings_page import SettingsPage                  # noqa: E402

app = QApplication.instance() or QApplication([])


class StubWindow:
    def __init__(self):
        self.cfg = {}
        self.runs = []
        self.notes = []

    def archive_cap_bytes(self):
        return 10 * 1024 ** 3

    def set_busy(self, busy, note=""):
        self.notes.append(note)

    def auto_update(self):
        return True

    def set_auto_update(self, *a):
        pass

    def check_for_update(self, *a, **k):
        pass


class TheWorkFromHomeSwitch(unittest.TestCase):
    def setUp(self):
        self.real = {name: getattr(scripts, name) for name in
                     ("home_mode", "set_home_mode", "hosts", "ssh_name_for",
                      "ssh_target")}
        self.on = False
        self.set_calls = []
        scripts.home_mode = lambda: self.on
        scripts.set_home_mode = self.set_calls.append
        scripts.hosts = lambda: ["proto-0028", "beast"]
        scripts.ssh_name_for = lambda h: ("proto-0028-3725-007"
                                          if h == "proto-0028" else "")
        scripts.ssh_target = lambda h: f"shivthakar@{h}"
        self.page = SettingsPage(StubWindow())

    def tearDown(self):
        for name, fn in self.real.items():
            setattr(scripts, name, fn)
        self.page.deleteLater()

    def test_the_page_draws_with_the_card_on_it(self):
        self.page.refresh()
        self.assertIsNotNone(self.page.home)

    def test_the_box_follows_the_script_not_the_window(self):
        # `gl home on` in a terminal is a valid way to change this.
        self.page.refresh()
        self.assertFalse(self.page.home.isChecked())
        self.on = True
        self.page.refresh()
        self.assertTrue(self.page.home.isChecked())

    def test_refreshing_does_not_write_the_setting_back(self):
        self.on = True
        self.page.refresh()
        self.assertEqual(self.set_calls, [])

    def test_ticking_it_goes_through_the_script(self):
        self.page.refresh()
        self.page.home.setChecked(True)
        self.assertEqual(self.set_calls, [True])

    def test_only_devices_with_a_second_name_are_named(self):
        self.page.refresh()
        note = self.page.home_note.text()
        self.assertIn("proto-0028", note)
        self.assertNotIn("beast", note)

    def test_it_says_what_each_is_reached_as_while_off(self):
        self.page.refresh()
        self.assertIn("proto-0028", self.page.home_note.text())

    def test_no_device_with_a_second_name_is_said_plainly(self):
        scripts.ssh_name_for = lambda h: ""
        self.page.refresh()
        self.assertIn("ssh_name_for", self.page.home_note.text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
