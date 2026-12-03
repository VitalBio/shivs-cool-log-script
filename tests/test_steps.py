"""
Checks for the progress-marker reader behind the row of circles.

The lines in REAL_ATTACH and REAL_FETCH are not invented: they were captured
from `glj` and `gl` running with GL_PROGRESS=1. That is the point of this file.
The parser and the scripts are in two different languages in two different
repositories' worth of history, and the only thing keeping them in step is that
these exact bytes still mean what the window thinks they mean. A protocol with
one reader and one writer and no test between them drifts, and the way you find
out is a progress bar that stops moving.

Run:  python3 tests/test_steps.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ui.common import attachment_label, driver_label      # noqa: E402
from ui.steps import StepFeed                             # noqa: E402


class FakeBar:
    """Only the four things StepFeed touches."""

    WAITING, RUNNING, DONE, FAILED = "waiting", "running", "done", "failed"

    def __init__(self):
        self.labels = []
        self.states = []

    def set_steps(self, labels):
        self.labels = list(labels)
        self.states = [self.WAITING] * len(self.labels)

    def set_running(self, index):
        if 0 <= index < len(self.states):
            self.states[index] = self.RUNNING

    def set_result(self, index, ok):
        if 0 <= index < len(self.states):
            self.states[index] = self.DONE if ok else self.FAILED


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


# Captured from glj with GL_PROGRESS=1, attaching a five-file run.
REAL_ATTACH = """\
  Ticket:  PROD-9007  Device Recovery
  Files:   5 attachments, 55 B total
GL_STEP 0 5 proto-0028_cc_driver_log_12-03-26T16-34-35.txt
GL_STEP 1 5 proto-0028_ch_driver_log_12-03-26T16-34-35.txt
GL_STEP 2 5 proto-0028_conductor_log_12-03-26T16-34-35.txt
GL_STEP 3 5 proto-0028_ht_driver_log_12-03-26T16-34-35.txt
GL_STEP 4 5 proto-0028_ia_driver_log_12-03-26T16-34-35.txt
GL_PROGRESS 0 5 proto-0028_cc_driver_log_12-03-26T16-34-35.txt
  attached proto-0028_cc_driver_log_12-03-26T16-34-35.txt
GL_RESULT 0 ok
GL_PROGRESS 1 5 proto-0028_ch_driver_log_12-03-26T16-34-35.txt
GL_RESULT 1 ok
GL_PROGRESS 2 5 proto-0028_conductor_log_12-03-26T16-34-35.txt
GL_RESULT 2 ok
GL_PROGRESS 3 5 proto-0028_ht_driver_log_12-03-26T16-34-35.txt
GL_RESULT 3 failed
GL_PROGRESS 4 5 proto-0028_ia_driver_log_12-03-26T16-34-35.txt
GL_RESULT 4 ok
GL_PROGRESS 5 5 -

  4 of 5 attached. These did not:
"""

# Captured from gl with GL_PROGRESS=1. No GL_STEP: the services are known
# before it starts, so the window draws the circles itself.
REAL_FETCH = """\
Fetching cc-driver-integrated.service from shivthakar@proto-0028
GL_PROGRESS 0 3 cc-driver-integrated.service
GL_RESULT 0 ok
GL_PROGRESS 1 3 conductor-integrated.service
GL_RESULT 1 ok
GL_PROGRESS 2 3 ht-driver-integrated.service
GL_RESULT 2 failed
GL_PROGRESS 3 3 -
"""


def feed_all(feed, text, chunk=None):
    """Push text through, optionally in chunks that cut lines in half."""
    out = []
    if chunk is None:
        out.append(feed.feed(text))
    else:
        for start in range(0, len(text), chunk):
            out.append(feed.feed(text[start:start + chunk]))
    out.append(feed.flush())
    return "".join(out)


class Attaching(unittest.TestCase):

    def setUp(self):
        self.bar, self.label = FakeBar(), FakeLabel()
        self.feed = StepFeed(self.bar, self.label, verb="Attaching",
                             label=attachment_label)
        self.feed.start()

    def test_the_circles_come_from_the_filenames(self):
        feed_all(self.feed, REAL_ATTACH)
        self.assertEqual(self.bar.labels, ["CC", "CH", "CDTR", "HT", "IA"])

    def test_every_outcome_lands_on_the_right_circle(self):
        feed_all(self.feed, REAL_ATTACH)
        self.assertEqual(self.bar.states,
                         ["done", "done", "done", "failed", "done"])

    def test_the_status_line_names_the_file_and_counts(self):
        self.feed.feed("GL_STEP 0 5 proto-0028_cc_driver_log_x.txt\n"
                       "GL_PROGRESS 0 5 proto-0028_cc_driver_log_x.txt\n")
        self.assertEqual(self.label.text, "Attaching CC — 1 of 5")

    def test_the_last_marker_says_it_is_wrapping_up(self):
        feed_all(self.feed, REAL_ATTACH)
        self.assertEqual(self.label.text, "Finishing up…")

    def test_the_script_s_own_words_come_back_and_the_markers_do_not(self):
        plain = feed_all(self.feed, REAL_ATTACH)
        self.assertIn("Ticket:  PROD-9007", plain)
        self.assertIn("4 of 5 attached", plain)
        self.assertNotIn("GL_", plain)

    def test_output_cut_mid_line_is_read_the_same_way(self):
        """QProcess hands over whatever has arrived, which is routinely half a
        line. A marker split across two chunks that silently stopped counting
        would look exactly like a slow upload."""
        for size in (1, 7, 64, 300):
            bar, label = FakeBar(), FakeLabel()
            feed = StepFeed(bar, label, verb="Attaching", label=attachment_label)
            feed.start()
            plain = feed_all(feed, REAL_ATTACH, chunk=size)
            self.assertEqual(bar.labels, ["CC", "CH", "CDTR", "HT", "IA"], size)
            self.assertEqual(bar.states,
                             ["done", "done", "done", "failed", "done"], size)
            self.assertNotIn("GL_", plain, size)

    def test_a_name_the_script_already_announced_is_not_second_guessed(self):
        """GL_STEP is the script saying what its steps are called. Letting a
        later line overwrite that turned CC into whatever the progress line
        happened to carry."""
        self.feed.feed("GL_STEP 0 1 proto-0028_cc_driver_log_t.txt\n"
                       "GL_PROGRESS 0 1 /tmp/lorekeeper-attach-x/0.txt\n")
        self.assertEqual(self.bar.labels, ["CC"])

    def test_a_run_too_big_for_jira_is_one_circle_saying_so(self):
        self.feed.feed("GL_STEP 0 1 proto-0028_12-03-26T16-34-35.tar.gz\n")
        self.assertEqual(self.bar.labels, ["ALL"])


class Fetching(unittest.TestCase):
    """The same reader, driving the same row, for the other script."""

    def test_labels_set_up_front_are_kept(self):
        bar, label = FakeBar(), FakeLabel()
        feed = StepFeed(bar, label, label=driver_label)
        feed.start(["CC", "CDTR", "HT"], "Connecting…")
        self.assertEqual(label.text, "Connecting…")
        feed_all(feed, REAL_FETCH)
        self.assertEqual(bar.labels, ["CC", "CDTR", "HT"])
        self.assertEqual(bar.states, ["done", "done", "failed"])

    def test_a_label_the_caller_guessed_wrong_is_corrected(self):
        """History draws the circles from what a past run pulled. If the device
        type has changed since, the script is the one that is right."""
        bar, label = FakeBar(), FakeLabel()
        feed = StepFeed(bar, label, label=driver_label)
        feed.start(["CC", "CDTR", "IA"])
        feed_all(feed, REAL_FETCH)
        self.assertEqual(bar.labels, ["CC", "CDTR", "HT"])

    def test_the_fetch_verb_is_not_the_attach_verb(self):
        bar, label = FakeBar(), FakeLabel()
        feed = StepFeed(bar, label, label=driver_label)
        feed.start(["CC", "CDTR", "HT"])
        feed.feed("GL_PROGRESS 1 3 conductor-integrated.service\n")
        self.assertEqual(label.text, "Collecting CDTR — 2 of 3")


class Rubbish(unittest.TestCase):
    """A half-written marker must not take the window down with it."""

    def test_malformed_markers_are_ignored_not_raised(self):
        bar, label = FakeBar(), FakeLabel()
        feed = StepFeed(bar, label, label=attachment_label)
        feed.start(["CC"])
        for line in ("GL_PROGRESS\n", "GL_PROGRESS x y z\n", "GL_RESULT\n",
                     "GL_RESULT nine ok\n", "GL_STEP\n", "GL_STEP a b c\n",
                     "GL_PROGRESS 99 1 whatever.txt\n", "GL_RESULT 99 ok\n"):
            feed.feed(line)
        self.assertEqual(bar.states, ["waiting"])

    def test_a_line_that_merely_mentions_a_marker_is_output(self):
        bar, label = FakeBar(), FakeLabel()
        feed = StepFeed(bar, label, label=attachment_label)
        feed.start()
        plain = feed_all(feed, "  warning: GL_PROGRESS is set\n")
        self.assertIn("warning: GL_PROGRESS is set", plain)


class Showing(unittest.TestCase):

    def test_the_row_is_revealed_once_by_the_first_marker(self):
        """An older copy of a script on someone's Mac prints no markers at
        all. A row of circles that appears and never fills in is worse than
        no row, so nothing is shown until one arrives."""
        bar, label = FakeBar(), FakeLabel()
        shown = []
        feed = StepFeed(bar, label, label=attachment_label,
                        on_marker=lambda: shown.append(1))
        feed.start()
        feed_all(feed, "  Ticket:  PROD-9007\n  Files:  5 attachments\n")
        self.assertEqual(shown, [])
        feed_all(feed, REAL_ATTACH)
        self.assertEqual(shown, [1])

    def test_a_second_run_reveals_it_again(self):
        bar, label = FakeBar(), FakeLabel()
        shown = []
        feed = StepFeed(bar, label, label=attachment_label,
                        on_marker=lambda: shown.append(1))
        for _ in range(2):
            feed.start()
            feed_all(feed, REAL_ATTACH)
        self.assertEqual(shown, [1, 1])


class Labels(unittest.TestCase):

    def test_an_attachment_reads_as_the_driver_that_wrote_it(self):
        for name, want in (
                ("proto-0028_cc_driver_log_12-03-26T16-34-35.txt", "CC"),
                ("proto-0028_ch_driver_log_12-03-26T16-34-35.txt", "CH"),
                ("proto-0028_ia_driver_log_12-03-26T16-34-35.txt", "IA"),
                ("proto-0028_ht_driver_log_12-03-26T16-34-35.txt", "HT"),
                ("proto-0028_conductor_log_12-03-26T16-34-35.txt", "CDTR"),
                ("cherry_cdtr-driver-qa-1c_log_11-26-26T10-15-00.txt", "CDTR")):
            self.assertEqual(attachment_label(name), want, name)

    def test_an_archive_is_not_a_driver(self):
        for name in ("proto-0028_12-03-26T16-34-35.tar.gz",
                     "run.tgz", "run.zip", "cc_driver_log.txt.gz"):
            self.assertEqual(attachment_label(name), "ALL", name)

    def test_a_full_path_is_read_the_same_as_a_bare_name(self):
        self.assertEqual(
            attachment_label("/Users/x/LOGS_12_03_26/proto-0028/t/"
                             "proto-0028_cc_driver_log_t.txt"), "CC")

    def test_nothing_raises_on_nothing(self):
        for name in (None, "", "   ", ".", "..", "x"):
            attachment_label(name)


class Tail(unittest.TestCase):
    """What replaced the terminal box in the History panel."""

    def setUp(self):
        from ui.steps import OutputTail
        self.tail = OutputTail()

    def test_it_keeps_the_last_words_of_a_failure(self):
        self.tail.append_text("$ glj PROD-9007 /x --yes\n\n")
        self.tail.append_text("  Ticket:  PROD-9007  Device Recovery\n")
        self.tail.append_text("  4 of 5 attached. These did not:\n"
                              "    a.txt (rejected as too large)\n"
                              "  https://vitalbio.atlassian.net/browse/PROD-9007\n")
        self.assertEqual(self.tail.tail(3),
                         ["4 of 5 attached. These did not:",
                          "a.txt (rejected as too large)",
                          "https://vitalbio.atlassian.net/browse/PROD-9007"])

    def test_the_command_echo_is_not_a_reason(self):
        """It is the line the panel showed before anything went wrong."""
        self.tail.append_text("$ glj PROD-9007 /x --yes\n")
        self.tail.append_text("  PROD-9007 doesn't exist, or your account "
                              "can't see it.\n")
        self.assertEqual(self.tail.tail(3),
                         ["PROD-9007 doesn't exist, or your account can't see it."])

    def test_blank_lines_are_not_kept(self):
        self.tail.append_text("\n\n   \n  real\n\n")
        self.assertEqual(self.tail.lines, ["real"])

    def test_it_does_not_grow_without_bound(self):
        for i in range(500):
            self.tail.append_text(f"line {i}\n")
        self.assertEqual(len(self.tail.lines), self.tail.keep)
        self.assertEqual(self.tail.lines[-1], "line 499")

    def test_clearing_forgets_the_last_run(self):
        self.tail.append_text("something went wrong\n")
        self.tail.clear()
        self.assertEqual(self.tail.tail(), [])

    def test_it_answers_to_what_a_console_is_asked(self):
        for call in ("show", "hide", "flush"):
            getattr(self.tail, call)()


if __name__ == "__main__":
    unittest.main(verbosity=2)
