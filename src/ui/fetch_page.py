"""
The Fetch page: pick a device, pick a window, pull the logs.

This is `glm` with the questions on screen at once instead of one after another.
It builds exactly the `gl …` line the terminal would, shows it, and runs it — so
the page is also a way to learn the command.
"""

import os
import time
from datetime import datetime

from PyQt5.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
    QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE
from data import scripts
from ui.common import Card, hline, human_size, mono, reveal, small
from ui.runner import ProcRunner
from ui.theme import MUTED, RED, SUBTLE
from ui.widgets import Console, PageHeader, StatCard, TimeSelector

OTHER = "+ other device…"


class FetchPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("page")
        self.runner = ProcRunner(self)
        self.runner.output.connect(self._on_output)
        self.runner.finished.connect(self._on_finished)
        self._pending = None            # what we asked for, until the run finishes
        self._disk_cache = None         # (when, answer) for the "Logs on disk" card
        self._last_run_dir = ""         # what the Open folder button opens

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(16)

        self.header = PageHeader("Fetch logs")
        root.addWidget(self.header)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_last = StatCard("Last pull", "◷")
        self.stat_today = StatCard("Runs today", "▣")
        self.stat_disk = StatCard("Logs on disk", "▤")
        for card in (self.stat_last, self.stat_today, self.stat_disk):
            stats.addWidget(card, 1)
        root.addLayout(stats)

        root.addWidget(self._form_card())
        root.addWidget(self._run_card(), 1)

    # ── the form ──────────────────────────────────────────────────────────────

    def _form_card(self):
        card = Card()
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)

        grid.addWidget(small("DEVICE", SUBTLE, 11), 0, 0)
        self.host = QComboBox()
        self.host.setMinimumWidth(220)
        self.host.currentIndexChanged.connect(self._host_changed)
        grid.addWidget(self.host, 1, 0)

        grid.addWidget(small("SERVICES", SUBTLE, 11), 0, 1)
        self.type = QComboBox()
        self.type.setMinimumWidth(240)
        self.type.currentIndexChanged.connect(self._preview)
        grid.addWidget(self.type, 1, 1)

        grid.addWidget(small("LABEL  (optional)", SUBTLE, 11), 0, 2)
        self.nick = QLineEdit()
        self.nick.setPlaceholderText("e.g. tip-lost")
        self.nick.textChanged.connect(self._preview)
        grid.addWidget(self.nick, 1, 2)

        grid.addWidget(small("JIRA TICKET  (optional)", SUBTLE, 11), 0, 3)
        self.ticket = QLineEdit()
        self.ticket.setPlaceholderText("PROD-1234 or a pasted link")
        grid.addWidget(self.ticket, 1, 3)
        grid.setColumnStretch(2, 1)
        grid.setColumnStretch(3, 1)
        card.body.addLayout(grid)

        self.services_note = small("", MUTED, 11)
        card.body.addWidget(self.services_note)

        card.body.addWidget(hline())
        card.body.addWidget(small("TIME RANGE", SUBTLE, 11))
        self.when = TimeSelector()
        self.when.changed.connect(self._preview)
        card.body.addWidget(self.when)

        card.body.addWidget(hline())
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.preview = mono("", MUTED, 12)
        self.preview.setToolTip("The same command typed in a terminal does this.")
        bottom.addWidget(self.preview, 1)
        self.cancel_btn = QPushButton("Stop")
        self.cancel_btn.clicked.connect(self.runner.stop)
        self.cancel_btn.hide()
        bottom.addWidget(self.cancel_btn)
        self.fetch_btn = QPushButton("Fetch logs")
        self.fetch_btn.setObjectName("primary")
        self.fetch_btn.setMinimumWidth(130)
        self.fetch_btn.setCursor(Qt.PointingHandCursor)
        self.fetch_btn.clicked.connect(self.start)
        bottom.addWidget(self.fetch_btn)
        card.body.addLayout(bottom)
        return card

    def _run_card(self):
        card = Card("Output", "What the script is printing, as it prints it.")
        self.console = Console("Nothing yet — pick a device and press Fetch logs.")
        card.body.addWidget(self.console, 1)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.result = small("", MUTED, 12)
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.result, 1)
        # Appears only once there is somewhere to open. "Where did it go" is the
        # first thing anyone asks after a fetch, and the answer is a path they
        # would otherwise have to read and retype.
        self.open_btn = QPushButton("Open folder")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self._reveal_run)
        self.open_btn.hide()
        row.addWidget(self.open_btn, 0)
        card.body.addLayout(row)
        return card

    def _reveal_run(self):
        if self._last_run_dir and not reveal(self._last_run_dir):
            QMessageBox.information(self, APP_TITLE,
                                    "That folder isn't on this Mac any more.")

    # ── filling it in ─────────────────────────────────────────────────────────

    def refresh(self):
        self._load_hosts()
        self._load_types()
        self._host_changed()
        self._stats()
        self.ticket.setVisible(scripts.jira_ready())
        self._preview()

    def _load_hosts(self):
        """Devices from the menu's list, most recently pulled first."""
        wanted = self.host.currentData()
        seen = {}
        for run in self.win.runs:
            seen.setdefault(run.host, run.at)
        # The menu already hands these back most-recently-pulled first; keeping its
        # order means the two front ends agree on which device is at the top.
        ordered = scripts.hosts()
        self.host.blockSignals(True)
        self.host.clear()
        for h in ordered:
            when = seen.get(h)
            self.host.addItem(f"{h}" + (f"   ·   {when:%b %-d, %H:%M}" if when else ""), h)
        self.host.addItem(OTHER, OTHER)
        if wanted:
            idx = self.host.findData(wanted)
            if idx >= 0:
                self.host.setCurrentIndex(idx)
        self.host.blockSignals(False)

    def _load_types(self):
        wanted = self.type.currentData()
        self.type.blockSignals(True)
        self.type.clear()
        for t in scripts.device_types():
            self.type.addItem(f"{t}   ·   {scripts.short_services(t)}", t)
        if wanted:
            idx = self.type.findData(wanted)
            if idx >= 0:
                self.type.setCurrentIndex(idx)
        self.type.blockSignals(False)

    def _host_changed(self):
        host = self.host.currentData()
        if host == OTHER:
            self._ask_for_host()
            return
        default = scripts.default_type_for(host) if host else ""
        if default:
            idx = self.type.findData(default)
            if idx >= 0:
                self.type.setCurrentIndex(idx)
            note = f"{host} normally uses '{default}' — {scripts.short_services(default)}."
        elif host:
            note = f"No default services set for {host}; pick the ones you want."
        else:
            note = ""
        # When the VPN name differs, say which machine this will actually reach.
        if host and scripts.remote_mode():
            vpn = scripts.remote_host_for(host)
            if vpn:
                note += f"   Over the VPN: {scripts.ssh_target(host)}"
        self.services_note.setText(note)
        self._preview()

    def _ask_for_host(self):
        from PyQt5.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Another device", "Hostname:")
        name = (name or "").strip()
        if not ok or not name:
            self.host.setCurrentIndex(0)
            return
        if not all(c.isalnum() or c in "._-" for c in name) or not name[0].isalnum():
            QMessageBox.warning(self, APP_TITLE, f"'{name}' doesn't look like a hostname.")
            self.host.setCurrentIndex(0)
            return
        scripts.remember_host(name)         # the same ~/.gl_hosts the menu reads
        self._load_hosts()
        idx = self.host.findData(name)
        self.host.setCurrentIndex(idx if idx >= 0 else 0)

    def _stats(self):
        runs = self.win.runs
        if runs:
            newest = runs[0]
            self.stat_last.set(newest.at.strftime("%H:%M"), "",
                               f"{newest.host} · {newest.at:%b %-d}")
        else:
            self.stat_last.set("—", "", "nothing pulled yet")
        today = [r for r in runs if r.day == datetime.now().date()]
        hosts_today = len({r.host for r in today})
        self.stat_today.set(len(today), "",
                            f"across {hosts_today} device{'s' if hosts_today != 1 else ''}"
                            if today else "none so far")
        self.stat_disk.set(*self._disk_summary())

    def _disk_summary(self):
        """How much is on disk. Walking the whole log tree is quick once the OS
        has it cached and slow when it hasn't, so the answer is kept for a minute."""
        now = time.monotonic()
        if self._disk_cache and now - self._disk_cache[0] < 60:
            return self._disk_cache[1]
        answer = self._disk_walk()
        self._disk_cache = (now, answer)
        return answer

    def _disk_walk(self):
        total = 0
        for root_name in ("", scripts.ARCHIVE_DIR):
            root = os.path.join(scripts.LOG_ROOT, root_name) if root_name else scripts.LOG_ROOT
            try:
                days = [d for d in os.listdir(root) if d.startswith("LOGS_")]
            except OSError:
                continue
            for d in days:
                for dirpath, _, files in os.walk(os.path.join(root, d)):
                    for f in files:
                        try:
                            total += os.path.getsize(os.path.join(dirpath, f))
                        except OSError:
                            pass
        text = human_size(total)
        value, _, unit = text.partition(" ")
        return value, unit, "including OLD_LOGS"

    # ── the command line ──────────────────────────────────────────────────────

    def _current(self):
        host = self.host.currentData()
        device_type = self.type.currentData()
        mode, minutes, since, until = self.when.window()
        return host, device_type, mode, minutes, since, until, self.nick.text().strip()

    def _preview(self):
        host, device_type, mode, minutes, since, until, nick = self._current()
        if not host or host == OTHER or not device_type:
            self.preview.setText("")
            return
        # A "last N minutes" ask stays relative on the wire: journalctl works it out
        # on the device, so a clock that disagrees with this Mac can't shift it.
        if mode == "minutes":
            _, pretty = scripts.fetch_command(host, device_type, minutes=minutes, nickname=nick)
        else:
            _, pretty = scripts.fetch_command(host, device_type, since=since, until=until,
                                              nickname=nick)
        self.preview.setText(f"$ {pretty}")
        self.header.set_sub(self.when.summary())

    # ── running ───────────────────────────────────────────────────────────────

    def start(self):
        if self.runner.running():
            return
        host, device_type, mode, minutes, since, until, nick = self._current()
        if not host or host == OTHER:
            QMessageBox.information(self, APP_TITLE, "Pick a device first.")
            return
        if not device_type:
            QMessageBox.information(self, APP_TITLE, "Pick which services to pull.")
            return
        if mode == "range" and since >= until:
            QMessageBox.information(self, APP_TITLE, "The start time needs to be before the end time.")
            return

        if mode == "minutes":
            argv, pretty = scripts.fetch_command(host, device_type, minutes=minutes, nickname=nick)
        else:
            argv, pretty = scripts.fetch_command(host, device_type, since=since, until=until,
                                                 nickname=nick)
        self._pending = dict(host=host, type=device_type, mode=mode, minutes=minutes,
                             since=since, until=until, nick=nick,
                             ticket=self.ticket.text().strip() if scripts.jira_ready() else "")
        self.console.clear()
        self.console.append_text(f"$ {pretty}\n\n")
        self.result.setText("")
        self.open_btn.hide()
        self._last_run_dir = ""
        self._set_busy(True, f"Fetching from {host}…")
        self.runner.start(argv, want_run_dir=True, env_extra={"GL_SOURCE": "ui"})

    def _set_busy(self, busy, note=""):
        self.fetch_btn.setEnabled(not busy)
        self.fetch_btn.setText("Fetching…" if busy else "Fetch logs")
        self.cancel_btn.setVisible(busy)
        self.win.set_busy(busy, note)

    def _on_output(self, text):
        self.console.append_text(text)

    def _on_finished(self, code, run_dir):
        self.console.flush()
        self._set_busy(False)
        pending, self._pending = self._pending, None
        if code != 0 or not run_dir:
            # Nothing landed, so there is nothing to open — and leaving the
            # button from the last successful fetch would point at the wrong run.
            self.open_btn.hide()
            self._last_run_dir = ""
            if code == -1:
                self.result.setText("Stopped before it finished — nothing was recorded.")
            else:
                self.result.setText("That didn't work. The output above says why; a device that "
                                    "won't answer is usually an SSH key that isn't set up yet.")
                self.result.setStyleSheet(f"color:{RED}; font-size:12px;")
            return
        self.result.setStyleSheet(f"color:{MUTED}; font-size:12px;")

        # The fetch script wrote the history line itself, with the window it really
        # used; re-reading the file is how this page learns about it.
        self.win.reload_history()
        run = next((r for r in self.win.runs if r.run_dir == run_dir), None)

        bits = [f"Saved to {run_dir}"]
        self._last_run_dir = run.path() if run else ""
        self.open_btn.setVisible(bool(self._last_run_dir))
        if run:
            bits.append(f"{len(run.files())} file(s), {human_size(run.size())}")
            empty = run.empty_files()
            if empty:
                bits.append(f"{len(empty)} came back empty — that service may not be running")
        self.result.setText("  ·  ".join(bits))
        self._disk_cache = None         # a fetch just added to it
        self._stats()

        if pending["ticket"]:
            self.win.attach_to_jira(pending["ticket"], run_dir, self.console, self.result)
        else:
            self.win.set_busy(False, f"Saved to {run_dir}")
