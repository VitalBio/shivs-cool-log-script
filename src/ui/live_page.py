"""
The Live page: conductor's journal as it happens.

This is `gl <host>` with nothing else — the same follow the command line does,
with a Stop button instead of Ctrl-C. Nothing is saved; use Fetch for that.
"""

from PyQt5.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget
from PyQt5.QtCore import Qt

from data import scripts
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
        self.runner.output.connect(lambda t: self.console.append_text(t))
        self.runner.finished.connect(self._finished)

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
        self.host.setMinimumWidth(220)
        self.host.currentIndexChanged.connect(self._preview)
        row.addWidget(self.host)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Only show lines containing…")
        self.filter.textChanged.connect(self._apply_filter)
        row.addWidget(self.filter, 1)
        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setMinimumWidth(100)
        self.start_btn.clicked.connect(self.toggle)
        row.addWidget(self.start_btn)
        bar.body.addLayout(row)
        self.preview = mono("", MUTED, 12)
        bar.body.addWidget(self.preview)
        root.addWidget(bar)

        card = Card("conductor-integrated.service",
                    "Streaming straight from the device. Nothing here is written to disk.")
        self.console = Console("Press Start to follow the journal.")
        card.body.addWidget(self.console, 1)
        root.addWidget(card, 1)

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
        self._preview()

    def _preview(self):
        host = self.host.currentData()
        self.preview.setText(f"$ gl {host}" if host else "")

    def _apply_filter(self, text):
        """A filter on what arrives from here on — the lines already shown stay put."""
        self.header.set_sub(f"Showing lines containing '{text}'" if text else "")

    def toggle(self):
        if self.runner.running():
            self.runner.stop()
            return
        host = self.host.currentData()
        if not host:
            return
        argv, pretty = scripts.follow_command(host)
        self.console.clear()
        self.console.append_text(f"$ {pretty}\n\n")
        self.start_btn.setText("Stop")
        self.header.set_sub(f"● Following {host}")
        self.win.set_busy(True, f"Following {host}")
        self.runner.start(argv)

    def _finished(self, code, _run_dir):
        self.start_btn.setText("Start")
        self.header.set_sub("Stopped.")
        self.win.set_busy(False, "")

    def stop(self):
        self.runner.stop()
