"""
The main window: the sidebar, the pages, and the few things they all share —
the history they read from, the status line, Jira uploads, and update checks.
"""


from PyQt5.QtWidgets import (
    QHBoxLayout, QLabel, QMainWindow, QMessageBox, QStackedWidget, QVBoxLayout, QWidget)
from PyQt5.QtCore import QThreadPool, QTimer

from app_info import APP_TITLE, APP_VERSION, INSTALL_CMD
from data import commands, history, scripts
from ui import updates
from ui.commands_page import CommandsPage
from ui.common import Task
from ui.fetch_page import FetchPage
from ui.history_page import HistoryPage
from ui.live_page import LivePage
from ui.runner import ProcRunner
from ui.settings_page import SettingsPage
from ui.widgets import Sidebar


class Toast(QLabel):
    """A short message that floats at the bottom of the window, then goes away."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet("background:#263B52; color:#FFFFFF; border-radius:10px; "
                           "padding:10px 16px; font-size:13px;")
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def show_message(self, text, ms=5000):
        if not text:
            self.hide()
            return
        self.setText(text)
        self.adjustSize()
        p = self.parentWidget()
        self.move(max(12, (p.width() - self.width()) // 2), p.height() - self.height() - 22)
        self.raise_()
        self.show()
        self.timer.start(ms)


class MainWindow(QMainWindow):
    PAGES = ["fetch", "history", "live", "commands", "settings"]

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1320, 880)
        self.setMinimumSize(1080, 700)

        self.runs = []
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._tasks = set()
        self.latest_tag = ""
        self.jira = ProcRunner(self)
        self._jira_pending = None

        commands.ensure_file()
        self._build_ui()
        self.reload_history()
        self.show_page("fetch")

        if not self.runs:
            # First run on a Mac that has been pulling logs for months: pick those up
            # so History isn't empty and pretending nothing ever happened.
            QTimer.singleShot(300, self._first_backfill)
        QTimer.singleShot(1200, lambda: self.check_for_update(manual=False))

        missing = scripts.missing()
        if missing:
            QTimer.singleShot(
                400, lambda: QMessageBox.warning(
                    self, APP_TITLE,
                    "Can't find " + " and ".join(missing) + " in your home folder.\n\n"
                    "This app runs those scripts; it doesn't replace them. Install or update "
                    "them with:\n\n    " + INSTALL_CMD))

    # ── layout ────────────────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self.sidebar = Sidebar()
        self.sidebar.navigate.connect(self.show_page)
        self.sidebar.install_update.connect(self._install_update)
        row.addWidget(self.sidebar)

        self.content = QWidget()
        self.content.setObjectName("content")
        col = QVBoxLayout(self.content)
        col.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        col.addWidget(self.stack)
        row.addWidget(self.content, 1)

        self.pages = {"fetch": FetchPage(self), "history": HistoryPage(self),
                      "live": LivePage(self), "commands": CommandsPage(self),
                      "settings": SettingsPage(self)}
        for key in self.PAGES:
            self.stack.addWidget(self.pages[key])
        self.toast = Toast(self.content)

    def show_page(self, key):
        self.sidebar.select(key)
        self.stack.setCurrentWidget(self.pages[key])
        self.pages[key].refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.toast.isVisible():
            self.toast.show_message(self.toast.text(), self.toast.timer.remainingTime())

    def closeEvent(self, e):
        """Don't leave an ssh running after the window is gone."""
        for page in self.pages.values():
            runner = getattr(page, "runner", None)
            if runner is not None:
                runner.stop()
        self.jira.stop()
        super().closeEvent(e)

    # ── shared state ──────────────────────────────────────────────────────────

    def reload_history(self):
        self.runs = history.load()
        page = self.stack.currentWidget()
        if page is self.pages["history"]:
            page.refresh()

    def _first_backfill(self):
        def work():
            return history.backfill()

        def done(added):
            if added:
                self.reload_history()
                self.pages["fetch"].refresh()
                self.set_busy(False, f"Found {added} earlier run{'s' if added != 1 else ''} "
                                     f"already on this Mac.")

        self._run(work, done)

    def _run(self, fn, on_done):
        task = Task(fn)

        def finished(result):
            self._tasks.discard(task)
            on_done(result)

        def failed(_exc):
            self._tasks.discard(task)

        task.signals.done.connect(finished)
        task.signals.failed.connect(failed)
        self._tasks.add(task)
        self.pool.start(task)

    def set_busy(self, busy, note=""):
        if busy:
            self.sidebar.set_state("Working…", note, "#FFFFFF")
        else:
            self.sidebar.set_state("Ready", "", "#FFFFFF")
            if note:
                self.toast.show_message(note)

    # ── Jira ──────────────────────────────────────────────────────────────────

    def attach_to_jira(self, ticket, run_dir, console, result_label):
        """Hand a run to `glj`, which does the uploading and the size arithmetic."""
        if self.jira.running():
            QMessageBox.information(self, APP_TITLE, "An upload is already running.")
            return
        script = scripts.jira_script()
        if not script:
            return
        self._jira_pending = (ticket, run_dir, console, result_label)
        console.append_text(f"\n$ glj {ticket} {run_dir} --yes\n\n")
        self.set_busy(True, f"Attaching to {ticket}…")

        try:
            self.jira.output.disconnect()
            self.jira.finished.disconnect()
        except TypeError:
            pass
        self.jira.output.connect(console.append_text)
        self.jira.finished.connect(self._jira_finished)
        self.jira.start([script, ticket, run_dir, "--yes"])

    def _jira_finished(self, code, _run_dir):
        pending, self._jira_pending = self._jira_pending, None
        if not pending:
            return
        ticket, run_dir, console, result_label = pending
        if code == 0:
            history.set_ticket(run_dir, ticket)
            self.reload_history()
            msg = f"Attached to {ticket}."
            if result_label is not None:
                result_label.setText(f"{result_label.text()}  ·  {msg}")
            self.set_busy(False, msg)
        else:
            self.set_busy(False, f"Couldn't attach to {ticket} — see the output.")

    # ── updates ───────────────────────────────────────────────────────────────

    def check_for_update(self, manual=False):
        settings = self.pages["settings"]
        if manual:
            settings.set_update_note("Checking…")

        def done(result):
            tag, notes, error = result
            self.latest_tag = tag
            if error:
                settings.set_update_note(error if manual or updates.gh_available()
                                         else "Can't check for updates on this Mac.")
                return
            if updates.is_newer(tag):
                self.sidebar.show_update(tag)
                settings.set_update_note(f"{tag} is available — you have v{APP_VERSION}.")
                if manual:
                    self._offer_update(tag, notes)
            else:
                self.sidebar.show_update("")
                if tag and updates.version_newer(APP_VERSION, tag):
                    # A build from a branch that hasn't been tagged yet.
                    settings.set_update_note(
                        f"This is v{APP_VERSION}; the latest published release is {tag}.")
                else:
                    settings.set_update_note(f"Up to date — {tag or 'v' + APP_VERSION} is the latest.")

        self._run(updates.latest_release, done)

    def _offer_update(self, tag, notes):
        box = QMessageBox(self)
        box.setWindowTitle(APP_TITLE)
        box.setIcon(QMessageBox.Information)
        box.setText(f"{tag} is available.")
        box.setInformativeText("Updating runs the installer, which replaces the app and the "
                               "shell scripts. Anything running now will be stopped.")
        if notes:
            box.setDetailedText(notes)
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText("Show me how")
        if box.exec_() == QMessageBox.Ok:
            self._install_update()

    def _install_update(self):
        """The installer wants a terminal, so hand over the command rather than
        half-running it from here and leaving the app in two states at once."""
        from PyQt5.QtWidgets import QApplication
        QApplication.clipboard().setText(INSTALL_CMD)
        QMessageBox.information(
            self, APP_TITLE,
            "The install command is on your clipboard. Paste it into a Terminal window:\n\n"
            f"    {INSTALL_CMD}\n\n"
            "It updates the shell scripts and this app together.")
