"""
Small building blocks shared by every page: labels, cards, pills, tables and the
background runner that keeps ssh off the UI thread.
"""

import os, re, subprocess, sys
from datetime import datetime

from PyQt5.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QSizePolicy,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)
from PyQt5.QtCore import QObject, QRunnable, Qt, pyqtSignal

from ui.theme import BORDER, INK, MUTED, PILLS


# ── text ──────────────────────────────────────────────────────────────────────

def small(text, color=MUTED, size=11):
    lbl = QLabel(text)
    lbl.setStyleSheet(f"color:{color}; font-size:{size}px;")
    return lbl

def title(text, size=15):
    lbl = QLabel(text)
    lbl.setStyleSheet(f"font-size:{size}px; font-weight:600; color:{INK};")
    return lbl

def mono(text, color=INK, size=12):
    lbl = QLabel(text)
    lbl.setStyleSheet(f"color:{color}; font-size:{size}px; "
                      "font-family:'Menlo','SF Mono','Monaco',monospace;")
    lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lbl

def ago(when):
    """"3m ago" / "Nov 28" — how the sidebar and tables say when something happened."""
    if not isinstance(when, datetime):
        return ""
    mins = int((datetime.now() - when).total_seconds() // 60)
    if mins < 0:            return when.strftime("%H:%M")
    if mins < 1:            return "just now"
    if mins < 60:           return f"{mins}m ago"
    if mins < 60 * 24:      return f"{mins // 60}h ago"
    if mins < 60 * 24 * 7:  return f"{mins // (60 * 24)}d ago"
    return when.strftime("%b %-d")

def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" or n >= 10 else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"

def natural(text):
    """Sort key that orders numbers numerically: tbox-2 before tbox-10."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", (text or "").lower())]

def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


# ── background work ───────────────────────────────────────────────────────────
# ssh takes a moment even when it works, and longer when it doesn't.

class _TaskSignals(QObject):
    done   = pyqtSignal(object)
    failed = pyqtSignal(object)

class Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.setAutoDelete(False)
        self.fn = fn
        self.signals = _TaskSignals()

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:
            self.signals.failed.emit(exc)
        else:
            self.signals.done.emit(result)


# ── tables ────────────────────────────────────────────────────────────────────

class SortItem(QTableWidgetItem):
    """A cell that sorts by `key` — a time or a size — rather than by its text."""

    def __init__(self, text="", key=None):
        super().__init__(text)
        self.key = natural(text) if key is None else key

    def __lt__(self, other):
        other_key = getattr(other, "key", natural(other.text()))
        try:
            return self.key < other_key
        except TypeError:
            return str(self.key) < str(other_key)


def make_table(headers, widths=None, stretch=(0,), row_height=46):
    """A sortable, read-only, single-selection table in the app's style."""
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels([h.upper() for h in headers])
    hdr = t.horizontalHeader()
    hdr.setHighlightSections(False)
    hdr.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for col in range(len(headers)):
        hdr.setSectionResizeMode(col, QHeaderView.ResizeToContents)
    for col in stretch:
        hdr.setSectionResizeMode(col, QHeaderView.Stretch)
    for col, width in (widths or {}).items():
        hdr.setSectionResizeMode(col, QHeaderView.Fixed)
        t.setColumnWidth(col, width)
    hdr.setMinimumSectionSize(50)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(row_height)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setSelectionMode(QTableWidget.SingleSelection)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setShowGrid(False)
    t.setWordWrap(False)
    t.setFrameShape(QFrame.NoFrame)
    t.setSortingEnabled(True)
    return t


def reset_rows(table, n):
    """Empty the table, hiding any cell widgets, and size it for n new rows."""
    table.setSortingEnabled(False)
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            w = table.cellWidget(r, c)
            if w is not None:
                w.hide()
                table.removeCellWidget(r, c)
    table.setRowCount(0)
    table.setRowCount(n)


def search_box(placeholder, on_change):
    box = QLineEdit()
    box.setObjectName("search")
    box.setPlaceholderText(placeholder)
    box.setClearButtonEnabled(True)
    box.textChanged.connect(on_change)
    return box


def combo(options, on_change=None):
    """options: [(label, value), …]"""
    box = QComboBox()
    for label, value in options:
        box.addItem(label, value)
    if on_change:
        box.currentIndexChanged.connect(on_change)
    return box


# ── pills, cards, lines ───────────────────────────────────────────────────────

def pill(text, kind="neutral", size=11):
    bg, fg = PILLS.get(kind, PILLS["neutral"])
    lbl = QLabel(text)
    lbl.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:10px; padding:3px 9px; "
                      f"font-size:{size}px; font-weight:600;")
    lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return lbl


def pill_cell(text, kind="neutral"):
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(8, 0, 8, 0)
    lay.setAlignment(Qt.AlignVCenter)
    lay.addWidget(pill(text, kind))
    lay.addStretch(1)
    return box


def two_line_cell(top_text, sub=""):
    """A cell with a bold line and a muted one under it."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(10, 4, 8, 4)
    lay.setSpacing(0)
    lay.setAlignment(Qt.AlignVCenter)
    top = QLabel(top_text)
    top.setStyleSheet(f"font-weight:600; color:{INK}; font-size:13px;")
    lay.addWidget(top)
    if sub:
        lay.addWidget(small(sub, MUTED, 11))
    return box


class Card(QFrame):
    """A white rounded panel with an optional title row."""

    def __init__(self, title_text=None, subtitle=None, right=(), margins=(18, 16, 18, 16)):
        super().__init__()
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(10)
        if title_text:
            head = QHBoxLayout()
            text = QVBoxLayout()
            text.setSpacing(2)
            self.title = title(title_text)
            text.addWidget(self.title)
            if subtitle is not None:
                self.subtitle = small(subtitle, MUTED, 12)
                text.addWidget(self.subtitle)
            head.addLayout(text, 1)
            for w in right:
                head.addWidget(w, 0, Qt.AlignTop)
            self.body.addLayout(head)


def hline():
    line = QFrame()
    line.setObjectName("hline")
    return line


def vline():
    line = QFrame()
    line.setFixedWidth(1)
    line.setStyleSheet(f"background:{BORDER}; border:none;")
    return line


# ── the Finder ────────────────────────────────────────────────────────────────

def reveal(path):
    """Show a file or folder in Finder, so "where did it go" is one click."""
    if not path or not os.path.exists(path):
        return False
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        elif os.name == "nt":
            subprocess.Popen(["explorer", "/select,", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])
    except OSError:
        return False
    return True
