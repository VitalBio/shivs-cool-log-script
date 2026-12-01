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
    QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE, APP_VERSION, INSTALL_CMD, REPO
from data import commands, history, scripts
from ui.common import Card, hline, mono, reveal, small
from ui.theme import MUTED, RED, SUBTLE
from ui.widgets import PageHeader

SETUP_HINT = "glj --setup"


class SettingsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("page")

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(16)
        self.header = PageHeader("Settings")
        root.addWidget(self.header)

        root.addWidget(self._scripts_card())
        root.addWidget(self._files_card())
        root.addWidget(self._about_card())
        root.addStretch(1)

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
