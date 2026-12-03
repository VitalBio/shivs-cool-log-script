"""
The Fetch page: pick a device, pick a window, pull the logs.

This is `glm` with the questions on screen at once instead of one after another.
It builds exactly the `gl …` line the terminal would, shows it, and runs it — so
the page is also a way to learn the command.
"""

import time
from datetime import datetime

from PyQt5.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE
from data import archive, scripts
from ui.common import (Card, driver_label, hline, host_label, human_size, mono,
                       reveal, small)
from ui.runner import ProcRunner
from ui.theme import MUTED, RED, SUBTLE
from ui.widgets import Console, PageHeader, StatCard, StepBar, TimeSelector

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
        self._last_run = None           # and what Analyse reads
        self._partial = ""              # output can arrive mid-line

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(16)

        self.header = PageHeader("Fetch logs")
        root.addWidget(self.header)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_last = StatCard("Last pull", "◷")
        self.stat_today = StatCard("Runs today", "▣")
        self.stat_disk = StatCard("Uncompressed logs", "▤")
        for card in (self.stat_last, self.stat_today, self.stat_disk):
            stats.addWidget(card, 1)
        root.addLayout(stats)

        root.addWidget(self._form_card())
        root.addWidget(self._run_card())
        root.addStretch(1)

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
        self.type.currentIndexChanged.connect(self._type_changed)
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
        # No title: this card is a status line, and it is read while something
        # is happening rather than browsed.
        card = Card()

        self.steps = StepBar()
        card.body.addSpacing(6)
        card.body.addWidget(self.steps)
        self.step = small("", MUTED, 12)
        self.step.setAlignment(Qt.AlignCenter)
        card.body.addWidget(self.step)
        card.body.addSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.result = small("", MUTED, 12)
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.result, 1)
        # The script's own output is here if it is wanted, but a successful fetch
        # says the same thing five times, so it stays folded away. A failure
        # opens it, because then it is the only thing worth reading.
        self.details_btn = QPushButton("Show output")
        self.details_btn.setObjectName("link")
        self.details_btn.setCursor(Qt.PointingHandCursor)
        self.details_btn.clicked.connect(self._toggle_details)
        self.details_btn.hide()
        row.addWidget(self.details_btn, 0)
        # Appears only once there is somewhere to open. "Where did it go" is the
        # first thing anyone asks after a fetch, and the answer is a path they
        # would otherwise have to read and retype.
        self.open_btn = QPushButton("Open folder")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self._reveal_run)
        self.open_btn.hide()
        row.addWidget(self.open_btn, 0)
        self.analyse_btn = QPushButton("Analyse")
        self.analyse_btn.setCursor(Qt.PointingHandCursor)
        self.analyse_btn.clicked.connect(self._analyse_run)
        self.analyse_btn.hide()
        row.addWidget(self.analyse_btn, 0)
        card.body.addLayout(row)

        self.console = Console(wrap=True)
        self.console.setMinimumHeight(180)
        self.console.hide()
        card.body.addWidget(self.console, 1)
        self.result.setText("Nothing fetched yet — pick a device and press Fetch logs.")
        return card

    def _toggle_details(self):
        showing = not self.console.isVisible()
        self.console.setVisible(showing)
        self.details_btn.setText("Hide output" if showing else "Show output")

    def _analyse_run(self):
        if getattr(self, "_last_run", None) is not None:
            self.win.analyse_run(self._last_run)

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
            self.host.addItem(host_label(h) + (f"   ·   {when:%b %-d, %H:%M}" if when else ""), h)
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

    def _type_changed(self):
        """The row of circles is the service list, so it follows this dropdown."""
        self._show_steps()
        self._preview()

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
            note = (f"{host_label(host)} normally uses '{default}' — "
                    f"{scripts.short_services(default)}.")
        elif host:
            note = f"No default services set for {host_label(host)}; pick the ones you want."
        else:
            note = ""
        # A QA instrument is reached by a longer name than the one you picked;
        # say which box this will actually land on.
        if host and scripts.ssh_name_for(host):
            note += f"   Reached as {scripts.ssh_target(host)}"
        self.services_note.setText(note)
        self._show_steps()

    def _show_steps(self):
        """Draw the circles for whatever is selected, before anything runs, so
        the panel says what a fetch is going to do rather than sitting empty."""
        device_type = self.type.currentData()
        labels = [driver_label(s) for s in scripts.services_for(device_type)] \
            if device_type else []
        self.steps.set_steps(labels)
        if labels and not self.runner.running():
            self.step.setText("")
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
                               f"{host_label(newest.host)} · {newest.at:%b %-d}")
        else:
            self.stat_last.set("—", "", "nothing pulled yet")
        today = [r for r in runs if r.day == datetime.now().date()]
        hosts_today = len({r.host for r in today})
        self.stat_today.set(len(today), "",
                            f"across {hosts_today} device{'s' if hosts_today != 1 else ''}"
                            if today else "none so far")
        self.stat_disk.set(*self._disk_summary())

    def _disk_summary(self):
        """Plain-text logs only.

        The compressed part is deliberately not counted here. Including it made
        this read 5.8 GB against a 5 GB limit, which looks like compression had
        stopped working when in fact it had just finished. Settings has the full
        picture; this is the number the limit is about.

        Walking the tree is quick once the OS has it cached and slow when it
        hasn't, so the answer is kept for a minute.
        """
        now = time.monotonic()
        if self._disk_cache and now - self._disk_cache[0] < 60:
            return self._disk_cache[1]
        breakdown = archive.disk_breakdown()
        value, _, unit = human_size(breakdown["plain"]).partition(" ")
        note = "older runs are compressed" if breakdown["packed"] else "including OLD_LOGS"
        answer = (value, unit, note)
        self._disk_cache = (now, answer)
        return answer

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
        self.console.hide()
        self.details_btn.setText("Show output")
        self.details_btn.hide()
        self._partial = ""
        self.console.append_text(f"$ {pretty}\n\n")
        self.result.setText("")
        self.open_btn.hide()
        self.analyse_btn.hide()
        self._last_run_dir = ""
        self._last_run = None
        self.steps.set_steps([driver_label(s) for s in scripts.services_for(device_type)])
        self.step.setText("Connecting…")
        self._set_busy(True, f"Fetching from {host}…")
        self.runner.start(argv, want_run_dir=True,
                          env_extra={"GL_SOURCE": "ui", "GL_PROGRESS": "1"})

    def _set_busy(self, busy, note=""):
        self.fetch_btn.setEnabled(not busy)
        self.fetch_btn.setText("Fetching…" if busy else "Fetch logs")
        self.cancel_btn.setVisible(busy)
        self.win.set_busy(busy, note)

    def _on_output(self, text):
        """Pull the progress markers out; everything else is the script talking."""
        self._partial += text
        lines = self._partial.split("\n")
        self._partial = lines.pop()
        plain = []
        for line in lines:
            if line.startswith("GL_PROGRESS "):
                self._progress_line(line)
            elif line.startswith("GL_RESULT "):
                self._result_line(line)
            else:
                plain.append(line)
        if plain:
            self.console.append_text("\n".join(plain) + "\n")

    def _progress_line(self, line):
        """GL_PROGRESS <finished> <total> <service about to run, or ->"""
        parts = line.split(None, 3)
        if len(parts) < 4:
            return
        try:
            done, total = int(parts[1]), int(parts[2])
        except ValueError:
            return
        service = parts[3]
        if service == "-":
            self.step.setText("Finishing up…")
            return
        self.steps.set_running(done)
        self.step.setText(f"Collecting {driver_label(service)} — "
                          f"{done + 1} of {total}")

    def _result_line(self, line):
        """GL_RESULT <index> <ok|failed>"""
        parts = line.split()
        if len(parts) < 3:
            return
        try:
            index = int(parts[1])
        except ValueError:
            return
        self.steps.set_result(index, parts[2] == "ok")

    def _on_finished(self, code, run_dir):
        if self._partial:
            self.console.append_text(self._partial + "\n")
            self._partial = ""
        self.console.flush()
        # Each circle already has its outcome from GL_RESULT; nothing to settle.
        self.step.setText("")
        self.details_btn.show()
        self._set_busy(False)
        pending, self._pending = self._pending, None
        if code != 0 or not run_dir:
            # Nothing landed, so there is nothing to open — and leaving the
            # button from the last successful fetch would point at the wrong run.
            self.open_btn.hide()
            self.analyse_btn.hide()
            self._last_run_dir = ""
            self._last_run = None
            if code == -1:
                self.result.setText("Stopped before it finished — nothing was recorded.")
            else:
                self.result.setText("That didn't work — the output below says why.")
                self.result.setStyleSheet(f"color:{RED}; font-size:12px;")
                # A failure is the one time the script's own words are the point.
                self.console.show()
                self.details_btn.setText("Hide output")
            return
        self.result.setStyleSheet(f"color:{MUTED}; font-size:12px;")

        # The fetch script wrote the history line itself, with the window it really
        # used; re-reading the file is how this page learns about it.
        self.win.reload_history()
        run = next((r for r in self.win.runs if r.run_dir == run_dir), None)

        bits = [f"Saved to {run_dir}"]
        self._last_run_dir = run.path() if run else ""
        self.open_btn.setVisible(bool(self._last_run_dir))
        self.analyse_btn.setVisible(bool(self._last_run_dir))
        self._last_run = run
        if run:
            bits.append(f"{len(run.files())} file(s), {human_size(run.size())}")
            failed = sum(1 for s in self.steps.states if s == self.steps.FAILED)
            if failed:
                bits.append(f"{failed} of {len(self.steps.states)} didn't come back "
                            f"— see the output")
            empty = run.empty_files()
            if empty and len(empty) == len(run.files()):
                bits.append("every file came back empty — nothing was logged in that window")
            elif empty:
                bits.append(f"{len(empty)} came back empty — that service may not be running")
        self.result.setText("  ·  ".join(bits))
        self._disk_cache = None         # a fetch just added to it
        self._stats()

        if pending["ticket"]:
            self.win.attach_to_jira(pending["ticket"], run_dir, self.console, self.result)
        else:
            self.win.set_busy(False, f"Saved to {run_dir}")
