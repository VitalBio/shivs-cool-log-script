"""
Small building blocks shared by every page: labels, cards, pills, tables and the
background runner that keeps ssh off the UI thread.
"""

import os, re, subprocess, sys
from datetime import datetime

from PyQt5.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget)
from PyQt5.QtCore import QObject, QRect, QRunnable, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QPainter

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

def driver_label(service):
    """"conductor-integrated.service" -> "CDTR". What goes inside a step circle.

    Only the leading word matters: the rest is which build it is, so
    cc-driver-qa-cc-1c and cc-driver-integrated are both the CC driver and
    should look it. Conductor is shortened because it shares a 50px circle with
    CC and HT, and at that size the full word is either unreadable or forces
    every other label smaller.
    """
    name = service[: -len(".service")] if service.endswith(".service") else service
    head = name.split("-driver", 1)[0] if "-driver" in name else name.split("-", 1)[0]
    return {"conductor": "CDTR"}.get(head, head.upper())


ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".zip", ".gz")


def attachment_label(filename):
    """"proto-0028_cc_driver_log_12-03-26T16-34-35.txt" -> "CC".

    The circles on an upload should read like the circles on a fetch, because
    they are the same five drivers. The uploader deals in filenames and has no
    idea what a driver is, so the mapping belongs here.

    A run too large for the site's limit goes up as one archive instead of
    five files. That is one circle and it is not a driver, so it says what is
    actually in it.
    """
    name = os.path.basename(filename or "")
    for suffix in ARCHIVE_SUFFIXES:
        if name.endswith(suffix):
            return "ALL"
    stem = name.rsplit(".", 1)[0]
    _, _, rest = stem.partition("_")        # drop the instrument serial
    service = rest.split("_log_", 1)[0] if "_log_" in rest else (rest or stem)
    return driver_label(service.replace("_", "-"))


def host_label(host):
    """Device names read better upright in the UI; ssh still gets the real one."""
    return (host or "").upper()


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


# ── cell painters ─────────────────────────────────────────────────────────────
#
# A few hundred rows of two-widget cells cost about 40ms to build, which is
# enough to feel when switching to the History page. A delegate paints only the
# rows actually on screen, so the cost stops depending on how many runs exist.

TOP_ROLE = Qt.UserRole + 1
SUB_ROLE = Qt.UserRole + 2
PILL_ROLE = Qt.UserRole + 3


def _draw_row_background(painter, option, index, delegate):
    """Let the style draw selection and the row's bottom border, minus the text."""
    opt = QStyleOptionViewItem(option)
    delegate.initStyleOption(opt, index)
    opt.text = ""
    widget = opt.widget
    style = widget.style() if widget else QApplication.style()
    style.drawControl(QStyle.CE_ItemViewItem, opt, painter, widget)


class TwoLineDelegate(QStyledItemDelegate):
    """A bold line with a muted one under it: "proto-0028" over "inst · tip-lost"."""

    def paint(self, painter, option, index):
        _draw_row_background(painter, option, index, self)
        top = index.data(TOP_ROLE) or ""
        sub = index.data(SUB_ROLE) or ""
        rect = option.rect.adjusted(10, 0, -8, 0)
        painter.save()
        bold = QFont(option.font)
        bold.setBold(True)
        painter.setFont(bold)
        painter.setPen(QColor(INK))
        if sub:
            half = rect.height() // 2
            painter.drawText(QRect(rect.x(), rect.y() + 4, rect.width(), half),
                             Qt.AlignLeft | Qt.AlignVCenter, top)
            quiet = QFont(option.font)
            quiet.setPointSizeF(max(8.0, option.font.pointSizeF() - 2))
            painter.setFont(quiet)
            painter.setPen(QColor(MUTED))
            painter.drawText(QRect(rect.x(), rect.y() + half - 2, rect.width(), half),
                             Qt.AlignLeft | Qt.AlignVCenter, sub)
        else:
            painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, top)
        painter.restore()


class PillDelegate(QStyledItemDelegate):
    """A rounded status label in a cell, e.g. a Jira key. Plain text when empty."""

    HEIGHT = 22

    @staticmethod
    def pill_font(base):
        bold = QFont(base)
        bold.setBold(True)
        bold.setPointSizeF(max(8.0, base.pointSizeF() - 1))
        return bold

    @classmethod
    def pill_rect(cls, cell, text, base_font):
        """Where the pill sits inside `cell`.

        Worked out here rather than in paint() because the Jira pill is also
        a link, and a hit test that re-derives the geometry is a hit test
        that drifts away from the thing on screen.
        """
        width = min(QFontMetrics(cls.pill_font(base_font)).horizontalAdvance(text) + 18,
                    max(24, cell.width() - 16))
        return QRect(cell.x() + 8, cell.y() + (cell.height() - cls.HEIGHT) // 2,
                     width, cls.HEIGHT)

    def paint(self, painter, option, index):
        _draw_row_background(painter, option, index, self)
        text = index.data(PILL_ROLE)
        painter.save()
        if not text:
            painter.setPen(QColor(MUTED))
            painter.drawText(option.rect.adjusted(10, 0, -8, 0),
                             Qt.AlignLeft | Qt.AlignVCenter, index.data() or "")
            painter.restore()
            return
        bg, fg = PILLS["info"]
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setFont(self.pill_font(option.font))
        box = self.pill_rect(option.rect, text, option.font)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(box, 11, 11)
        painter.setPen(QColor(fg))
        painter.drawText(box, Qt.AlignCenter, text)
        painter.restore()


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
        # Minimum, not Preferred: a card may grow to fill a page, but it must not
        # be squeezed below what it holds. Squeezed, a grid of rows doesn't clip
        # -- it crushes every row to a few pixels and they draw over each other,
        # which reads as corruption rather than as "this window is too short".
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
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
                self.subtitle.setWordWrap(True)     # or a long one runs off the card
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
    """Show a file or folder in Finder, so "where did it go" is one click.

    This points *at* the thing: the parent window opens with it selected.
    To see what is inside a folder, use open_folder.
    """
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


def open_folder(path):
    """Open a folder in Finder, showing what is in it.

    The other half of reveal. Double-clicking a run means "let me at the
    logs", and a Finder window with the run selected but shut is an extra
    double-click away from that.
    """
    if not path or not os.path.isdir(path):
        return False
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", path])
        elif os.name == "nt":
            subprocess.Popen(["explorer", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        return False
    return True
