"""
The main window: the sidebar, the pages, and the few things they all share —
the history they read from, the status line, Jira uploads, and update checks.
"""

import os
import time

from PyQt5.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QStackedWidget, QVBoxLayout, QWidget)
from PyQt5.QtCore import QByteArray, QThreadPool, QTimer

from app_info import APP_TITLE, APP_VERSION, INSTALL_CMD
from data import archive, commands, config, history, scripts
from ui import updates as ota
from ui.commands_page import CommandsPage
from ui.common import Task, human_size
from ui.fetch_page import FetchPage
from ui.analysis_page import AnalysisPage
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
    PAGES = ["fetch", "history", "analysis", "live", "commands", "settings"]

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1320, 880)
        self.setMinimumSize(1080, 700)

        self.runs = []
        self.cfg = config.load()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.net_pool = QThreadPool(self)          # update checks, off the history queue
        self._tasks = set()
        self.jira = ProcRunner(self)
        self._jira_pending = None

        # Update state: what the last check found, what has been downloaded and is
        # waiting, and whether a pop-up is on screen or snoozed.
        self.latest_tag, self.latest_notes, self.latest_asset = "", "", ""
        self._staged = None                        # (tag, unpacked .app, notes)
        self._asking = False
        self._updating = False
        self._snooze_until = 0.0
        self._compacting = False
        self._closing = False

        commands.tidy_stale_local()
        # Ask the scripts everything once, off the UI thread. Without this the
        # first switch to Fetch, Live or Commands pays ~200ms of subprocess time.
        self._run(scripts.warm, lambda _: None, pool=self.net_pool)
        self._build_ui()
        self.reload_history()
        ota.tidy_after_update()                    # clear up after an interrupted swap
        self._resume_after_update()

        if not self.runs:
            # First run on a Mac that has been pulling logs for months: pick those up
            # so History isn't empty and pretending nothing ever happened.
            QTimer.singleShot(300, self._first_backfill)

        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(lambda: self.check_for_update(manual=False))
        self.update_timer.start(3600 * 1000)       # hourly, like the other two apps
        self.ota_timer = QTimer(self)              # re-ask after "Ask me later"
        self.ota_timer.timeout.connect(self._offer_update)
        self.ota_timer.start(5 * 60 * 1000)
        QTimer.singleShot(1200, lambda: self.check_for_update(manual=False))
        QTimer.singleShot(700, self._sync_scripts)
        QTimer.singleShot(2500, self._compact_archive)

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
        self.sidebar.install_update.connect(lambda: self._offer_update(force=True))
        row.addWidget(self.sidebar)

        self.content = QWidget()
        self.content.setObjectName("content")
        col = QVBoxLayout(self.content)
        col.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        col.addWidget(self.stack)
        row.addWidget(self.content, 1)

        self.pages = {"fetch": FetchPage(self), "history": HistoryPage(self),
                      "analysis": AnalysisPage(self), "live": LivePage(self),
                      "commands": CommandsPage(self), "settings": SettingsPage(self)}
        for key in self.PAGES:
            self.stack.addWidget(self.pages[key])
        self.toast = Toast(self.content)

    def current_page(self):
        current = self.stack.currentWidget()
        for key, page in self.pages.items():
            if page is current:
                return key
        return "fetch"

    def show_page(self, key):
        # The page goes up first and fills itself in after, so a slow refresh
        # can't hold the switch itself.
        self.sidebar.select(key)
        self.stack.setCurrentWidget(self.pages[key])
        self.pages[key].refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.toast.isVisible():
            self.toast.show_message(self.toast.text(), self.toast.timer.remainingTime())

    def closeEvent(self, e):
        """Don't leave an ssh running after the window is gone.

        Every ProcRunner a page owns, not just one called `runner`: the Live
        page has a second for saving a session, and a page that grows a third
        shouldn't have to remember to come back here and say so.
        """
        self._closing = True      # a compaction in flight stops between runs
        for page in self.pages.values():
            for owned in vars(page).values():
                if isinstance(owned, ProcRunner):
                    owned.stop()
        self.jira.stop()
        super().closeEvent(e)

    # ── shared state ──────────────────────────────────────────────────────────

    def reload_history(self):
        scripts.invalidate()        # a new run reorders the device list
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

    def _run(self, fn, on_done, on_error=None, pool=None):
        task = Task(fn)

        def finished(result):
            self._tasks.discard(task)
            on_done(result)

        def failed(exc):
            self._tasks.discard(task)
            if on_error:
                on_error(exc)

        task.signals.done.connect(finished)
        task.signals.failed.connect(failed)
        self._tasks.add(task)
        (pool or self.pool).start(task)

    def set_busy(self, busy, note=""):
        # Work-from-home changes which machine an ssh lands on, so it is worth
        # seeing without opening Settings to look for it.
        mode = "home names" if scripts.home_mode() else ""
        if busy:
            self.sidebar.set_state("Working…", note or mode, "#FFFFFF")
        else:
            self.sidebar.set_state("Ready", mode, "#FFFFFF")
            if note:
                self.toast.show_message(note)

    # ── analysis ──────────────────────────────────────────────────────────────

    def analyze_run(self, run, start=True):
        """Open the Analysis page on a run. Called from History and from the
        button beside Open folder after a fetch."""
        page = self.pages["analysis"]
        self.show_page("analysis")
        page.set_run(run, start=start)

    # ── Jira ──────────────────────────────────────────────────────────────────

    def attach_to_jira(self, ticket, run_dir, console, result_label, path=None,
                       temp_root="", feed=None, on_done=None):
        """Hand a run to `glj`, which does the uploading and the size arithmetic.

        `path` is what glj is given, when that differs from the run itself — the
        folder's real location once it has been archived, or a temp copy of a
        compressed run. `run_dir` is still what the ticket is recorded against,
        so History credits the real run. `temp_root`, when set, is a folder this
        made only for the upload and must delete afterwards; it is never a path
        holding the only copy of anything.

        `feed` is a StepFeed, when the page that asked has a row of circles to
        move. The uploader only prints the markers it needs, so a page without
        one costs nothing. `on_done` is handed the exit code afterwards, for a
        page that says in its own words when something didn't work.
        """
        if self.jira.running():
            QMessageBox.information(self, APP_TITLE, "An upload is already running.")
            return
        script = scripts.jira_script()
        if not script:
            return
        target = path or run_dir
        self._jira_pending = (ticket, run_dir, console, result_label, temp_root,
                              feed, on_done)
        console.append_text(f"\n$ glj {ticket} {target} --yes\n\n")
        self.set_busy(True, f"Attaching to {ticket}…")

        try:
            self.jira.output.disconnect()
            self.jira.finished.disconnect()
        except TypeError:
            pass
        sink = console.append_text
        if feed is not None:
            # Empty, and stays empty until glj has worked out whether this run
            # goes up as five attachments or one archive. Inventing circles now
            # would mean redrawing them a moment later.
            feed.start(note="Checking the ticket…")

            def sink(text, _feed=feed, _console=console):
                plain = _feed.feed(text)
                if plain:
                    _console.append_text(plain)
        self.jira.output.connect(sink)
        self.jira.finished.connect(self._jira_finished)
        # Only ask for the markers when something is going to read them.
        # Unasked for, they would land in the console as the raw lines they
        # are, which is worse than the plain output they replace.
        self.jira.start([script, ticket, target, "--yes"],
                        env_extra={"GL_PROGRESS": "1"} if feed is not None else None)

    def _jira_finished(self, code, _run_dir):
        pending, self._jira_pending = self._jira_pending, None
        if not pending:
            return
        ticket, run_dir, console, result_label, temp_root, feed, on_done = pending
        if feed is not None:
            rest = feed.flush()
            if rest:
                console.append_text(rest + "\n")
            feed.done()
        console.flush()
        if temp_root:
            # The unpacked copy was only ever for the upload.
            import shutil
            shutil.rmtree(temp_root, ignore_errors=True)
        if code == 0:
            # The uploader records the attach itself, with the key normalised
            # and only for folders that are really runs. Writing it here as
            # well put the same attach on file twice in two spellings, which
            # History then joined with a comma. The scripts are the engine;
            # this is one of the places that stopped being true.
            self.reload_history()
            msg = f"Attached to {ticket}."
            if result_label is not None:
                result_label.setText(f"{result_label.text()}  ·  {msg}")
            self.set_busy(False, msg)
        else:
            self.set_busy(False, f"Couldn't attach to {ticket}.")
        if on_done is not None:
            on_done(code)

    # ── updates ───────────────────────────────────────────────────────────────
    #
    # The same shape as Test Tracker and Qave Inventory: check on launch and
    # hourly, download in the background, then ask. Nothing is ever installed
    # without someone pressing the button.

    def auto_update(self):
        return bool(self.cfg.get("auto_update", True))

    def set_auto_update(self, on):
        self.cfg["auto_update"] = bool(on)
        config.save(self.cfg)
        if on:
            self.check_for_update(manual=False)

    def check_for_update(self, manual=False):
        settings = self.pages["settings"]
        if manual:
            settings.set_update_note("Checking…")
        elif not self.auto_update():
            return

        def done(result):
            tag, notes, asset, error = result
            self.latest_tag, self.latest_notes, self.latest_asset = tag, notes, asset
            if error:
                settings.set_update_note(error)
                if manual:
                    QMessageBox.information(self, APP_TITLE, error)
                return
            if not ota.is_newer(tag):
                self.sidebar.show_update("")
                if tag and ota.version_newer(APP_VERSION, tag):
                    # A build from a branch that hasn't been tagged yet.
                    settings.set_update_note(
                        f"This is v{APP_VERSION}; the latest published release is {tag}.")
                else:
                    settings.set_update_note(
                        f"Up to date — {tag or 'v' + APP_VERSION} is the latest.")
                return

            self.sidebar.show_update(tag)
            settings.set_update_note(f"{tag} is available — you have v{APP_VERSION}.")
            if not ota.can_update_itself():
                # Run from source, or installed where this user can't write.
                if manual:
                    self._install_update()
                return
            self._download(tag, asset, manual)

        self._run(ota.latest_release, done, pool=self.net_pool)

    def _download(self, tag, asset, manual):
        """Fetch the new version in the background, then offer it."""
        if self._staged and self._staged[0] == tag:
            self._offer_update(force=manual)
            return
        settings = self.pages["settings"]
        settings.set_update_note(f"Downloading {tag}…")

        def done(app_path):
            self._staged = (tag, app_path, self.latest_notes)
            settings.set_update_note(f"{tag} is downloaded and ready to install.")
            self._offer_update(force=manual)

        def failed(exc):
            settings.set_update_note(f"Couldn't download {tag}: {exc}")
            if manual:
                QMessageBox.warning(self, APP_TITLE,
                                    f"Couldn't download {tag}.\n\n{exc}")
                self._install_update()

        self._run(lambda: ota.download_update(tag, asset), done, on_error=failed,
                  pool=self.net_pool)

    def _busy_elsewhere(self):
        """Is this a bad moment to put a dialog on screen?"""
        if QApplication.activeModalWidget() is not None:
            return True
        for page in self.pages.values():
            runner = getattr(page, "runner", None)
            if runner is not None and runner.running():
                return True
        return self.jira.running()

    def _offer_update(self, force=False):
        """Show the pop-up, unless now is a bad moment or they asked to be left alone."""
        if self._asking or self._updating:
            return
        if not self._staged:
            if force:                       # the ⬆ button with nothing downloaded yet
                self.check_for_update(manual=True)
            return
        if not force:
            if not self.auto_update():
                return
            if time.time() < self._snooze_until or self._busy_elsewhere():
                return

        tag, _, notes = self._staged
        self._asking = True
        try:
            answer = ota.UpdateOfferDialog(self, tag, notes).exec_()
        finally:
            self._asking = False
        if answer == QDialog.Accepted:
            self._apply_staged()
        else:
            self._snooze_until = time.time() + ota.LATER_HOURS * 3600
            self.set_busy(False, f"{tag} will be offered again in {ota.LATER_HOURS} hours — "
                                 f"the ⬆ button installs it sooner.")

    def _apply_staged(self):
        """Remember where we are, start the swap, and quit so it can happen."""
        if not self._staged or self._updating:
            return
        self._updating = True
        tag, new_app, _ = self._staged
        for page in self.pages.values():            # don't leave an ssh behind
            runner = getattr(page, "runner", None)
            if runner is not None:
                runner.stop()
        self.jira.stop()
        self.cfg["resume"] = {"geometry": bytes(self.saveGeometry().toBase64()).decode(),
                              "page": self.current_page(),
                              "from": APP_VERSION}
        config.save(self.cfg)
        ota.apply_update(new_app, relaunch=True)
        self.set_busy(True, f"Updating to {tag}… it reopens by itself.")
        QTimer.singleShot(300, QApplication.quit)

    def _resume_after_update(self):
        """After an update, reopen at the same size, place and page."""
        resume = self.cfg.pop("resume", None)
        if not resume:
            self.show_page("fetch")
            return
        config.save(self.cfg)
        if resume.get("geometry"):
            self.restoreGeometry(QByteArray.fromBase64(resume["geometry"].encode()))
        self.show_page(resume["page"] if resume.get("page") in self.pages else "fetch")
        came_from = resume.get("from")
        if came_from and came_from != APP_VERSION:
            QTimer.singleShot(400, lambda: self.set_busy(
                False, f"Updated from v{came_from} to v{APP_VERSION}."))

    def _install_update(self):
        """For a copy that can't replace itself — run from source, or sitting in a
        folder this user can't write to. Hand over the command rather than half-doing it."""
        QApplication.clipboard().setText(INSTALL_CMD)
        QMessageBox.information(
            self, APP_TITLE,
            "This copy can't replace itself, so the install command is on your "
            "clipboard instead. Paste it into a Terminal window:\n\n"
            f"    {INSTALL_CMD}\n\n"
            "It updates the shell scripts and this app together.")

    # ── the shell scripts underneath ──────────────────────────────────────────

    # ── keeping the archive down ──────────────────────────────────────────────

    def archive_cap_bytes(self):
        return int(self.cfg.get("archive_cap_gb", archive.DEFAULT_CAP_GB)) * (1 << 30)

    def _compact_archive(self, manual=False):
        """Gzip the oldest archived runs until OLD_LOGS fits under the cap.

        Off the UI thread and started a couple of seconds in, so a window that
        opens on a 17GB archive is usable while it works. Nothing is deleted and
        nothing moves: a compressed run is the same folder with smaller files in
        it, so History and Finder are unaffected.
        """
        if self._compacting or (not manual and not self.cfg.get("auto_compact", True)):
            return
        cap = self.archive_cap_bytes()
        targets = archive.plan(cap)
        if not targets:
            if manual:
                self.set_busy(False, "Nothing to compress — the archive is already "
                                     "under the limit.")
            return

        self._compacting = True
        self.set_busy(True, f"Compressing {len(targets)} archived run"
                            f"{'s' if len(targets) != 1 else ''}…")

        def work():
            return archive.compact(cap, should_stop=lambda: self._closing)

        def done(result):
            self._compacting = False
            self.pages["settings"].refresh()
            self._warm_coverage()
            if not result["files"]:
                self.set_busy(False, "")
                return
            saved = human_size(result["saved"])
            self.set_busy(False, f"Compressed {result['runs']} archived run"
                                 f"{'s' if result['runs'] != 1 else ''}, freeing {saved}. "
                                 f"They are still in History and still re-downloadable.")

        def failed(exc):
            self._compacting = False
            self.set_busy(False, f"Couldn't compress the archive: {exc}")

        self._run(work, done, on_error=failed, pool=self.net_pool)

    def _warm_coverage(self):
        """Read each newly compressed run's span once, here, rather than making
        someone wait for it the first time they click the row."""
        runs = list(self.runs)

        def work():
            return history.warm_coverage(runs, should_stop=lambda: self._closing)

        def done(count):
            if count:
                self.reload_history()

        self._run(work, done, on_error=lambda _e: None, pool=self.net_pool)

    def _sync_scripts(self):
        """Bring the scripts in the home folder up to the ones this app carries.

        No prompt. The window and the scripts are one thing released together,
        and a gap between them doesn't look like a gap -- it looks like History
        quietly not filling up. Asking put that choice in front of someone who
        had no way to judge it.

        What makes this safe to do unasked is that it almost never fires: a copy
        is only replaced when the script itself differs, ignoring the version
        line and the lab account name, which are meant to differ. The account
        name is carried across and the old copy is kept alongside.
        """
        if self._updating:
            return
        error = ""
        updated = []
        if scripts.stale():
            updated, error = scripts.refresh_from_bundle()
        # Whatever is left differs only in its version line, which is a comment.
        # Bringing it into step keeps "is my gl the one this app expects?"
        # answerable by looking, which a full replacement isn't worth.
        renumbered = scripts.sync_version_lines()
        if error:
            self.set_busy(False, error)
            return
        if not updated and not renumbered:
            return
        scripts.invalidate()
        self.show_page(self.current_page())      # re-read hosts, types, defaults
        if updated:
            names = ", ".join(n.replace("shivs_", "").replace(".sh", "") for n in updated)
            self.set_busy(False, f"Updated {names} to match this app — open a new "
                                 f"terminal for gl and glm to pick it up.")
