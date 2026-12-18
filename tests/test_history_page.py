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
from data import ticket as jira                            # noqa: E402
from ui import common                                      # noqa: E402
from ui.common import PILL_ROLE                            # noqa: E402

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


class WhereAKeyPointsTo(unittest.TestCase):
    """Turning a key into a URL. No network, no Jira."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="jira-conf-")
        self.real_conf = jira.CONF_FILE
        jira.CONF_FILE = os.path.join(self.dir, ".gl_jira")
        self.site("vitalbio.atlassian.net")

    def tearDown(self):
        jira.CONF_FILE = self.real_conf

    def site(self, value):
        with open(jira.CONF_FILE, "w") as fh:
            fh.write(f"JIRA_SITE={value}\nJIRA_EMAIL=someone@example.com\n")

    def test_a_key_becomes_a_browse_url(self):
        self.assertEqual(jira.browse_url("V1P-6049"),
                         "https://vitalbio.atlassian.net/browse/V1P-6049")

    def test_a_pasted_link_comes_back_as_the_canonical_one(self):
        """What History stores is whatever was typed when the run was
        attached, which is often a URL with tracking junk on the end."""
        self.assertEqual(
            jira.browse_url("https://vitalbio.atlassian.net/browse/V1P-6049?atlOrigin=xyz"),
            "https://vitalbio.atlassian.net/browse/V1P-6049")

    def test_the_first_of_several_keys_wins(self):
        """One click cannot open two pages."""
        self.assertEqual(jira.browse_url("V1P-6049, V1P-7000"),
                         "https://vitalbio.atlassian.net/browse/V1P-6049")

    def test_a_site_pasted_with_a_scheme_does_not_double_up(self):
        """Typed by hand in Settings. `https://https://...` fails quietly,
        which is the worst way for a link to be wrong."""
        for written in ("https://vitalbio.atlassian.net",
                        "https://vitalbio.atlassian.net/",
                        "http://vitalbio.atlassian.net/jira/software"):
            self.site(written)
            self.assertEqual(jira.browse_url("V1P-6049"),
                             "https://vitalbio.atlassian.net/browse/V1P-6049",
                             written)

    def test_no_site_means_no_link_rather_than_a_broken_one(self):
        self.site("")
        self.assertEqual(jira.browse_url("V1P-6049"), "")

    def test_something_that_is_not_a_key_gets_no_url(self):
        for text in ("", "   ", "no ticket", "—", None):
            self.assertEqual(jira.browse_url(text), "", repr(text))

    def test_linked_keys_links_every_key(self):
        html = jira.linked_keys("V1P-6049, V1P-7000")
        self.assertEqual(html.count("<a href="), 2)
        self.assertIn(">V1P-6049</a>", html)
        self.assertIn(">V1P-7000</a>", html)

    def test_linked_keys_still_shows_a_key_it_cannot_link(self):
        self.site("")
        self.assertEqual(jira.linked_keys("V1P-6049"), "V1P-6049")

    def test_linked_keys_is_empty_when_there_is_no_key(self):
        self.assertEqual(jira.linked_keys(""), "")
        self.assertEqual(jira.linked_keys("none"), "")


class ClickingTheJiraPill(unittest.TestCase):
    """The pill in the table, which is painted rather than built.

    There is no widget under a delegate, so the click has to be caught on the
    viewport and hit-tested by hand. These check it lands on the pill and
    only on the pill: the cell is most of a column wide, and opening a
    browser every time somebody clicked that part of a row to select it
    would be worse than the pill not being clickable at all.
    """

    def setUp(self):
        from ui.history_page import HistoryPage
        self.root = tempfile.mkdtemp(prefix="history-link-")
        self.real_root = scripts.LOG_ROOT
        self.real_file = history.HISTORY_FILE
        self.real_conf = jira.CONF_FILE
        scripts.LOG_ROOT = self.root
        history.HISTORY_FILE = os.path.join(self.root, ".gl_history.jsonl")
        jira.CONF_FILE = os.path.join(self.root, ".gl_jira")
        with open(jira.CONF_FILE, "w") as fh:
            fh.write("JIRA_SITE=vitalbio.atlassian.net\nJIRA_EMAIL=a@b.c\n")

        for stamp, tkt in (("12-03-26T09-46-46_cherry", "V1P-6049"),
                           ("12-03-26T11-02-10_cherry", "")):
            os.makedirs(os.path.join(self.root, stamp))
            with open(os.path.join(self.root, stamp, "conductor.txt"), "w") as fh:
                fh.write("a log line\n")
            with open(history.HISTORY_FILE, "a") as fh:
                fh.write(json.dumps({"kind": "run", "at": "2026-12-03T09:46:46",
                                     "host": "proto-0028", "type": "cherry",
                                     "run_dir": stamp}) + "\n")
                if tkt:
                    fh.write(json.dumps({"kind": "ticket", "run_dir": stamp,
                                         "ticket": tkt}) + "\n")

        self.opened = []
        from PyQt5.QtGui import QDesktopServices
        self.real_open = QDesktopServices.openUrl
        QDesktopServices.openUrl = staticmethod(
            lambda url: self.opened.append(url.toString()))
        self.addCleanup(lambda: setattr(QDesktopServices, "openUrl",
                                        self.real_open))
        self.finder = []
        self.real_popen = common.subprocess.Popen
        common.subprocess.Popen = lambda argv, *a, **k: self.finder.append(argv)

        window = self.Window()
        self.page = HistoryPage(window)
        window.page = self.page
        self.page.day = None
        self.page.resize(1180, 760)
        self.page.show()
        self.page.refresh()
        app.processEvents()

    class Window:
        class Idle:
            def running(self):
                return False

        def __init__(self):
            self.jira = self.Idle()
            self.runs = history.load()
            self.page = None

        def reload_history(self):
            self.runs = history.load()
            if self.page:
                self.page.refresh()

    def tearDown(self):
        common.subprocess.Popen = self.real_popen
        scripts.LOG_ROOT = self.real_root
        history.HISTORY_FILE = self.real_file
        jira.CONF_FILE = self.real_conf
        self.page.deleteLater()

    def row_with_ticket(self):
        from ui.history_page import TICKET
        for row in range(self.page.table.rowCount()):
            if self.page.table.item(row, TICKET).data(PILL_ROLE):
                return row
        self.fail("no row has a ticket")

    def pill_centre(self, row):
        from ui.history_page import TICKET
        from ui.common import PillDelegate
        table = self.page.table
        index = table.model().index(row, TICKET)
        key = table.item(row, TICKET).data(PILL_ROLE)
        return PillDelegate.pill_rect(table.visualRect(index), key,
                                      table.font()).center()

    def click(self, point, dclick=False):
        table = self.page.table
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, point)
        if dclick:
            QTest.mouseDClick(table.viewport(), Qt.LeftButton, Qt.NoModifier,
                              point)
        app.processEvents()

    # -- the click -----------------------------------------------------------

    def test_clicking_the_pill_opens_the_ticket(self):
        self.click(self.pill_centre(self.row_with_ticket()))
        self.assertEqual(self.opened,
                         ["https://vitalbio.atlassian.net/browse/V1P-6049"])

    def test_clicking_past_the_pill_does_not(self):
        """The right-hand end of the ticket cell is empty space, and clicking
        empty space to select a row should not launch a browser."""
        from ui.history_page import TICKET
        row = self.row_with_ticket()
        cell = self.page.table.visualRect(
            self.page.table.model().index(row, TICKET))
        self.click(cell.topRight() + QPoint(-3, cell.height() // 2))
        self.assertEqual(self.opened, [])

    def test_clicking_another_column_does_not(self):
        from ui.history_page import WINDOW
        row = self.row_with_ticket()
        rect = self.page.table.visualRect(
            self.page.table.model().index(row, WINDOW))
        self.click(rect.center())
        self.assertEqual(self.opened, [])

    def test_a_row_with_no_ticket_has_nothing_to_click(self):
        from ui.history_page import TICKET
        table = self.page.table
        row = next(r for r in range(table.rowCount())
                   if not table.item(r, TICKET).data(PILL_ROLE))
        rect = table.visualRect(table.model().index(row, TICKET))
        self.click(rect.center())
        self.assertEqual(self.opened, [])

    def test_the_row_still_selects_when_you_click_the_pill(self):
        """Opening the ticket should not cost you the selection -- you are
        usually about to do something else with that run."""
        row = self.row_with_ticket()
        self.click(self.pill_centre(row))
        self.assertIsNotNone(self.page._selected())

    def test_a_double_click_on_the_pill_opens_it_once_not_twice(self):
        """And does not also open Finder: two clicks on a link are still one
        link, and the folder is not what you were pointing at."""
        self.click(self.pill_centre(self.row_with_ticket()), dclick=True)
        self.assertEqual(len(self.opened), 1, self.opened)
        self.assertEqual(self.finder, [], "opened Finder as well")

    def test_a_double_click_elsewhere_still_opens_finder(self):
        """The feature that was there first."""
        from ui.history_page import WINDOW
        row = self.row_with_ticket()
        rect = self.page.table.visualRect(
            self.page.table.model().index(row, WINDOW))
        self.click(rect.center(), dclick=True)
        self.assertEqual(self.opened, [])
        self.assertEqual(len(self.finder), 1, self.finder)

    def test_no_site_configured_means_the_pill_is_not_a_link(self):
        with open(jira.CONF_FILE, "w") as fh:
            fh.write("JIRA_EMAIL=a@b.c\n")
        self.click(self.pill_centre(self.row_with_ticket()))
        self.assertEqual(self.opened, [])

    # -- the detail card -----------------------------------------------------

    def test_the_detail_card_shows_the_ticket_as_a_link(self):
        self.page.table.selectRow(self.row_with_ticket())
        app.processEvents()
        self.assertTrue(self.page.d_ticket.isVisible())
        self.assertIn('href="https://vitalbio.atlassian.net/browse/V1P-6049"',
                      self.page.d_ticket.text())

    def test_the_detail_card_says_nothing_when_there_is_no_ticket(self):
        """A line saying "no ticket" on every other row is noise."""
        from ui.history_page import TICKET
        table = self.page.table
        row = next(r for r in range(table.rowCount())
                   if not table.item(r, TICKET).data(PILL_ROLE))
        table.selectRow(row)
        app.processEvents()
        self.assertFalse(self.page.d_ticket.isVisible())


class EveryLinkIsActuallyClickable(unittest.TestCase):
    """The failure this whole change is about, in its general form.

    A QLabel renders `<a href=...>` into something blue and underlined
    whether or not it has been told to open it -- openExternalLinks is off
    by default. So a link that does nothing looks exactly like a link that
    works, and the only way to tell is to click it. That is how the Jira
    pill got reported in the first place.

    So: every label this app puts a link into is checked for being able to
    follow one, rather than trusted to have been set up right.
    """

    def labels_that_carry_links(self):
        """(name, widget) for each label that can hold a link."""
        from ui.history_page import HistoryPage
        from ui.analysis_page import AnalysisPage

        class Idle:
            def running(self):
                return False

        class Window:
            def __init__(self):
                self.jira = Idle()
                self.runs = []
                self.toast = None

        found = []
        history_page = EveryLinkIsActuallyClickable._keep(HistoryPage(Window()))
        found.append(("History: the run's ticket", history_page.d_ticket))
        try:
            analysis = EveryLinkIsActuallyClickable._keep(AnalysisPage(Window()))
        except Exception as exc:                       # pragma: no cover
            self.skipTest(f"AnalysisPage would not build: {exc}")
        found.append(("Analysis: the run's ticket", analysis.subject_sub))
        found.append(("Analysis: the posted comment", analysis.note))
        return found

    _alive = []

    @classmethod
    def _keep(cls, widget):
        cls._alive.append(widget)
        return widget

    @classmethod
    def tearDownClass(cls):
        for widget in cls._alive:
            widget.deleteLater()
        cls._alive = []

    def test_each_one_opens_the_links_it_shows(self):
        for name, label in self.labels_that_carry_links():
            with self.subTest(name):
                self.assertTrue(label.openExternalLinks(),
                                f"{name} renders links but never opens them")

    def test_each_one_lets_the_mouse_reach_a_link(self):
        for name, label in self.labels_that_carry_links():
            with self.subTest(name):
                self.assertTrue(
                    int(label.textInteractionFlags()) & int(Qt.LinksAccessibleByMouse),
                    f"{name} shows links the mouse cannot touch")


if __name__ == "__main__":
    unittest.main(verbosity=2)
