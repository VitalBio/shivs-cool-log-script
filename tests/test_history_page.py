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

import json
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


class RenamingARun(unittest.TestCase):
    """The nickname, and only the nickname.

    A run's timestamp, window, device and folder are what it *is* -- the
    folder on disk is named after them. The nickname is what you called it,
    and it is the one part worth changing later, usually because what the run
    turned out to show is not what you went looking for.
    """

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="history-nick-")
        self.real_file = history.HISTORY_FILE
        history.HISTORY_FILE = os.path.join(self.root, ".gl_history.jsonl")
        self.write({"kind": "run", "at": "2026-12-03T09:46:46",
                    "host": "proto-0028", "host_short": "proto-0028",
                    "type": "cherry", "mode": "minutes", "minutes": 10,
                    "nick": "tip_lost", "run_dir": "12-03-26T09-46-46_cherry",
                    "source": "cli"})

    def tearDown(self):
        history.HISTORY_FILE = self.real_file

    def write(self, rec):
        with open(history.HISTORY_FILE, "a") as fh:
            fh.write(json.dumps(rec) + "\n")

    def only(self):
        runs = history.load()
        self.assertEqual(len(runs), 1)
        return runs[0]

    def lines(self):
        with open(history.HISTORY_FILE) as fh:
            return [json.loads(l) for l in fh if l.strip()]

    # -- the rename itself ---------------------------------------------------

    def test_a_rename_shows_up_on_the_run(self):
        history.set_nick("12-03-26T09-46-46_cherry", "gantry_stall")
        self.assertEqual(self.only().nick, "gantry_stall")

    def test_nothing_else_about_the_run_moves(self):
        """The whole promise of this feature."""
        before = self.only()
        keep = (before.at, before.host, before.type, before.minutes,
                before.run_dir, before.mode, before.source)
        history.set_nick(before.run_dir, "gantry_stall")
        after = self.only()
        self.assertEqual((after.at, after.host, after.type, after.minutes,
                          after.run_dir, after.mode, after.source), keep)

    def test_the_last_rename_wins(self):
        for name in ("first", "second", "third"):
            history.set_nick("12-03-26T09-46-46_cherry", name)
        self.assertEqual(self.only().nick, "third")

    def test_a_nickname_can_be_cleared(self):
        """`nicks.get(key) or rec["nick"]` would quietly put the old one back,
        and clearing a label is a rename like any other."""
        history.set_nick("12-03-26T09-46-46_cherry", "")
        self.assertEqual(self.only().nick, "")

    def test_renaming_a_run_leaves_the_others_alone(self):
        self.write({"kind": "run", "at": "2026-12-03T11:02:10",
                    "host": "proto-0030", "type": "cherry", "nick": "other",
                    "run_dir": "12-03-26T11-02-10_cherry"})
        history.set_nick("12-03-26T09-46-46_cherry", "renamed")
        got = {r.run_dir: r.nick for r in history.load()}
        self.assertEqual(got["12-03-26T09-46-46_cherry"], "renamed")
        self.assertEqual(got["12-03-26T11-02-10_cherry"], "other")

    # -- the file ------------------------------------------------------------

    def test_nothing_is_rewritten(self):
        """Two processes append to this file -- this app and `gl` in a
        terminal. Rewriting it to edit one field is how a run recorded while
        we were busy disappears."""
        before = self.lines()
        history.set_nick("12-03-26T09-46-46_cherry", "renamed")
        after = self.lines()
        self.assertEqual(after[:len(before)], before)
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual(after[-1]["kind"], "nick")

    def test_a_run_recorded_after_the_rename_still_wins(self):
        """`gl` re-records a run folder it fetches again. A rename is folded
        in on top of whatever run line is current, so the order on disk does
        not decide the answer."""
        history.set_nick("12-03-26T09-46-46_cherry", "renamed")
        self.write({"kind": "run", "at": "2026-12-03T09:46:46",
                    "host": "proto-0028", "type": "cherry", "nick": "from_cli",
                    "run_dir": "12-03-26T09-46-46_cherry", "minutes": 25})
        run = self.only()
        self.assertEqual(run.nick, "renamed")
        self.assertEqual(run.minutes, 25)      # the rest of the newer line stands

    def test_a_rename_with_no_run_dir_writes_nothing(self):
        before = self.lines()
        history.set_nick("", "renamed")
        self.assertEqual(self.lines(), before)

    # -- what a nickname may be ----------------------------------------------

    def test_it_is_cleaned_the_way_the_fetch_script_cleans_it(self):
        """A nickname typed here can reach a filename: re-downloading a run
        hands its nickname back to the script, which pastes it into every log
        name. The two rules have to be the same rule."""
        self.assertEqual(history.clean_nick("tip lost"), "tip_lost")
        self.assertEqual(history.clean_nick("a/b:c"), "a_b_c")
        self.assertEqual(history.clean_nick("  spaced  "), "spaced")

    def test_the_stored_nickname_is_the_cleaned_one(self):
        back = history.set_nick("12-03-26T09-46-46_cherry", "tip lost again")
        self.assertEqual(back, "tip_lost_again")
        self.assertEqual(self.only().nick, "tip_lost_again")

    def test_a_long_one_is_cut_rather_than_refused(self):
        history.set_nick("12-03-26T09-46-46_cherry", "x" * 200)
        self.assertEqual(len(self.only().nick), history.NICK_MAX)

    def test_one_with_nothing_usable_in_it_comes_back_empty(self):
        """The page checks for this and says so rather than silently
        clearing the label."""
        self.assertEqual(history.clean_nick("!!!"), "")


class TheRenameButton(unittest.TestCase):
    """The page, with the dialog stood in for."""

    def setUp(self):
        from ui.history_page import HistoryPage
        self.root = tempfile.mkdtemp(prefix="history-rename-")
        self.real_root = scripts.LOG_ROOT
        self.real_file = history.HISTORY_FILE
        scripts.LOG_ROOT = self.root
        history.HISTORY_FILE = os.path.join(self.root, ".gl_history.jsonl")

        folder = os.path.join(self.root, "12-03-26T09-46-46_cherry")
        os.makedirs(folder)
        with open(os.path.join(folder, "conductor.txt"), "w") as fh:
            fh.write("a log line\n")
        with open(history.HISTORY_FILE, "w") as fh:
            fh.write(json.dumps({
                "kind": "run", "at": "2026-12-03T09:46:46", "host": "proto-0028",
                "type": "cherry", "minutes": 10, "nick": "tip_lost",
                "run_dir": "12-03-26T09-46-46_cherry"}) + "\n")

        window = self.Window()
        self.page = HistoryPage(window)
        window.page = self.page
        self.page.day = None
        self.page.resize(1100, 700)
        self.page.show()
        self.page.refresh()
        app.processEvents()
        self.page.table.selectRow(0)
        app.processEvents()

    class Window:
        class Idle:
            def running(self):
                return False

        def __init__(self):
            self.jira = self.Idle()
            self.runs = history.load()
            self.page = None            # set once the page exists

        def reload_history(self):
            """What the real main window does: re-read the file, redraw."""
            self.runs = history.load()
            if self.page:
                self.page.refresh()

    def tearDown(self):
        scripts.LOG_ROOT = self.real_root
        history.HISTORY_FILE = self.real_file
        self.page.deleteLater()

    def answer(self, text, ok=True):
        """Stand in for the input dialog."""
        from PyQt5.QtWidgets import QInputDialog
        self.real = QInputDialog.getText
        QInputDialog.getText = staticmethod(lambda *a, **k: (text, ok))
        self.addCleanup(lambda: setattr(QInputDialog, "getText", self.real))

    def nick_now(self):
        return self.page._selected().nick

    def test_renaming_from_the_button_sticks(self):
        self.answer("gantry_stall")
        self.page._rename()
        app.processEvents()
        self.assertEqual(self.nick_now(), "gantry_stall")

    def test_the_row_stays_selected_afterwards(self):
        """Without this the table rebuilds, the row deselects and the detail
        card empties -- which reads as being thrown out of the run rather
        than having relabelled it."""
        self.answer("gantry_stall")
        self.page._rename()
        app.processEvents()
        self.assertIsNotNone(self.page._selected())
        self.assertIn("gantry_stall", self.page.d_title.text())

    def test_cancelling_changes_nothing(self):
        self.answer("gantry_stall", ok=False)
        self.page._rename()
        app.processEvents()
        self.assertEqual(self.nick_now(), "tip_lost")

    def test_the_same_name_writes_nothing(self):
        with open(history.HISTORY_FILE) as fh:
            before = fh.read()
        self.answer("tip_lost")
        self.page._rename()
        app.processEvents()
        with open(history.HISTORY_FILE) as fh:
            self.assertEqual(fh.read(), before)

    def test_a_name_with_nothing_usable_is_refused_not_applied(self):
        """Clearing the label by accident, because you typed something the
        fetch script would have thrown away, is worse than being told."""
        from PyQt5.QtWidgets import QMessageBox
        said = []
        real = QMessageBox.information
        QMessageBox.information = staticmethod(lambda *a, **k: said.append(a))
        self.addCleanup(lambda: setattr(QMessageBox, "information", real))
        self.answer("!!!")
        self.page._rename()
        app.processEvents()
        self.assertTrue(said, "said nothing")
        self.assertEqual(self.nick_now(), "tip_lost")

    def test_clearing_it_on_purpose_works(self):
        self.answer("")
        self.page._rename()
        app.processEvents()
        self.assertEqual(self.nick_now(), "")

    def test_the_button_works_on_a_run_whose_files_are_gone(self):
        """Its row is all that is left of it, which is the case for wanting
        to label it."""
        import shutil as _shutil
        _shutil.rmtree(os.path.join(self.root, "12-03-26T09-46-46_cherry"))
        self.page.refresh()
        app.processEvents()
        self.page.table.selectRow(0)
        app.processEvents()
        self.assertFalse(self.page._selected().exists())
        self.assertTrue(self.page.rename_btn.isEnabled())
        self.answer("gone_but_labelled")
        self.page._rename()
        app.processEvents()
        self.assertEqual(self.nick_now(), "gone_but_labelled")


if __name__ == "__main__":
    unittest.main(verbosity=2)
