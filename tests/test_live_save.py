"""
Checks for "Save session" on the Live page.

The thing worth pinning here is WHAT gets saved. The obvious implementation of
"save these logs" is to write out the pane, and it is wrong: the Console keeps
its last MAX_BLOCKS lines and drops the rest, and the filter box discards every
line it hides without keeping a copy. A save built that way looks right in a
demo -- you watch it, you save it, the file has what you saw -- and loses an
hour of journal the first time someone leaves it running over lunch or types
something into the filter. You find out when you go looking for the one line
you needed.

So these tests check that the save is a fetch of the window the session
covered: the right window, from the right device, for every service rather
than only the one the pane shows. Several of them would pass against a pane
dump too; the ones that would not are the point of the file.

Run:  python3 tests/test_live_save.py
"""

import os
import sys
import unittest
from datetime import datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PyQt5.QtWidgets import QApplication                  # noqa: E402

import data.scripts as scripts                            # noqa: E402
from data import config, history                          # noqa: E402
from ui.live_page import LivePage                         # noqa: E402

APP = QApplication.instance() or QApplication([])


class FakeRun:
    run_dir = "LOGS_proto-0028_2026-12-21"

    def path(self):
        return "/tmp/" + self.run_dir

    def files(self):
        return ["conductor.log", "cartridge.log", "optics.log"]

    def size(self):
        return 4096


class FakeWindow:
    def __init__(self):
        self.cfg = config.load()
        self.runs = [FakeRun()]
        self.busy = []

    def set_busy(self, busy, note=""):
        self.busy.append((busy, note))

    def reload_history(self):
        self.reloaded = True


class Harness(unittest.TestCase):
    """A page whose two process runners record instead of running."""

    HOST = "proto-0028"

    def setUp(self):
        self.page = LivePage(FakeWindow())
        self.started = []
        self.page.saver.start = lambda argv, **kw: self.started.append((argv, kw))
        self.page.saver.running = lambda: False
        self.page.runner.start = lambda argv, **kw: None
        self.page.runner.running = lambda: self._following
        self._following = False
        self.page.host.clear()
        self.page.host.addItem(self.HOST, self.HOST)
        self._real_type = scripts.default_type_for
        scripts.default_type_for = lambda host: "mb6"

    def tearDown(self):
        scripts.default_type_for = self._real_type

    def follow(self, minutes_ago=30.0):
        """Pretend a session started `minutes_ago` and is still running."""
        self._following = False
        self.page.toggle()
        self._following = True
        self.page._started = datetime.now() - timedelta(minutes=minutes_ago)
        self.page._session_type = "mb6"
        self.page._update_save()

    def saved_argv(self):
        self.page.save_session()
        self.assertTrue(self.started, "nothing was handed to the fetch script")
        return self.started[-1][0]


class WhetherYouCanSaveAtAll(Harness):

    def test_not_before_anything_has_been_followed(self):
        """There is no window yet, so the button would save an empty one."""
        self.assertFalse(self.page.save_btn.isEnabled())

    def test_once_a_session_starts(self):
        self.follow()
        self.assertTrue(self.page.save_btn.isEnabled())

    def test_the_button_says_how_much_it_will_grab(self):
        self.follow(minutes_ago=42.0)
        self.assertIn("42 min", self.page.save_btn.text())

    def test_a_long_session_is_described_in_hours(self):
        """"1437 min" is true and useless, and overnight is exactly when you
        want to read the length before fetching it."""
        self.follow(minutes_ago=1437.0)
        self.assertIn("23h 57m", self.page.save_btn.text())
        self.follow(minutes_ago=180.0)
        self.assertIn("3h", self.page.save_btn.text())
        self.assertNotIn("min", self.page.save_btn.text())

    def test_still_savable_after_you_stop(self):
        """The session is over, not gone. Stopping is usually when you decide
        the thing you just watched was worth keeping."""
        self.follow()
        self.page._finished(0, "")
        self.assertTrue(self.page.save_btn.isEnabled())


class WhichWindowItSaves(Harness):

    def test_it_asks_for_a_range_and_not_a_duration(self):
        """`gl host type <since> <until>`. A minutes count would mean "the
        last N minutes", which drifts away from the session the moment you
        stop watching."""
        self.follow()
        argv = self.saved_argv()
        self.assertEqual(len(argv), 5, argv)
        datetime.strptime(argv[3], history.ABS_FMT)
        datetime.strptime(argv[4], history.ABS_FMT)

    def test_it_starts_when_the_session_started(self):
        self.follow(minutes_ago=30.0)
        since = datetime.strptime(self.saved_argv()[3], history.ABS_FMT)
        drift = abs((datetime.now() - since).total_seconds() - 30 * 60)
        self.assertLess(drift, 90, "the window doesn't begin where Start did")

    def test_a_running_session_ends_now(self):
        self.follow(minutes_ago=5.0)
        until = datetime.strptime(self.saved_argv()[4], history.ABS_FMT)
        self.assertLess(abs((datetime.now() - until).total_seconds()), 90)

    def test_a_stopped_session_ends_when_it_stopped(self):
        """Not "now". Stop, go to lunch, come back and save, and you should
        get the session -- not the session plus the lunch."""
        self.follow(minutes_ago=10.0)
        self.page._finished(0, "")
        self.page._ended = datetime.now() - timedelta(minutes=55)
        until = datetime.strptime(self.saved_argv()[4], history.ABS_FMT)
        drift = abs((datetime.now() - until).total_seconds() - 55 * 60)
        self.assertLess(drift, 90, "the window ran on past the session")


class WhatItSaves(Harness):

    def test_it_saves_every_service_not_just_the_one_on_screen(self):
        """The pane is conductor's journal alone. The window covers whatever
        else the device was doing, and that is usually why you are looking."""
        self.follow()
        self.assertIn("mb6", self.saved_argv())

    def test_the_filter_box_does_not_narrow_what_is_saved(self):
        """The filter hides lines from the pane and keeps no copy of them.
        Saving only what survived it would be the sharpest version of the
        bug this whole feature exists to avoid."""
        self.follow()
        self.page.filter.setText("cartridge")
        argv = self.saved_argv()
        self.assertNotIn("cartridge", argv[3:], "the filter leaked into the window")
        self.assertEqual(len(argv), 5)

    def test_it_saves_the_device_it_followed(self):
        """Browsing the picker mid-session changes what Start would follow
        next, not what this session was."""
        self.follow()
        self.page.host.addItem("proto-0099", "proto-0099")
        self.page.host.setCurrentIndex(1)
        self.assertIn(self.HOST, self.saved_argv())
        self.assertNotIn("proto-0099", self.saved_argv())


class WhatItTellsYouAfterwards(Harness):

    def test_a_saved_run_is_reported_with_somewhere_to_open_it(self):
        self.follow()
        self.page._saved(0, FakeRun.run_dir)
        self.assertIn(FakeRun.run_dir, self.page.saved.text())
        self.assertIn("3 file(s)", self.page.saved.text())
        self.assertFalse(self.page.reveal_btn.isHidden())

    def test_a_failure_says_so_and_offers_nothing_to_open(self):
        self.follow()
        self.page._saved(1, "")
        self.assertIn("didn't save", self.page.saved.text())
        self.assertTrue(self.page.reveal_btn.isHidden())

    def test_being_stopped_is_not_reported_as_a_failure(self):
        self.follow()
        self.page._saved(-1, "")
        self.assertIn("Stopped", self.page.saved.text())


class WhatItDoesNotDisturb(Harness):

    def test_saving_leaves_the_follow_running(self):
        """You asked to keep what you are watching, not to stop watching it."""
        self.follow()
        self.page.save_session()
        self.assertTrue(self.page.runner.running())

    def test_starting_again_begins_a_new_window(self):
        self.follow(minutes_ago=90.0)
        old = self.page._started
        self._following = False
        self.page.toggle()
        self.assertGreater(self.page._started, old)
        self.assertIsNone(self.page._ended)


if __name__ == "__main__":
    unittest.main(verbosity=2)
