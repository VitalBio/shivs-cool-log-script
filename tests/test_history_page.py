"""
Checks for the History table's double-click.

The bug this exists for: the row did nothing. Everything the detail card
offers was one click away on a button, and the one gesture everybody tries
first -- double-click the run -- was wired to nothing at all.

These drive the real widget rather than calling the handler, because
"connected to the right thing" is the whole of what went wrong. A test that
calls `_open_folder` directly passes just as happily with no connection.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/test_history_page.py
"""

import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PyQt5.QtCore import QPoint, Qt                        # noqa: E402
from PyQt5.QtWidgets import QApplication                   # noqa: E402
from PyQt5.QtTest import QTest                             # noqa: E402

from data import history, scripts                          # noqa: E402
from ui import common                                      # noqa: E402

app = QApplication.instance() or QApplication([])


class TheFinderHelpers(unittest.TestCase):
    """reveal points at a thing; open_folder opens it. Two different jobs."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="history-page-")
        self.opened = []
        self.real_popen = common.subprocess.Popen
        common.subprocess.Popen = lambda argv, *a, **k: self.opened.append(argv)

    def tearDown(self):
        common.subprocess.Popen = self.real_popen

    def test_open_folder_opens_the_folder_itself(self):
        """`open -R` would show the parent with the run selected but shut --
        a second double-click away from the logs you asked for."""
        self.assertTrue(common.open_folder(self.dir))
        self.assertEqual(self.opened, [["open", self.dir]])

    def test_reveal_still_points_at_it(self):
        self.assertTrue(common.reveal(self.dir))
        self.assertEqual(self.opened, [["open", "-R", self.dir]])

    def test_a_folder_that_is_gone_is_refused_not_opened(self):
        self.assertFalse(common.open_folder(os.path.join(self.dir, "nope")))
        self.assertEqual(self.opened, [])

    def test_a_file_is_not_a_folder(self):
        """open_folder is handed run.path(), which is "" when the run has been
        cleaned up. Anything that is not a directory stops here."""
        path = os.path.join(self.dir, "a.txt")
        with open(path, "w") as fh:
            fh.write("x")
        self.assertFalse(common.open_folder(path))
        self.assertEqual(self.opened, [])


class TheDoubleClick(unittest.TestCase):
    """The table itself, with two runs on disk."""

    def setUp(self):
        from ui.history_page import HistoryPage
        self.root = tempfile.mkdtemp(prefix="history-root-")
        self.real_root = scripts.LOG_ROOT
        scripts.LOG_ROOT = self.root
        history.HISTORY_FILE = os.path.join(self.root, ".gl_history.jsonl")

        self.runs = []
        for stamp in ("12-03-26T09-46-46_cherry", "12-03-26T11-02-10_cherry"):
            folder = os.path.join(self.root, stamp)
            os.makedirs(folder)
            with open(os.path.join(folder, "conductor.txt"), "w") as fh:
                fh.write("a log line\n")
            self.runs.append(history.Run({"run_dir": stamp, "host": "proto-0028",
                                          "type": "cherry", "minutes": 10}))

        self.opened = []
        self.real_popen = common.subprocess.Popen
        common.subprocess.Popen = lambda argv, *a, **k: self.opened.append(argv)

        self.page = HistoryPage(self.Window(self.runs))
        self.page.day = None                 # All dates: the fixtures are not today
        self.page.resize(1100, 700)
        self.page.show()
        self.page.refresh()                  # which fills the table
        app.processEvents()

    class Window:
        """All of the main window that HistoryPage reads."""

        class Idle:
            def running(self):
                return False

        def __init__(self, runs):
            self.runs = runs
            self.jira = self.Idle()

    def tearDown(self):
        common.subprocess.Popen = self.real_popen
        scripts.LOG_ROOT = self.real_root
        history.HISTORY_FILE = os.path.join(self.real_root, ".gl_history.jsonl")
        self.page.deleteLater()

    def double_click(self, row, column=0):
        table = self.page.table
        table.scrollToItem(table.item(row, column))
        rect = table.visualItemRect(table.item(row, column))
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                         rect.center())
        QTest.mouseDClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                          rect.center())
        app.processEvents()

    def test_the_table_has_rows_to_click(self):
        self.assertEqual(self.page.table.rowCount(), 2)

    def test_double_clicking_a_run_opens_its_folder(self):
        self.double_click(0)
        self.assertEqual(len(self.opened), 1, f"nothing opened: {self.opened}")
        self.assertEqual(self.opened[0][0], "open")
        self.assertTrue(os.path.isdir(self.opened[0][-1]))
        self.assertIn("conductor.txt", os.listdir(self.opened[0][-1]))

    def test_it_opens_the_row_that_was_clicked(self):
        """Selection happens on the press inside the same gesture, so the
        handler has to read it after rather than before."""
        self.double_click(1)
        first = self.opened[-1][-1]
        self.opened.clear()
        self.double_click(0)
        self.assertNotEqual(self.opened[-1][-1], first)

    def test_a_single_click_only_selects(self):
        """Opening a Finder window on the way past would be worse than doing
        nothing, which is what it did before."""
        table = self.page.table
        rect = table.visualItemRect(table.item(0, 0))
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                         rect.center())
        app.processEvents()
        self.assertEqual(self.opened, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
