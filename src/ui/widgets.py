"""
The app's bigger pieces: the sidebar, page headers, the stat cards along the top,
the log console, and the time selector shared by the fetch and history pages.
"""

import os, sys
from datetime import datetime, timedelta

from PyQt5.QtWidgets import (
    QButtonGroup, QDateTimeEdit, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSpinBox, QStackedWidget, QVBoxLayout, QWidget)
from PyQt5.QtCore import QDateTime, Qt, pyqtSignal
from PyQt5.QtGui import QFontDatabase, QPixmap, QTextCursor

from app_info import APP_TITLE, APP_VERSION
from data import history
from ui.common import Card, small
from ui.theme import INK, MUTED, SIDEBAR_MUTED, SUBTLE


def asset(name):
    """A file from assets/ — bundled next to the app, or the repo when run from source."""
    roots = [getattr(sys, "_MEIPASS", ""),
             os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")]
    for root in roots:
        path = os.path.join(root, "assets", name)
        if root and os.path.exists(path):
            return path
    return ""


# ── sidebar ───────────────────────────────────────────────────────────────────

NAV = [("fetch", "▼", "Fetch"), ("history", "≡", "History"),
       ("live", "◉", "Live"), ("commands", "⌘", "Commands")]


class Sidebar(QFrame):
    navigate       = pyqtSignal(str)
    install_update = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(228)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 18, 14, 16)
        root.setSpacing(4)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        icon = asset("icon.png")
        if icon:
            pm = QPixmap(icon).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(2.0)                     # 32 pt, sharp on Retina
            logo.setPixmap(pm)
        else:
            logo.setText("▤")
            logo.setStyleSheet("color:#FFFFFF; font-size:22px;")
        brand.addWidget(logo)
        name = QLabel(APP_TITLE)
        name.setStyleSheet("color:#FFFFFF; font-size:17px; font-weight:700;")
        brand.addWidget(name, 1)
        root.addLayout(brand)
        root.addSpacing(16)

        self.buttons = {}
        for key, glyph, label in NAV:
            root.addWidget(self._nav_button(key, glyph, label))
        root.addSpacing(18)
        section = QLabel("THIS MAC")
        section.setStyleSheet(f"color:{SIDEBAR_MUTED}; font-size:11px; font-weight:600; "
                              "letter-spacing:1px; padding-left:12px;")
        root.addWidget(section)
        root.addSpacing(4)
        root.addWidget(self._nav_button("settings", "⚙", "Settings"))
        root.addStretch(1)

        status = QFrame()
        status.setObjectName("sideCard")
        st = QVBoxLayout(status)
        st.setContentsMargins(12, 10, 12, 12)
        st.setSpacing(3)
        self.state_title = QLabel("Ready")
        self.state_title.setStyleSheet("color:#FFFFFF; font-weight:600; font-size:12px;")
        self.state_sub = QLabel("")
        self.state_sub.setWordWrap(True)
        self.state_sub.setStyleSheet(f"color:{SIDEBAR_MUTED}; font-size:11px;")
        st.addWidget(self.state_title)
        st.addWidget(self.state_sub)
        self.update_btn = QPushButton()
        self.update_btn.setObjectName("update")
        self.update_btn.hide()
        self.update_btn.clicked.connect(self.install_update.emit)
        st.addSpacing(4)
        st.addWidget(self.update_btn)
        root.addWidget(status)
        root.addSpacing(8)

        ver = QLabel(f"v{APP_VERSION}")
        ver.setStyleSheet(f"color:{SIDEBAR_MUTED}; font-size:11px; padding-left:4px;")
        root.addWidget(ver)

    def _nav_button(self, key, glyph, label):
        btn = QPushButton(f"  {glyph}   {label}")
        btn.setObjectName("nav")
        btn.setCheckable(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda _, k=key: self.navigate.emit(k))
        self.buttons[key] = btn
        return btn

    def select(self, key):
        for name, btn in self.buttons.items():
            btn.setChecked(name == key)

    def set_state(self, text, sub="", color="#FFFFFF"):
        self.state_title.setText(text)
        self.state_title.setStyleSheet(f"color:{color}; font-weight:600; font-size:12px;")
        self.state_sub.setText(sub)

    def show_update(self, tag):
        if tag:
            self.update_btn.setText(f"⬆  Update to {tag}")
            self.update_btn.show()
        else:
            self.update_btn.hide()


# ── page header ───────────────────────────────────────────────────────────────

class PageHeader(QWidget):
    """Big title, a muted line under it, and actions on the right."""

    def __init__(self, text, right=()):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        box = QVBoxLayout()
        box.setSpacing(2)
        self.title = QLabel(text)
        self.title.setStyleSheet(f"font-size:26px; font-weight:700; color:{INK};")
        self.sub = QLabel("")
        self.sub.setStyleSheet(f"color:{SUBTLE}; font-size:12px;")
        box.addWidget(self.title)
        box.addWidget(self.sub)
        lay.addLayout(box, 1)
        for w in right:
            lay.addWidget(w, 0, Qt.AlignVCenter)

    def set_sub(self, html):
        self.sub.setText(html)


# ── stat card ─────────────────────────────────────────────────────────────────

class StatCard(Card):
    """One of the numbers along the top of the Fetch page."""

    def __init__(self, label, glyph=""):
        super().__init__(margins=(18, 14, 18, 14))
        self.setMinimumHeight(104)
        top = QHBoxLayout()
        top.addWidget(small(label, SUBTLE, 12))
        top.addStretch(1)
        top.addWidget(small(glyph, MUTED, 14))
        self.body.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.value = QLabel("—")
        self.value.setStyleSheet(f"font-size:30px; font-weight:700; color:{INK};")
        self.unit = small("", SUBTLE, 13)
        row.addWidget(self.value, 0, Qt.AlignBottom)
        row.addWidget(self.unit, 0, Qt.AlignBottom)
        row.addStretch(1)
        self.body.addLayout(row)
        self.note = small("", MUTED, 12)
        self.body.addWidget(self.note)

    def set(self, value, unit="", note=""):
        self.value.setText(str(value))
        self.unit.setText(unit)
        self.note.setText(note)


# ── console ───────────────────────────────────────────────────────────────────

class Console(QPlainTextEdit):
    """Where a running script's output goes. Keeps the newest line in view."""

    MAX_BLOCKS = 5000            # a live follow would otherwise grow without limit

    def __init__(self, placeholder="", wrap=False):
        super().__init__()
        self.setObjectName("console")
        self.setReadOnly(True)
        self.setMaximumBlockCount(self.MAX_BLOCKS)
        self.setPlaceholderText(placeholder)
        self.set_wrap(wrap)
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font.setPointSize(11)
        self.setFont(font)

    def set_wrap(self, on):
        """Wrap long lines, or let them run off to the right with a scrollbar.

        Journald lines carry a timestamp, a host and a unit before the message,
        so an interesting one is usually wider than the pane.
        """
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap)

    def append_text(self, text):
        at_end = self.verticalScrollBar().value() >= self.verticalScrollBar().maximum() - 4
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(text)
        if at_end:                                  # don't yank the view if they scrolled up
            self.moveCursor(QTextCursor.End)
            self.ensureCursorVisible()


# ── time selector ─────────────────────────────────────────────────────────────

PRESETS = [("2 min", 2), ("5 min", 5), ("10 min", 10), ("30 min", 30), ("1 hour", 60)]


class TimeSelector(QWidget):
    """How far back to go: a preset, a typed number of minutes, or two timestamps.

    `window()` always answers with absolute times, because that is what gets
    written to the history — "last 10 minutes" means something different tomorrow,
    but 1:20pm–1:30pm doesn't.
    """

    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for label, mins in PRESETS:
            chips.addWidget(self._chip(label, ("preset", mins)))
        chips.addWidget(self._chip("Today", ("today", None)))
        chips.addWidget(self._chip("Custom", ("custom", None)))
        chips.addWidget(self._chip("Range", ("range", None)))
        chips.addStretch(1)
        root.addLayout(chips)

        self.extra = QStackedWidget()
        self.extra.setContentsMargins(0, 0, 0, 0)

        blank = QWidget()
        self.extra.addWidget(blank)

        custom = QWidget()
        cl = QHBoxLayout(custom)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 7 * 24 * 60)
        self.minutes.setValue(15)
        self.minutes.setSuffix("  minutes")
        self.minutes.setFixedWidth(150)
        self.minutes.valueChanged.connect(lambda _: self.changed.emit())
        cl.addWidget(small("Go back", MUTED, 12))
        cl.addWidget(self.minutes)
        cl.addStretch(1)
        self.extra.addWidget(custom)

        rng = QWidget()
        rl = QHBoxLayout(rng)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self.start = self._stamp(datetime.now() - timedelta(minutes=30))
        self.end = self._stamp(datetime.now())
        rl.addWidget(small("From", MUTED, 12))
        rl.addWidget(self.start)
        rl.addWidget(small("to", MUTED, 12))
        rl.addWidget(self.end)
        rl.addStretch(1)
        self.extra.addWidget(rng)

        root.addWidget(self.extra)
        self.select_preset(10)

    def _chip(self, label, mode):
        btn = QPushButton(label)
        btn.setObjectName("chip")
        btn.setCheckable(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.mode = mode
        self.group.addButton(btn)
        btn.clicked.connect(self._chip_picked)
        return btn

    def _stamp(self, when):
        edit = QDateTimeEdit(QDateTime(when))
        edit.setDisplayFormat("MMM d, yyyy  HH:mm:ss")
        edit.setCalendarPopup(True)
        edit.setFixedWidth(195)
        edit.dateTimeChanged.connect(lambda _: self.changed.emit())
        return edit

    def _chip_picked(self):
        kind = self.mode()[0]
        index = {"custom": 1, "range": 2}.get(kind, 0)
        self.extra.setCurrentIndex(index)
        self.extra.setVisible(index != 0)       # no empty strip under the chips
        self.changed.emit()

    def mode(self):
        btn = self.group.checkedButton()
        return btn.mode if btn else ("preset", 10)

    def select_preset(self, minutes):
        for btn in self.group.buttons():
            if btn.mode == ("preset", minutes):
                btn.setChecked(True)
                self._chip_picked()
                return
        self.set_range(datetime.now() - timedelta(minutes=minutes), datetime.now())

    def set_range(self, start, end):
        for btn in self.group.buttons():
            if btn.mode[0] == "range":
                btn.setChecked(True)
        self.start.setDateTime(QDateTime(start))
        self.end.setDateTime(QDateTime(end))
        self._chip_picked()

    def window(self):
        """(mode, minutes, since, until) — `since`/`until` are always filled in."""
        kind, mins = self.mode()
        now = datetime.now()
        if kind == "preset":
            since, until = history.abs_window(mins, now)
            return "minutes", mins, since, until
        if kind == "custom":
            mins = self.minutes.value()
            since, until = history.abs_window(mins, now)
            return "minutes", mins, since, until
        if kind == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            return "range", None, start.strftime(history.ABS_FMT), now.strftime(history.ABS_FMT)
        start = self.start.dateTime().toPyDateTime()
        end = self.end.dateTime().toPyDateTime()
        return "range", None, start.strftime(history.ABS_FMT), end.strftime(history.ABS_FMT)

    def summary(self):
        mode, mins, since, until = self.window()
        if mode == "minutes":
            return f"last {mins} min  ·  {since[11:]} → {until[11:]}"
        return f"{since} → {until}"
