"""
The Settings page: where everything lives, and what still needs setting up.

Nothing secret is typed here. Jira's token is still created by `glj --setup` in a
terminal, where it is read without being echoed and written to a file only you
can read — a text box in a window is a worse place for it, so this page points
at the command rather than offering to collect it.
"""

import os

from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QGridLayout, QHBoxLayout, QMessageBox, QPushButton,
    QScrollArea, QSpinBox, QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE, APP_VERSION, INSTALL_CMD, REPO
from data import archive, commands, config, history, scripts
from ui.common import Card, hline, human_size, mono, reveal, small
from ui.theme import MUTED, RED, SUBTLE
from ui.widgets import PageHeader

SETUP_HINT = "glj --setup"


class SettingsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("page")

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
        copy_setup = QPushButton("Copy setup command")
        copy_setup.clicked.connect(lambda: self._copy(SETUP_HINT))
        row.addWidget(copy_setup)
        card.body.addLayout(row)
        return card

    def _network_card(self):
        card = Card("Where the devices are",
                    "On the lab network a QA instrument answers to its short name. "
                    "Over the VPN it only answers to its full name, with the mainboard "
                    "number on the end. Turn this on from home and the right name is "
                    "used automatically.")
        self.remote = QCheckBox("Reach QA instruments by their VPN names")
        self.remote.toggled.connect(self._set_remote)
        card.body.addWidget(self.remote)
        self.remote_note = small("", MUTED, 12)
        self.remote_note.setWordWrap(True)
        card.body.addWidget(self.remote_note)
        return card

    def _set_remote(self, on):
        scripts.set_remote_mode(on)
        self.win.show_page("settings")       # every page's ssh target just changed
        self.win.set_busy(False, "Devices will be reached by their VPN names."
                                 if on else "Devices will be reached by their lab names.")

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
        self.auto_compact = QCheckBox("Compress the oldest runs once the archive passes")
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

        if scripts.jira_ready():
            self.jira_state.setText("Jira is set up — the Fetch page can attach a run to a "
                                    "ticket, and History can attach an older one.")
        elif scripts.jira_script():
            self.jira_state.setText(f"Jira isn't set up yet. Run  {SETUP_HINT}  in a terminal: "
                                    f"it asks for your site, your email and an API token, and "
                                    f"writes them to a file only you can read.")
        else:
            self.jira_state.setText("The Jira uploader isn't installed, so the ticket boxes stay hidden.")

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

        on = scripts.remote_mode()
        self.remote.blockSignals(True)
        self.remote.setChecked(on)
        self.remote.blockSignals(False)
        mapped = [(h, scripts.remote_host_for(h)) for h in scripts.hosts()]
        mapped = [(h, v) for h, v in mapped if v]
        if not mapped:
            self.remote_note.setText("No device has a different VPN name yet. They are "
                                     "listed in remote_host_for() in the fetch script.")
        else:
            lines = ",  ".join(f"{h} → {v}" for h, v in mapped)
            self.remote_note.setText(
                (f"In use: {lines}" if on else f"Would use: {lines}")
                + ".  Everything else is reached the same way either way.")

        info = archive.summary(self.win.archive_cap_bytes())
        parts = [f"{human_size(info['total'])} across {info['runs']} archived run"
                 f"{'s' if info['runs'] != 1 else ''}",
                 f"{human_size(info['plain_bytes'])} of it still plain text"]
        if info["to_compress"]:
            parts.append(f"{info['to_compress']} run"
                         f"{'s' if info['to_compress'] != 1 else ''} can be compressed")
        else:
            parts.append("nothing left to compress")
        self.archive_note.setText("  ·  ".join(parts))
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
