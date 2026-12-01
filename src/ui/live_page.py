"""
The Live page: conductor's journal as it happens.

This is `gl <host>` and nothing else — the same follow the command line does,
with a Stop button instead of Ctrl-C. Nothing is saved; use Fetch for that.

"Open in Terminal" hands the same command to Terminal.app and stops the one in
here. A real terminal has things this pane doesn't: scrollback you keep, find,
copy-paste the way you expect, and Ctrl-C.
"""

import os
import shlex
import subprocess
import sys

from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE
from data import config, scripts
from ui.common import Card, mono, small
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
            self.host.addItem(h, h)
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
        self.console.clear()
        self._partial = ""
        self.console.append_text(f"$ {pretty}\n\n")
        self.start_btn.setText("Stop")
        self._filter_changed(self.filter.text())
        self.win.set_busy(True, f"Following {host}")
        self.runner.start(argv)

    def _finished(self, code, _run_dir):
        if self._partial:                       # flush whatever didn't end in a newline
            self.console.append_text(self._partial + "\n")
            self._partial = ""
        self.start_btn.setText("Start")
        self.header.set_sub("Stopped.")
        self.win.set_busy(False, "")

    def stop(self):
        self.runner.stop()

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
