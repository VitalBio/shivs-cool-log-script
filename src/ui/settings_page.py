"""
The Settings page: where everything lives, and what still needs setting up.

Nothing secret is typed here. Jira's token is still created by `glj --setup` in a
terminal, where it is read without being echoed and written to a file only you
can read — a text box in a window is a worse place for it, so this page points
at the command rather than offering to collect it.
"""

import os

from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QVBoxLayout,
    QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE, APP_VERSION, INSTALL_CMD, REPO
from data import analysis_setup, archive, commands, config, history, scripts
from ui.common import Card, hline, human_size, mono, reveal, small
from ui.theme import ACCENT, MUTED, RED, SUBTLE
from ui.widgets import PageHeader

SETUP_HINT = "glj --setup"


class SettingsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("page")
        # Set when a step has been handed to Terminal, so coming back to the
        # window re-runs the checks. Asking macOS about this on every switch
        # would mean three subprocesses every time someone alt-tabs; asking
        # only when we sent them away costs nothing and covers the one case
        # where the card is out of date.
        self._await_terminal = False
        app = QApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._came_back)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 0)
        outer.setSpacing(16)
        self.header = PageHeader("Settings")
        outer.addWidget(self.header)

        # Four cards no longer fit a short window, and a squashed grid overlaps
        # its own rows rather than clipping, which looks like corruption.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("page")
        root = QVBoxLayout(inner)
        root.setContentsMargins(0, 0, 8, 22)
        root.setSpacing(16)
        root.addWidget(self._scripts_card())
        root.addWidget(self._network_card())
        root.addWidget(self._analysis_card())
        root.addWidget(self._files_card())
        root.addWidget(self._archive_card())
        root.addWidget(self._about_card())
        root.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

    # ── cards ─────────────────────────────────────────────────────────────────

    def _scripts_card(self):
        card = Card("The shell scripts",
                    "This window is a front end for these. They keep working on their own, "
                    "and gl, glm and glj in a terminal are unchanged.")
        self.script_grid = QGridLayout()
        self.script_grid.setHorizontalSpacing(14)
        self.script_grid.setVerticalSpacing(8)
        card.body.addLayout(self.script_grid)
        card.body.addWidget(hline())

        row = QHBoxLayout()
        self.jira_state = small("", MUTED, 12)
        self.jira_state.setWordWrap(True)
        row.addWidget(self.jira_state, 1)
        self.jira_setup_btn = QPushButton("Set up Jira…")
        self.jira_setup_btn.clicked.connect(self._setup_jira)
        row.addWidget(self.jira_setup_btn)
        copy_setup = QPushButton("Copy setup command")
        copy_setup.setToolTip(f"{SETUP_HINT} — the same thing, in a terminal.")
        copy_setup.clicked.connect(lambda: self._copy(SETUP_HINT))
        row.addWidget(copy_setup)
        card.body.addLayout(row)
        return card

    def _setup_jira(self):
        """The three details, in the window, rather than a command to go and
        type somewhere else."""
        from ui.jira_setup import JiraSetup
        dialog = JiraSetup(self)
        dialog.exec_()
        if not dialog.saved:
            return
        # The ticket boxes on Fetch and the Attach button on History are drawn
        # from jira_ready(), which was false when those pages were last built.
        scripts.invalidate()
        analysis_setup.forget()
        self.refresh()
        for page in self.win.pages.values():
            if page is not self:
                page.refresh()

    def _analysis_card(self):
        card = Card("Analysis",
                    "Reading a run needs nothing but the logs. Each of these "
                    "widens what can be said about one.")
        self.analysis_note = small("", MUTED, 12)
        self.analysis_note.setWordWrap(True)
        card.body.addWidget(self.analysis_note)
        card.body.addWidget(hline())

        self.analysis_grid = QGridLayout()
        self.analysis_grid.setHorizontalSpacing(12)
        self.analysis_grid.setVerticalSpacing(10)
        card.body.addLayout(self.analysis_grid)
        card.body.addWidget(hline())

        # -- device-sw ------------------------------------------------------
        self.device_sw = QCheckBox("I have device-sw cloned on this Mac")
        self.device_sw.toggled.connect(self._device_sw_toggled)
        card.body.addWidget(self.device_sw)
        hint = small("With it, a finding cites the file and line that raised the "
                     "error, read at the exact commit the logs name. The clone is "
                     "only ever read — never checked out, never written to, so "
                     "whatever branch you are on stays put.", SUBTLE, 11)
        hint.setWordWrap(True)
        card.body.addWidget(hint)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.device_sw_path = QLineEdit()
        self.device_sw_path.setPlaceholderText(
            os.path.expanduser(analysis_setup.DEVICE_SW_DEFAULT))
        self.device_sw_path.editingFinished.connect(self._device_sw_path_set)
        row.addWidget(self.device_sw_path, 1)
        browse = QPushButton("Choose…")
        browse.clicked.connect(self._browse_device_sw)
        row.addWidget(browse)
        card.body.addLayout(row)

        card.body.addWidget(hline())
        row = QHBoxLayout()
        row.setSpacing(8)
        self.probe_note = small("", MUTED, 12)
        self.probe_note.setWordWrap(True)
        row.addWidget(self.probe_note, 1)
        self.probe_btn = QPushButton("Ask it something")
        self.probe_btn.clicked.connect(self._probe)
        row.addWidget(self.probe_btn)
        recheck = QPushButton("Check again")
        recheck.clicked.connect(self._recheck)
        row.addWidget(recheck)
        card.body.addLayout(row)
        return card

    # -- analysis settings --------------------------------------------------

    def _device_sw_toggled(self, on):
        self.win.cfg["device_sw_enabled"] = bool(on)
        config.save(self.win.cfg)
        self.device_sw_path.setEnabled(bool(on))
        analysis_setup.forget()
        self.refresh()

    def _device_sw_path_set(self):
        text = self.device_sw_path.text().strip()
        if text == (self.win.cfg.get("device_sw_path") or ""):
            return
        self.win.cfg["device_sw_path"] = text
        config.save(self.win.cfg)
        analysis_setup.forget()
        self.refresh()

    def _browse_device_sw(self):
        start = analysis_setup.device_sw_path(self.win.cfg)
        chosen = QFileDialog.getExistingDirectory(
            self, "Where is device-sw?", start if os.path.isdir(start)
            else os.path.expanduser("~"))
        if not chosen:
            return
        self.device_sw_path.setText(chosen)
        self.win.cfg["device_sw_path"] = chosen
        if not self.device_sw.isChecked():
            self.device_sw.setChecked(True)     # saves and refreshes
        else:
            config.save(self.win.cfg)
            analysis_setup.forget()
            self.refresh()

    def _recheck(self):
        analysis_setup.forget()
        self.probe_note.setText("")
        self.refresh()

    def _probe(self):
        """Prove a real call works, rather than trusting stored credentials."""
        self.probe_btn.setEnabled(False)
        self.probe_note.setText("Asking…")
        QApplication.processEvents()
        try:
            ok, detail = analysis_setup.claude_probe()
        finally:
            self.probe_btn.setEnabled(True)
        self.probe_note.setText(
            ("Works — " if ok else "Didn't work — ") + detail)
        self.probe_note.setStyleSheet(
            f"color:{ACCENT if ok else RED}; font-size:12px;")

    def _check_rows(self):
        while self.analysis_grid.count():
            item = self.analysis_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        for row, check in enumerate(analysis_setup.checks(self.win.cfg)):
            mark = QLabel("●")
            mark.setStyleSheet(f"color:{ACCENT if check.ok else RED}; font-size:13px;")
            self.analysis_grid.addWidget(mark, row, 0, Qt.AlignTop)
            self.analysis_grid.addWidget(small(check.title, SUBTLE, 12), row, 1, Qt.AlignTop)
            text = check.detail + (f"  {check.hint}" if check.hint else "")
            body = small(text, MUTED, 12)
            body.setWordWrap(True)
            self.analysis_grid.addWidget(body, row, 2)
            self.analysis_grid.setColumnStretch(2, 1)
            if check.key == "jira" and not check.ok and scripts.jira_script():
                self.analysis_grid.addWidget(
                    self._link("Set up…", self._setup_jira), row, 3, Qt.AlignTop)
            elif check.terminal and not check.ok:
                # Opening Terminal on it, and the command itself for anyone who
                # would rather read it first or run it somewhere else.
                self.analysis_grid.addWidget(
                    self._link(check.terminal,
                               lambda _=None, c=check: self._in_terminal(c)),
                    row, 3, Qt.AlignTop)
                self.analysis_grid.addWidget(
                    self._link("Copy", lambda _=None, c=check.command: self._copy(c)),
                    row, 4, Qt.AlignTop)
            elif check.command:
                self.analysis_grid.addWidget(
                    self._link("Copy command",
                               lambda _=None, c=check.command: self._copy(c)),
                    row, 3, Qt.AlignTop)

    def _came_back(self, state):
        if state != Qt.ApplicationActive or not self._await_terminal:
            return
        self._await_terminal = False
        analysis_setup.forget()
        scripts.invalidate()
        self.refresh()

    def _link(self, label, on_click):
        btn = QPushButton(label)
        btn.setObjectName("link")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(on_click)
        return btn

    def _in_terminal(self, check):
        """Hand the step to Terminal, already running."""
        from ui import terminal
        ok, detail = terminal.run(check.command, check.note, shown=check.command)
        if not ok:
            QMessageBox.information(
                self, APP_TITLE,
                f"Couldn't open Terminal — {detail}\n\nRun this yourself:\n\n"
                f"{check.command}")
            return
        # Press Check again on their behalf when they come back, because they
        # will have forgotten it exists and the row will look like a lie.
        self._await_terminal = True
        self.win.set_busy(False, "Finish in Terminal, then come back here.")

    def _network_card(self):
        card = Card("Where the devices are",
                    "Some devices answer to a longer name on the lab network — the "
                    "short name plus a mainboard number. Normally the app checks "
                    "which of the two is actually there and uses that. Turn this on "
                    "to skip the check and always use the name you type, which is "
                    "the one that works away from the lab.")
        self.home = QCheckBox("Work from home")
        self.home.setToolTip("Reach every device by the name you type, with no "
                             "lab-network substitution and no check. The same as "
                             "`gl home on` in a terminal.")
        self.home.toggled.connect(self._set_home)
        card.body.addWidget(self.home)
        self.home_note = small("", MUTED, 12)
        self.home_note.setWordWrap(True)
        card.body.addWidget(self.home_note)
        return card

    def _set_home(self, on):
        scripts.set_home_mode(on)
        self.refresh()          # every page's idea of the ssh target just changed
        self.win.set_busy(False, "Devices will be reached by the name you type."
                                 if on else
                                 "Devices will be reached by whichever name answers.")

    def _files_card(self):
        card = Card("Files on this Mac", "Everything the app remembers is in your home folder.")
        self.files_grid = QGridLayout()
        self.files_grid.setHorizontalSpacing(14)
        self.files_grid.setVerticalSpacing(8)
        card.body.addLayout(self.files_grid)
        card.body.addWidget(hline())

        row = QHBoxLayout()
        row.setSpacing(10)
        self.backfill_note = small("", MUTED, 12)
        self.backfill_note.setWordWrap(True)
        row.addWidget(self.backfill_note, 1)
        scan = QPushButton("Scan for older runs")
        scan.setToolTip("Adds log folders already on disk that the history file doesn't know about.")
        scan.clicked.connect(self._backfill)
        row.addWidget(scan)
        card.body.addLayout(row)
        return card

    def _archive_card(self):
        card = Card("Archived logs",
                    "Journald text compresses about 34 times over, so old runs are "
                    "gzipped rather than deleted. Nothing leaves your Mac, and a "
                    "compressed run still shows in History and still re-downloads.")
        self.archive_note = small("", MUTED, 12)
        self.archive_note.setWordWrap(True)
        card.body.addWidget(self.archive_note)
        card.body.addWidget(hline())

        row = QHBoxLayout()
        row.setSpacing(8)
        self.auto_compact = QCheckBox("Keep at most this much plain text, compress older runs")
        self.auto_compact.toggled.connect(self._set_auto_compact)
        row.addWidget(self.auto_compact)
        self.cap = QSpinBox()
        self.cap.setRange(1, 500)
        self.cap.setSuffix("  GB")
        self.cap.setFixedWidth(110)
        self.cap.valueChanged.connect(self._set_cap)
        row.addWidget(self.cap)
        row.addStretch(1)
        self.compact_btn = QPushButton("Compress now")
        self.compact_btn.clicked.connect(lambda: self.win._compact_archive(manual=True))
        row.addWidget(self.compact_btn)
        card.body.addLayout(row)
        return card

    def _set_auto_compact(self, on):
        self.win.cfg["auto_compact"] = bool(on)
        config.save(self.win.cfg)

    def _set_cap(self, value):
        self.win.cfg["archive_cap_gb"] = int(value)
        config.save(self.win.cfg)

    def _about_card(self):
        card = Card(f"{APP_TITLE} {APP_VERSION}", REPO)

        self.auto = QCheckBox("Keep this app up to date")
        self.auto.setToolTip("Checks on launch and every hour. A new version downloads "
                             "in the background, then a pop-up asks before installing it — "
                             "it never swaps itself in while you're working.")
        self.auto.toggled.connect(self.win.set_auto_update)
        card.body.addWidget(self.auto)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.update_note = small("", MUTED, 12)
        self.update_note.setWordWrap(True)
        row.addWidget(self.update_note, 1)
        check = QPushButton("Check now")
        check.clicked.connect(lambda: self.win.check_for_update(manual=True))
        row.addWidget(check)
        copy_install = QPushButton("Copy install command")
        copy_install.clicked.connect(lambda: self._copy(INSTALL_CMD))
        row.addWidget(copy_install)
        card.body.addLayout(row)
        return card

    # ── filling it in ─────────────────────────────────────────────────────────

    def refresh(self):
        label_for = {scripts.FETCH_NAME: "Fetch  (gl)", scripts.MENU_NAME: "Menu  (glm)",
                     scripts.JIRA_NAME: "Jira upload  (glj)"}
        path_for = {scripts.FETCH_NAME: scripts.fetch_script(),
                    scripts.MENU_NAME: scripts.menu_script(),
                    scripts.JIRA_NAME: scripts.jira_script()}
        rows = []
        for name, theirs, ours in scripts.versions():
            # The version is here so "is my gl the one this app expects?" can be
            # answered by looking. They are kept in step automatically.
            note = f"v{theirs}" if theirs else "not installed"
            if theirs and ours and theirs != ours:
                note += f"  ·  this app carries v{ours}"
            rows.append((f"{label_for[name]}   {note}", path_for[name]))
        self._rows(self.script_grid, rows, show_missing=True)

        ready, installed = scripts.jira_ready(), bool(scripts.jira_script())
        if ready:
            self.jira_state.setText("Jira is set up — the Fetch page can attach a run to a "
                                    "ticket, and History can attach an older one.")
        elif installed:
            self.jira_state.setText("Jira isn't set up yet. It takes your site, your email "
                                    "and an API token, which are checked against Jira and "
                                    "then written to a file only you can read.")
        else:
            self.jira_state.setText("The Jira uploader isn't installed, so the ticket boxes stay hidden.")
        self.jira_setup_btn.setText("Change Jira details…" if ready else "Set up Jira…")
        self.jira_setup_btn.setEnabled(installed)

        self._check_rows()
        self.analysis_note.setText(analysis_setup.summary(self.win.cfg))
        self.device_sw.blockSignals(True)
        self.device_sw.setChecked(analysis_setup.device_sw_enabled(self.win.cfg))
        self.device_sw.blockSignals(False)
        self.device_sw_path.setEnabled(self.device_sw.isChecked())
        if not self.device_sw_path.hasFocus():
            self.device_sw_path.setText(self.win.cfg.get("device_sw_path") or "")

        self._rows(self.files_grid, [
            ("History", history.HISTORY_FILE),
            ("Devices", scripts.HOSTS_FILE),
            ("Commands (shared)", commands.shared_path()),
            ("Commands (this Mac)", commands.LOCAL_FILE),
            ("Logs", os.path.join(scripts.LOG_ROOT, "LOGS_<date>")),
            ("Archived logs", os.path.join(scripts.LOG_ROOT, scripts.ARCHIVE_DIR)),
        ])
        n = len(self.win.runs)
        self.backfill_note.setText(f"{n} run{'s' if n != 1 else ''} recorded.")

        self.cap.blockSignals(True)
        self.cap.setValue(int(self.win.cfg.get("archive_cap_gb", archive.DEFAULT_CAP_GB)))
        self.cap.blockSignals(False)
        self.auto_compact.blockSignals(True)
        self.auto_compact.setChecked(bool(self.win.cfg.get("auto_compact", True)))
        self.auto_compact.blockSignals(False)

        on = scripts.home_mode()
        self.home.blockSignals(True)
        self.home.setChecked(on)
        self.home.blockSignals(False)
        # Only the devices with a second name are worth naming here, and asking
        # which is cheap -- it is the answering check that costs, and that one
        # is cached per device.
        aliased = [h for h in scripts.hosts() if scripts.ssh_name_for(h)]
        if not aliased:
            self.home_note.setText("No device has a longer lab name yet. They are "
                                   "listed in ssh_name_for() in the fetch script.")
        elif on:
            self.home_note.setText(
                "In use: " + ", ".join(aliased) + " are reached by the name you "
                "type, without checking for the longer one.")
        else:
            seen = ",  ".join(f"{h} → {scripts.ssh_target(h).split('@')[-1]}"
                              for h in aliased)
            self.home_note.setText("Reached as:  " + seen)

        info = archive.summary(self.win.archive_cap_bytes())
        b = archive.disk_breakdown()
        # One total, then what it is made of. Listing "on disk" and "plain text"
        # side by side read as two competing totals rather than a part of a whole.
        if not b["on_disk"]:
            line = "No logs on this Mac yet."
        elif b["packed"]:
            line = (f"{human_size(b['on_disk'])} on disk — "
                    f"{human_size(b['plain'])} readable, "
                    f"{human_size(b['packed'])} gzipped "
                    f"(holds {human_size(b['held'])}).")
            if b["saved"]:
                line += f"  {human_size(b['saved'])} saved."
        else:
            line = f"{human_size(b['on_disk'])} on disk, all readable."
        if info["to_compress"]:
            line += (f"  {info['to_compress']} run"
                     f"{'s' if info['to_compress'] != 1 else ''} still to compress.")
        self.archive_note.setText(line)
        self.compact_btn.setEnabled(bool(info["to_compress"]) and not self.win._compacting)
        self.auto.blockSignals(True)
        self.auto.setChecked(self.win.auto_update())
        self.auto.blockSignals(False)
        self.header.set_sub(f"Logs are saved under {scripts.LOG_ROOT}")

    def _rows(self, grid, items, show_missing=False):
        while grid.count():
            item = grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        for row, (label, path) in enumerate(items):
            grid.addWidget(small(label, SUBTLE, 12), row, 0, Qt.AlignTop)
            if path:
                grid.addWidget(mono(path, MUTED, 12), row, 1)
            else:
                grid.addWidget(small("not found", RED, 12), row, 1)
            grid.setColumnStretch(1, 1)
            if path and os.path.exists(path):
                btn = QPushButton("Show")
                btn.setObjectName("link")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _, p=path: reveal(p))
                grid.addWidget(btn, row, 2)

    # ── actions ───────────────────────────────────────────────────────────────

    def _copy(self, text):
        QApplication.clipboard().setText(text)
        self.win.set_busy(False, f"Copied:  {text}")

    def _backfill(self):
        added = history.backfill()
        self.win.reload_history()
        self.refresh()
        QMessageBox.information(
            self, APP_TITLE,
            f"Added {added} run{'s' if added != 1 else ''} from folders already on disk."
            if added else "Nothing new — every log folder on this Mac is already in the history.")

    def set_update_note(self, text):
        self.update_note.setText(text)
