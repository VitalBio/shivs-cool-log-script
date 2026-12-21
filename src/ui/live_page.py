"""
The Live page: conductor's journal as it happens.

This is `gl <host>` and nothing else — the same follow the command line does,
with a Stop button instead of Ctrl-C. What streams through here is not saved.

"Save session" saves it anyway, by fetching rather than by transcribing. See
save_session: what this pane shows is routinely less than what happened, so
writing the pane out would be a save that quietly loses lines.

"Open in Terminal" hands the same command to Terminal.app and stops the one in
here. A real terminal has things this pane doesn't: scrollback you keep, find,
copy-paste the way you expect, and Ctrl-C.
"""

import os
import shlex
import subprocess
import sys
from datetime import datetime

from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt, QThreadPool

from app_info import APP_TITLE
from data import config, history, scripts
from ui.common import (Card, Task, host_label, human_size, mono, reveal,
                       small)
from ui.runner import ProcRunner
from ui.theme import MUTED, SUBTLE
from ui.widgets import Console, PageHeader


class LivePage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("page")
        self.runner = ProcRunner(self)
        self.runner.output.connect(self._on_output)
        self.runner.finished.connect(self._finished)
        self._partial = ""          # output can arrive mid-line; hold the tail back

        # Saving is a second process, not this one: a fetch of the window the
        # session covered. It runs while the follow keeps going.
        self.saver = ProcRunner(self)
        self.saver.finished.connect(self._saved)
        self._started = None        # when the current or last session began
        self._ended = None          # and when it stopped; None while it runs
        self._session_host = ""     # the device it is following, held across
        self._session_type = ""     # a change of the picker mid-session
        self._saved_path = ""
        self._tasks = set()         # Task sets autoDelete(False): hold the ref

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(16)
        self.header = PageHeader("Live")
        root.addWidget(self.header)

        bar = Card(margins=(18, 14, 18, 14))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(small("DEVICE", SUBTLE, 11))
        self.host = QComboBox()
        self.host.setMinimumWidth(200)
        self.host.currentIndexChanged.connect(self._preview)
        row.addWidget(self.host)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Only show lines containing…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter_changed)
        row.addWidget(self.filter, 1)
        self.terminal_btn = QPushButton("Open in Terminal")
        self.terminal_btn.setToolTip("Follow this device in Terminal.app instead, "
                                     "where Ctrl-C and scrollback work as usual.")
        self.terminal_btn.clicked.connect(self.open_in_terminal)
        row.addWidget(self.terminal_btn)
        self.save_btn = QPushButton("Save session")
        self.save_btn.setToolTip(
            "Fetch everything this device logged while you were watching, "
            "and keep it with your other runs.")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self.save_session)
        row.addWidget(self.save_btn)
        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setMinimumWidth(100)
        self.start_btn.clicked.connect(self.toggle)
        row.addWidget(self.start_btn)
        bar.body.addLayout(row)

        under = QHBoxLayout()
        under.setSpacing(12)
        self.preview = mono("", MUTED, 12)
        under.addWidget(self.preview, 1)
        self.wrap = QCheckBox("Wrap long lines")
        self.wrap.setChecked(True)
        self.wrap.toggled.connect(self._set_wrap)
        under.addWidget(self.wrap)
        bar.body.addLayout(under)

        saved_row = QHBoxLayout()
        saved_row.setSpacing(10)
        self.saved = small("", MUTED, 12)
        saved_row.addWidget(self.saved, 1)
        self.reveal_btn = QPushButton("Show in Finder")
        self.reveal_btn.hide()
        self.reveal_btn.clicked.connect(lambda: reveal(self._saved_path))
        saved_row.addWidget(self.reveal_btn)
        bar.body.addLayout(saved_row)
        root.addWidget(bar)

        card = Card("conductor-integrated.service",
                    "Streaming straight from the device. Nothing here is written to disk.")
        self.console = Console("Press Start to follow the journal.", wrap=True)
        card.body.addWidget(self.console, 1)
        root.addWidget(card, 1)

    # ── setup ─────────────────────────────────────────────────────────────────

    def refresh(self):
        wanted = self.host.currentData()
        self.host.blockSignals(True)
        self.host.clear()
        for h in scripts.hosts():
            self.host.addItem(host_label(h), h)
        if wanted:
            idx = self.host.findData(wanted)
            if idx >= 0:
                self.host.setCurrentIndex(idx)
        self.host.blockSignals(False)
        self.wrap.setChecked(bool(self.win.cfg.get("live_wrap", True)))
        self._preview()

    def _preview(self):
        host = self.host.currentData()
        self.preview.setText(f"$ gl {host}" if host else "")

    def _set_wrap(self, on):
        self.console.set_wrap(on)
        self.win.cfg["live_wrap"] = bool(on)
        config.save(self.win.cfg)

    # ── the filter ────────────────────────────────────────────────────────────

    def _filter_changed(self, text):
        # Applies to what arrives from here on. Re-filtering the scrollback would
        # mean keeping every line that was ever hidden, and this pane is capped.
        if not self.runner.running():
            self.header.set_sub("")
        elif text.strip():
            self.header.set_sub(f"● Following {self.host.currentData()} — "
                                f"showing new lines containing '{text.strip()}'")
        else:
            self.header.set_sub(f"● Following {self.host.currentData()}")

    def _on_output(self, text):
        """Split on line boundaries before filtering, holding back a partial tail."""
        self._partial += text
        lines = self._partial.split("\n")
        self._partial = lines.pop()
        if not lines:
            return
        needle = self.filter.text().strip().lower()
        if needle:
            lines = [ln for ln in lines if needle in ln.lower()]
        if lines:
            self.console.append_text("\n".join(lines) + "\n")

    # ── following, here ───────────────────────────────────────────────────────

    def toggle(self):
        if self.runner.running():
            self.runner.stop()
            return
        host = self.host.currentData()
        if not host:
            return
        argv, pretty = scripts.follow_command(host)
        # The session is pinned to the device it started on. Changing the
        # picker while it runs changes what Start would follow next, not what
        # this session covered, and saving the wrong device's journal because
        # someone browsed the list would be a quiet way to lose an hour.
        self._started = datetime.now()
        self._ended = None
        self._session_host = host
        self._session_type = ""
        self._saved_path = ""
        self.saved.setText("")
        self.reveal_btn.hide()
        self._resolve_type(host)
        self._update_save()
        self.console.clear()
        self._partial = ""
        self.console.append_text(f"$ {pretty}\n\n")
        self.start_btn.setText("Stop")
        self._filter_changed(self.filter.text())
        self.win.set_busy(True, f"Following {host}")
        self.runner.start(argv)

    def _finished(self, code, _run_dir):
        # Stopping ends the window. Saving afterwards grabs the session, not
        # the session plus however long the window then sat there.
        self._ended = datetime.now()
        self._update_save()
        if self._partial:                       # whatever didn't end in a newline
            self._on_output("\n")
        self.console.flush()
        self.start_btn.setText("Start")
        self.header.set_sub("Stopped.")
        self.win.set_busy(False, "")

    def stop(self):
        self.runner.stop()

    # ── saving what went past ─────────────────────────────────────────────────

    def _resolve_type(self, host):
        """Ask which services this device has, off the UI thread.

        scripts.warm() doesn't cover --default-type, and _ask gives it ten
        seconds, so asking inline would freeze the window at the one moment
        someone is watching for output to start. Asking at Start means the
        answer is there by the time anyone reaches for Save.
        """
        def ask():
            return scripts.default_type_for(host)

        def got(kind):
            if host == self._session_host:
                self._session_type = (kind or "").strip()

        task = Task(ask)
        def done(result):
            self._tasks.discard(task)
            got(result)
        def failed(_):
            self._tasks.discard(task)
        task.signals.done.connect(done)
        task.signals.failed.connect(failed)
        self._tasks.add(task)
        QThreadPool.globalInstance().start(task)

    def _span(self):
        """How long the session covers, as a count of minutes."""
        if not self._started:
            return 0
        end = self._ended or datetime.now()
        return max(0, int((end - self._started).total_seconds() // 60))

    def _update_save(self):
        if not self._started:
            self.save_btn.setEnabled(False)
            self.save_btn.setText("Save session")
            return
        self.save_btn.setEnabled(not self.saver.running())
        span = self._span_text()
        self.save_btn.setText(f"Save session ({span})" if span else "Save session")

    def _span_text(self):
        """How long the window is, in the units a person would say it in.

        "1437 min" is a true and useless way to describe a session someone
        left running overnight -- and overnight is exactly when the length is
        worth reading before you press a button that fetches it.
        """
        if self.saver.running():
            return ""
        minutes = self._span()
        if minutes < 1:
            return ""
        if minutes < 90:
            return f"{minutes} min"
        hours, rest = divmod(minutes, 60)
        return f"{hours}h" if not rest else f"{hours}h {rest}m"

    def save_session(self):
        """Fetch the window this session covered, rather than writing the pane out.

        Transcribing the pane is the obvious implementation and the wrong one.
        The Console keeps its last Console.MAX_BLOCKS lines and drops the rest,
        and the filter box throws away every line it hides without keeping a
        copy, so what is on screen is routinely a subset of what happened --
        and a save that silently loses lines is worse than no save, because
        you only find out when you go looking for the one line you needed.

        A fetch re-reads the device's own journal for those timings. It brings
        back the whole window, filter or no filter, and every service the
        device type covers rather than conductor alone -- and it lands as an
        ordinary run, so History, Analysis and Jira already know what to do
        with it. The script writes its own history line, as it does for Fetch.

        The times are this Mac's. journalctl reads them in the device's own
        clock, which is the same assumption the Fetch page's date pickers
        already make.
        """
        if not self._started or self.saver.running():
            return
        host = self._session_host
        kind = self._session_type
        if not kind:
            # The lookup is memoized, so by now it is usually free. If it
            # never answered, this is the one place it is worth the wait.
            kind = (scripts.default_type_for(host) or "").strip()
            self._session_type = kind
        if not kind:
            QMessageBox.information(
                self, APP_TITLE,
                f"Couldn't tell which services {host} has, so there's nothing "
                f"to ask it for. Fetch can pull this window if you pick the "
                f"services yourself.")
            return
        since = self._started.strftime(history.ABS_FMT)
        until = (self._ended or datetime.now()).strftime(history.ABS_FMT)
        argv, pretty = scripts.fetch_command(host, kind, since=since, until=until)
        self.save_btn.setEnabled(False)
        self.save_btn.setText("Saving…")
        self.saved.setText(f"$ {pretty}")
        self.reveal_btn.hide()
        self._saved_path = ""
        self.saver.start(argv, want_run_dir=True, env_extra={"GL_SOURCE": "ui"})

    def _saved(self, code, run_dir):
        self._update_save()
        if code == -1:
            self.saved.setText("Stopped before it saved — nothing was written.")
            return
        if code != 0 or not run_dir:
            self.saved.setText("That didn't save. Fetch can pull the same "
                               "window and show you why.")
            return
        # The fetch script wrote the history line itself, with the window it
        # really used; re-reading the file is how this page learns about it.
        self.win.reload_history()
        run = next((r for r in self.win.runs if r.run_dir == run_dir), None)
        self._saved_path = run.path() if run else ""
        bits = [f"Saved to {run_dir}"]
        if run:
            bits.append(f"{len(run.files())} file(s), {human_size(run.size())}")
        self.saved.setText(" · ".join(bits))
        self.reveal_btn.setVisible(bool(self._saved_path))

    # ── following, in Terminal ────────────────────────────────────────────────

    def open_in_terminal(self):
        """Hand the same `gl <host>` to Terminal.app and stop the one in here.

        A .command file opened with Terminal runs it, which needs no automation
        permission — driving Terminal with AppleScript would prompt for one.
        """
        host = self.host.currentData()
        if not host:
            return
        if sys.platform != "darwin":
            QMessageBox.information(self, APP_TITLE, "This one is macOS only.")
            return
        script = scripts.fetch_script()
        if not script:
            QMessageBox.warning(self, APP_TITLE,
                                "Can't find the fetch script in your home folder.")
            return

        self.runner.stop()          # "instead of", not "as well as"
        try:
            os.makedirs(config.DATA_DIR, exist_ok=True)
            # One file per device, rewritten each time, so these don't pile up.
            safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in host)
            path = os.path.join(config.DATA_DIR, f"follow-{safe}.command")
            with open(path, "w") as fh:
                fh.write("#!/bin/bash\n"
                         f"# Written by {APP_TITLE}. Same as typing: gl {host}\n"
                         f"cd {shlex.quote(scripts.LOG_ROOT)}\n"
                         f"exec {shlex.quote(script)} {shlex.quote(host)}\n")
            os.chmod(path, 0o755)
            subprocess.Popen(["open", "-a", "Terminal", path])
        except OSError as exc:
            QMessageBox.warning(self, APP_TITLE, f"Couldn't open Terminal: {exc}")
            return
        self.header.set_sub(f"Following {host} in Terminal — Ctrl-C there stops it.")
        self.win.set_busy(False, f"Opened {host} in Terminal.")
