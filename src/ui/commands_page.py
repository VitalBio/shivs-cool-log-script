"""
The Commands page: the short list of things this app may do to a device.

Every button here comes from ~/.gl_commands.json and nothing else. There is no
place to type a command, so the only way to add one is to edit that file — which
means a new command is a decision someone made on purpose, in a file you can read.
Each run shows the exact line and which device it goes to, and asks first.
"""

import os
import subprocess
import sys

from PyQt5.QtWidgets import (
    QComboBox, QHBoxLayout, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE
from data import commands, scripts
from ui.common import Card, mono, pill, reveal, small, title
from ui.runner import ProcRunner
from ui.theme import AMBER, MUTED, SUBTLE
from ui.widgets import Console, PageHeader


class CommandsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("page")
        self.runner = ProcRunner(self)
        self.runner.output.connect(lambda t: self.console.append_text(t))
        self.runner.finished.connect(self._finished)
        self._running_label = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(16)

        edit_btn = QPushButton("Edit the list…")
        edit_btn.clicked.connect(self._edit_file)
        self.header = PageHeader("Commands", right=(edit_btn,))
        root.addWidget(self.header)

        bar = Card(margins=(18, 14, 18, 14))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(small("SEND TO", SUBTLE, 11))
        self.host = QComboBox()
        self.host.setMinimumWidth(220)
        self.host.currentIndexChanged.connect(lambda _: self._fill())
        row.addWidget(self.host)
        row.addStretch(1)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.runner.stop)
        self.stop_btn.hide()
        row.addWidget(self.stop_btn)
        bar.body.addLayout(row)
        root.addWidget(bar)

        body = QHBoxLayout()
        body.setSpacing(16)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.list_host = QWidget()
        self.list_host.setObjectName("page")
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setContentsMargins(0, 0, 4, 0)
        self.list_lay.setSpacing(12)
        scroll.setWidget(self.list_host)
        body.addWidget(scroll, 3)

        out = Card("Output", "What the device said back.")
        self.console = Console("Nothing run yet.")
        out.body.addWidget(self.console, 1)
        body.addWidget(out, 2)
        root.addLayout(body, 1)

    # ── filling it in ─────────────────────────────────────────────────────────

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
        self._fill()

    def _fill(self):
        while self.list_lay.count():
            item = self.list_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        host = self.host.currentData()
        cmds, note = commands.load()
        allowed = [c for c in cmds if c.allowed_on(host)] if host else cmds
        self.header.set_sub(
            f"{len(allowed)} command{'s' if len(allowed) != 1 else ''} for {host}"
            if host else "No devices to send to yet.")

        if note:
            self.list_lay.addWidget(small(note, AMBER, 12))
        if not allowed:
            empty = small("Nothing is listed for this device. "
                          "“Edit the list…” opens the file where commands are defined.",
                          MUTED, 12)
            empty.setWordWrap(True)
            self.list_lay.addWidget(empty)
        for cmd in allowed:
            self.list_lay.addWidget(self._command_card(cmd, host))
        self.list_lay.addStretch(1)

    def _command_card(self, cmd, host):
        card = Card(margins=(18, 14, 18, 14))
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(title(cmd.label, 14))
        if cmd.danger:
            head.addWidget(pill("changes data", "bad"))
        head.addStretch(1)
        run = QPushButton("Run")
        run.setObjectName("danger" if cmd.danger else "primary")
        run.setCursor(Qt.PointingHandCursor)
        run.setMinimumWidth(90)
        run.setEnabled(bool(host))
        run.clicked.connect(lambda _, c=cmd: self._run(c))
        head.addWidget(run)
        card.body.addLayout(head)

        if cmd.description:
            desc = small(cmd.description, MUTED, 12)
            desc.setWordWrap(True)
            card.body.addWidget(desc)

        line = mono(cmd.command, SUBTLE, 12)
        line.setWordWrap(True)
        line.setStyleSheet(line.styleSheet() + "background:#F4F2EC; border-radius:6px; padding:7px 9px;")
        card.body.addWidget(line)
        return card

    # ── running one ───────────────────────────────────────────────────────────

    def _run(self, cmd):
        host = self.host.currentData()
        if not host or self.runner.running():
            return
        target = scripts.ssh_target(host)
        box = QMessageBox(self)
        box.setWindowTitle("Run on " + host)
        box.setIcon(QMessageBox.Warning if cmd.danger else QMessageBox.Question)
        box.setText(f"Run “{cmd.label}” on {host}?")
        detail = f"This runs on {target}:\n\n    {cmd.command}\n"
        if cmd.danger:
            detail += "\nThis one changes data on the device. There is no undo."
        box.setInformativeText(detail)
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText("Run it")
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec_() != QMessageBox.Ok:
            return

        self._running_label = f"{cmd.label} on {host}"
        self.console.clear()
        self.console.append_text(f"$ {cmd.pretty(host)}\n\n")
        self.stop_btn.show()
        self.win.set_busy(True, self._running_label)
        # -o options are added here, where the argv is ours: a device that isn't
        # reachable should say so in ten seconds rather than sit there.
        argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", target, cmd.command]
        self.runner.start(argv)

    def _finished(self, code, _run_dir):
        self.stop_btn.hide()
        self.win.set_busy(False, "")
        if code == 0:
            self.console.append_text(f"\n✓ {self._running_label} — finished.\n")
        elif code == -1:
            self.console.append_text("\nStopped.\n")
        elif code == 255:
            self.console.append_text(
                "\n✗ Couldn't connect. If this device asks for a password, the app can't answer "
                "it — set up a key with  ssh-copy-id <you>@<device>  in a terminal first.\n")
        else:
            self.console.append_text(f"\n✗ Exited with code {code}.\n")

    def _edit_file(self):
        commands.ensure_file()
        path = commands.COMMANDS_FILE
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-t", path])
            elif os.name == "nt":
                os.startfile(path)                                  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError:
            reveal(path)
        QMessageBox.information(
            self, APP_TITLE,
            f"Opened {path}.\n\nAdd or change commands there, then come back to this page — "
            f"it re-reads the file each time you open it.")
