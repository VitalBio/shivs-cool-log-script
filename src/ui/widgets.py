"""
The app's bigger pieces: the sidebar, page headers, the stat cards along the top,
the log console, and the time selector shared by the fetch and history pages.
"""

import os, re, sys
from datetime import datetime, timedelta

from PyQt5.QtWidgets import (
    QButtonGroup, QDateTimeEdit, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)
from PyQt5.QtCore import QDateTime, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QIcon, QPainter, QPainterPath, QPen,
    QPixmap, QTextBlockFormat, QTextCharFormat, QTextCursor, QTransform)

from app_info import APP_TITLE, APP_VERSION
from data import history
from ui.common import Card, small
from ui.theme import (
    ACCENT, ACCENT_SOFT, BORDER, CONSOLE_ERROR_BG, CONSOLE_ERROR_FG, CONSOLE_FG,
    CONSOLE_WARN_BG, CONSOLE_WARN_FG, INK, MUTED, RED, SIDEBAR_MUTED,
    SIDEBAR_TEXT, SUBTLE)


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

# Fetch is a puppy, and the only drawn icon in the sidebar rather than a typed
# character. The triangle that used to be here read as a disclosure arrow --
# people waited for a menu to drop, none came, and they concluded the app was
# broken rather than that the icon was wrong. A hand fixed that but only as
# colour emoji: every monochrome hand in the dingbat block renders tiny and
# faint at this size, and there is no dog in it at all. So this one is a path,
# which costs a few lines and buys a glyph matching its neighbours in weight
# and colour that sharpens on a Retina screen like the rest of them.
PUPPY = object()           # not a character: see _puppy_path

NAV = [("fetch", PUPPY, "Fetch"), ("history", "≡", "History"),
       ("analysis", "◈", "Analysis"), ("live", "◉", "Live"),
       ("commands", "⌘", "Commands")]


def _puppy_path():
    """A puppy's head in a 100x100 box: ears, head and muzzle fused into one
    silhouette, with the eyes and nose punched out of it.

    Holes rather than painted-on features, because the nav button's background
    changes when it is the current page -- eyes drawn in the old background
    colour would turn into two blobs the moment it did.

    The muzzle is wide on purpose. A narrow one pokes below the head and
    leaves a notch either side of the chin, which at this size reads as a
    chipped icon rather than as a snout.

    The head is taller than it is wide so a crown shows above the ears, and
    the ears stop level with the chin rather than below it. Both of those
    came from looking at the thing at 18px rather than at 90: ears level
    with a round head fuse into one blob, and ears hanging past the chin
    become two legs with a gap between them -- a game controller, which is
    the one reading a nav icon cannot afford.
    """
    head = QPainterPath()
    head.addEllipse(QRectF(28, 20, 44, 54))

    ear = QPainterPath()
    ear.addEllipse(QRectF(-13, -24, 26, 48))
    left = ear * QTransform().translate(25, 60).rotate(8)
    right = ear * QTransform().translate(75, 60).rotate(-8)

    muzzle = QPainterPath()
    muzzle.addEllipse(QRectF(33, 54, 34, 26))

    face = QPainterPath()
    face.addEllipse(QRectF(37, 40, 9, 10))         # left eye
    face.addEllipse(QRectF(54, 40, 9, 10))         # right eye
    face.addEllipse(QRectF(45, 64, 10, 8))         # nose

    return head.united(left).united(right).united(muzzle).subtracted(face)


def puppy_pixmap(size=18, color="#FFFFFF", ratio=2.0):
    """The puppy at `size` points, drawn at `ratio` device pixels per point.

    The path is fitted to the box rather than drawn at its nominal
    coordinates: ears and muzzle put its real extent somewhere around
    12..88 by 26..86, and the leftover margin is most of what you would
    see at 18px. Fit it, and the icon is the size it claims to be.
    """
    pixels = int(round(size * ratio))
    pm = QPixmap(pixels, pixels)
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)

    path = _puppy_path()
    bounds = path.boundingRect()
    span = max(bounds.width(), bounds.height()) or 1.0
    # A painter on a high-DPI pixmap works in logical points, not device
    # pixels -- scaling by `pixels` here drew it at twice the size and
    # clipped everything but one ear.
    fit = (size - 1.0) / span
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.translate((size - bounds.width() * fit) / 2.0,
                      (size - bounds.height() * fit) / 2.0)
    painter.scale(fit, fit)
    painter.translate(-bounds.x(), -bounds.y())
    painter.fillPath(path, QColor(color))
    painter.end()
    return pm


def puppy_icon(size=18):
    """Two pixmaps, so the icon follows the button the way the label does:
    muted while the page is not the current one, white once it is."""
    icon = QIcon()
    icon.addPixmap(puppy_pixmap(size, SIDEBAR_TEXT), QIcon.Normal, QIcon.Off)
    icon.addPixmap(puppy_pixmap(size, "#FFFFFF"), QIcon.Normal, QIcon.On)
    return icon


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
        if glyph is PUPPY:
            btn = QPushButton(f"   {label}")
            btn.setIcon(puppy_icon())
            btn.setIconSize(QSize(18, 18))
        else:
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
    """Where a running script's output goes. Keeps the newest line in view.

    Error and warning lines are picked out as they arrive. Matching happens per
    whole line, so a chunk that stops mid-line is held back until the rest turns
    up — classifying half a line would miss a level marker split across two
    reads and colour the wrong one.
    """

    MAX_BLOCKS = 5000            # a live follow would otherwise grow without limit

    # What counts as a level. The brackets are what conductor and the drivers
    # print; WARNING is taken alongside WARN because both show up.
    ERROR_RE = re.compile(r"\[\s*(ERROR|ERR|FATAL|CRITICAL)\s*\]", re.IGNORECASE)
    WARN_RE = re.compile(r"\[\s*(WARN|WARNING)\s*\]", re.IGNORECASE)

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
        self._partial = ""
        self._styles = self._build_styles()

    def _build_styles(self):
        """(block format, char format) per level, built once rather than per line."""
        styles = {}
        for level, fg, bg, bold in (("error", CONSOLE_ERROR_FG, CONSOLE_ERROR_BG, True),
                                    ("warn", CONSOLE_WARN_FG, CONSOLE_WARN_BG, False),
                                    ("plain", CONSOLE_FG, None, False)):
            block = QTextBlockFormat()
            if bg:
                # On the block, not the characters: that fills the whole line
                # across the pane, including the wrapped part of a long one.
                block.setBackground(QBrush(QColor(bg)))
            char = QTextCharFormat()
            char.setForeground(QBrush(QColor(fg)))
            char.setFontWeight(QFont.Bold if bold else QFont.Normal)
            styles[level] = (block, char)
        return styles

    def set_wrap(self, on):
        """Wrap long lines, or let them run off to the right with a scrollbar.

        Journald lines carry a timestamp, a host and a unit before the message,
        so an interesting one is usually wider than the pane.
        """
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap)

    def level_of(self, line):
        """"error", "warn" or "plain". Error wins when a line has both."""
        if self.ERROR_RE.search(line):
            return "error"
        if self.WARN_RE.search(line):
            return "warn"
        return "plain"

    def clear(self):
        self._partial = ""
        super().clear()

    def append_text(self, text):
        """Add output. Only whole lines are drawn; a partial tail waits for the rest."""
        self._partial += text
        lines = self._partial.split("\n")
        self._partial = lines.pop()
        if lines:
            self._write(lines)

    def flush(self):
        """Draw a last line that never got its newline — a process that stopped, say."""
        if self._partial:
            tail, self._partial = self._partial, ""
            self._write([tail])

    def _write(self, lines):
        at_end = self.verticalScrollBar().value() >= self.verticalScrollBar().maximum() - 4
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        for line in lines:
            block, char = self._styles[self.level_of(line)]
            cursor.setBlockFormat(block)
            cursor.insertText(line, char)
            cursor.insertBlock()
        # The block now waiting for the next line inherits what the last one used,
        # which would leave a coloured empty stripe along the bottom.
        cursor.setBlockFormat(self._styles["plain"][0])
        cursor.setCharFormat(self._styles["plain"][1])
        if at_end:                                  # don't yank the view if they scrolled up
            self.moveCursor(QTextCursor.End)
            self.ensureCursorVisible()


# ── step bar ──────────────────────────────────────────────────────────────────

class StepBar(QWidget):
    """The services of a fetch as a row of labelled circles joined by a line.

    One circle per driver, named rather than numbered, because "3 of 5" tells
    you how far along a fetch is and not which driver is being slow. The name
    stays readable in every state: a tick drawn across the circle would hide
    the one thing the circle is for, so the outcome goes in a small badge on
    the rim instead.

        waiting    grey outline
        running    accent outline, with a soft ring
        done       filled, tick badge
        failed     filled red, cross badge

    Drawn rather than built from widgets: it repaints on every step, and the
    number of circles changes with the device type.
    """

    MIN_D, MAX_D = 44, 68
    GAP = 22
    WAITING, RUNNING, DONE, FAILED = "waiting", "running", "done", "failed"

    def __init__(self):
        super().__init__()
        self.labels = []
        self.states = []
        self.setMinimumHeight(self.MAX_D + 16)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    # -- state ---------------------------------------------------------------

    def set_steps(self, labels):
        self.labels = list(labels)
        self.states = [self.WAITING] * len(self.labels)
        self.update()

    def set_running(self, index):
        if 0 <= index < len(self.states):
            self.states[index] = self.RUNNING
            self.update()

    def set_result(self, index, ok):
        if 0 <= index < len(self.states):
            self.states[index] = self.DONE if ok else self.FAILED
            self.update()

    def finished_count(self):
        return sum(1 for s in self.states if s in (self.DONE, self.FAILED))

    # -- geometry ------------------------------------------------------------

    def _diameter(self):
        n = len(self.labels)
        if n == 0:
            return self.MAX_D
        room = (self.width() - (n - 1) * self.GAP) / n
        return int(max(self.MIN_D, min(self.MAX_D, room)))

    def _centres(self, d):
        n = len(self.labels)
        span = n * d + (n - 1) * self.GAP
        x = (self.width() - span) / 2 + d / 2
        y = self.height() / 2
        return [(x + i * (d + self.GAP), y) for i in range(n)]

    # -- painting ------------------------------------------------------------

    def paintEvent(self, _event):
        if not self.labels:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        d = self._diameter()
        centres = self._centres(d)

        # Joins first, so the circles sit on top of them.
        for i in range(len(centres) - 1):
            (x1, y), (x2, _) = centres[i], centres[i + 1]
            state = self.states[i]
            colour = {self.DONE: ACCENT, self.FAILED: RED}.get(state, BORDER)
            p.setPen(QPen(QColor(colour), 3))
            p.drawLine(int(x1 + d / 2), int(y), int(x2 - d / 2), int(y))

        for i, (cx, cy) in enumerate(centres):
            box = QRectF(cx - d / 2, cy - d / 2, d, d)
            self._draw_step(p, box, d, self.labels[i], self.states[i])
        p.end()

    def _label_font(self, d, text):
        font = QFont(self.font())
        font.setBold(True)
        # CDTR has to fit the same circle as CC without spilling out of it.
        font.setPixelSize(max(10, int(d * (0.30 if len(text) > 3 else 0.36))))
        return font

    def _draw_step(self, p, box, d, text, state):
        if state == self.RUNNING:
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(ACCENT_SOFT)))      # the live one, across the room
            p.drawEllipse(box.adjusted(-5, -5, 5, 5))

        fill, edge, ink = {
            self.WAITING: ("#FFFFFF", BORDER, MUTED),
            self.RUNNING: ("#FFFFFF", ACCENT, ACCENT),
            self.DONE:    (ACCENT, ACCENT, "#FFFFFF"),
            self.FAILED:  (RED, RED, "#FFFFFF"),
        }[state]
        p.setPen(QPen(QColor(edge), 3))
        p.setBrush(QBrush(QColor(fill)))
        p.drawEllipse(box)

        p.setPen(QPen(QColor(ink)))
        p.setFont(self._label_font(d, text))
        p.drawText(box, Qt.AlignCenter, text)

        if state in (self.DONE, self.FAILED):
            self._draw_badge(p, box, d, state)

    def _draw_badge(self, p, box, d, state):
        """A tick or a cross on the rim, clear of the name."""
        r = d * 0.21
        c = box.center()
        bx, by = c.x() + d * 0.33, c.y() - d * 0.33
        badge = QRectF(bx - r, by - r, r * 2, r * 2)
        colour = ACCENT if state == self.DONE else RED
        p.setPen(QPen(QColor("#FFFFFF"), 2))
        p.setBrush(QBrush(QColor(colour)))
        p.drawEllipse(badge)

        pen = QPen(QColor("#FFFFFF"), max(2.0, r * 0.34))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if state == self.DONE:
            tick = QPainterPath()
            tick.moveTo(bx - r * 0.45, by + r * 0.02)
            tick.lineTo(bx - r * 0.10, by + r * 0.38)
            tick.lineTo(bx + r * 0.48, by - r * 0.36)
            p.drawPath(tick)
        else:
            p.drawLine(QPointF(bx - r * 0.38, by - r * 0.38),
                       QPointF(bx + r * 0.38, by + r * 0.38))
            p.drawLine(QPointF(bx + r * 0.38, by - r * 0.38),
                       QPointF(bx - r * 0.38, by + r * 0.38))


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
