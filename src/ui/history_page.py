"""
The History page: everything that has been pulled, and the way back to any of it.

Each row remembers the window it covered as real timestamps, so "re-download"
three weeks later still means the ten minutes you were looking at then. The
calendar on the left is the way through a few hundred of them.
"""

import os
from datetime import date

from PyQt5.QtWidgets import (
    QCalendarWidget, QComboBox, QHBoxLayout, QMessageBox, QPushButton, QVBoxLayout,
    QWidget)
from PyQt5.QtCore import QDate, QEvent, Qt, QTimer, QUrl
from PyQt5.QtGui import (QBrush, QColor, QDesktopServices,
                         QTextCharFormat)

from app_info import APP_TITLE
from data import archive, history, scripts, ticket as jira
from ui.common import (Card, PILL_ROLE, PillDelegate, SortItem, SUB_ROLE, TOP_ROLE,
                       TwoLineDelegate, attachment_label, driver_label, hline,
                       host_label, human_size, make_table, mono, natural,
                       open_folder, reset_rows, reveal, search_box, small, title)
from ui.runner import ProcRunner
from ui.steps import OutputTail, StepFeed
from ui.theme import ACCENT, ACCENT_SOFT, INK, MUTED, RED, SUBTLE
from ui.widgets import PageHeader, StepBar

ALL_HOSTS = "All devices"

# The columns the table is built from, by name, because two of them are now
# read back by number as well as written by one.
WHEN, DEVICE, WINDOW, TICKET, FILES = range(5)


class HistoryPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.setObjectName("page")
        self.runner = ProcRunner(self)
        self.runner.output.connect(self._replay_output)
        self.runner.finished.connect(self._replay_finished)
        self._pending = None
        # Opens on today. Most visits here are about a run from the last few
        # minutes, and a few hundred rows of history is the wrong thing to land
        # on. Pick another day, or All dates, and that choice sticks until the
        # window is closed.
        self.day = date.today()
        self.shown = []
        # A run folder to re-select after the next rebuild; see _restore_selection.
        self._keep = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(16)

        # Rebuilding the table takes a moment with a few hundred runs in it, so
        # typing waits for a pause rather than redrawing on every keystroke.
        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(180)
        self._typing.timeout.connect(self._fill)
        self.search = search_box("Search device, label or ticket…",
                                 lambda _: self._typing.start())
        self.header = PageHeader("History", right=(self.search,))
        root.addWidget(self.header)

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self._calendar_card(), 0)
        body.addWidget(self._table_card(), 1)
        root.addLayout(body, 1)

        root.addWidget(self._detail_card())

        # One row of circles, two things that move it. The verbs differ because
        # the panel is the only thing saying which of them is happening.
        self._fetch_feed = StepFeed(self.steps, self.step, verb="Collecting",
                                    label=driver_label, on_marker=self._show_steps,
                                    on_change=self._mark_failures)
        self._attach_feed = StepFeed(self.steps, self.step, verb="Attaching",
                                     label=attachment_label,
                                     on_marker=self._show_steps,
                                     on_change=self._mark_failures)

    # ── left column ───────────────────────────────────────────────────────────

    def _calendar_card(self):
        card = Card(margins=(14, 14, 14, 14))
        card.setFixedWidth(290)
        card.body.setSpacing(10)

        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.calendar.setHorizontalHeaderFormat(QCalendarWidget.SingleLetterDayNames)
        self.calendar.setNavigationBarVisible(True)
        self.calendar.setFixedHeight(230)
        self.calendar.setSelectedDate(QDate.currentDate())
        self.calendar.clicked.connect(self._day_picked)
        self.calendar.currentPageChanged.connect(lambda *_: self._mark_days())
        card.body.addWidget(self.calendar)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.all_btn = QPushButton("All dates")
        self.all_btn.clicked.connect(self._clear_day)
        row.addWidget(self.all_btn)
        today_btn = QPushButton("Today")
        today_btn.clicked.connect(lambda: self._day_picked(QDate.currentDate()))
        row.addWidget(today_btn)
        card.body.addLayout(row)

        card.body.addWidget(hline())
        card.body.addWidget(small("DEVICE", SUBTLE, 11))
        self.host_filter = QComboBox()
        self.host_filter.currentIndexChanged.connect(lambda _: self._fill())
        card.body.addWidget(self.host_filter)

        self.counts = small("", MUTED, 12)
        self.counts.setWordWrap(True)
        card.body.addWidget(self.counts)

        card.body.addSpacing(6)
        card.body.addWidget(small("MOST PULLED", SUBTLE, 11))
        self.top_hosts = QVBoxLayout()
        self.top_hosts.setSpacing(5)
        card.body.addLayout(self.top_hosts)
        card.body.addStretch(1)
        return card

    def _fill_top_hosts(self, runs):
        """A short tally of which devices these runs came from."""
        while self.top_hosts.count():
            item = self.top_hosts.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        counts = {}
        for r in runs:
            counts[r.host] = counts.get(r.host, 0) + 1
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
        if not ranked:
            self.top_hosts.addWidget(small("—", MUTED, 12))
            return
        widest = ranked[0][1]
        for host, n in ranked:
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            name = small(host_label(host), INK, 12)
            lay.addWidget(name, 1)
            bar = QWidget()
            bar.setFixedHeight(6)
            bar.setFixedWidth(max(8, int(86 * n / widest)))
            bar.setStyleSheet(f"background:{ACCENT_SOFT}; border-radius:3px;")
            lay.addWidget(bar, 0)
            lay.addWidget(small(str(n), MUTED, 11), 0)
            self.top_hosts.addWidget(row)

    def _mark_days(self):
        """Bold the days that have runs, so the empty ones are obvious at a glance."""
        plain = QTextCharFormat()
        plain.setForeground(QBrush(QColor(INK)))
        busy = QTextCharFormat()
        busy.setFontWeight(75)
        busy.setBackground(QBrush(QColor(ACCENT_SOFT)))
        busy.setForeground(QBrush(QColor(ACCENT)))
        # Clear first, so days that no longer have runs stop looking like they do.
        self.calendar.setDateTextFormat(QDate(), plain)
        for day_of_week in range(1, 8):                 # weekends in ink, not red
            self.calendar.setWeekdayTextFormat(Qt.DayOfWeek(day_of_week), plain)
        for d in self._days:
            self.calendar.setDateTextFormat(QDate(d.year, d.month, d.day), busy)

    def _day_picked(self, qdate):
        self.day = date(qdate.year(), qdate.month(), qdate.day())
        self.calendar.setSelectedDate(qdate)
        self._fill()

    def _clear_day(self):
        self.day = None
        self._fill()

    # ── the table ─────────────────────────────────────────────────────────────

    def _table_card(self):
        card = Card(margins=(0, 0, 0, 0))
        self.table = make_table(
            ["when", "device", "window", "ticket", "files"],
            widths={1: 190, 2: 185, 3: 118, 4: 100}, stretch=(2,))
        # Painted, not built: see the delegates in ui.common.
        self.two_line = TwoLineDelegate(self.table)
        self.pills = PillDelegate(self.table)
        self.table.setItemDelegateForColumn(DEVICE, self.two_line)
        self.table.setItemDelegateForColumn(TICKET, self.pills)
        self.table.itemSelectionChanged.connect(self._show_detail)
        self.table.itemDoubleClicked.connect(self._open_folder)
        # The Jira pill is a link. Mouse tracking so the cursor can say so
        # before you click, rather than after.
        self.table.setMouseTracking(True)
        self.table.viewport().installEventFilter(self)
        self._in_double_click = False
        card.body.addWidget(self.table)
        self.empty = small("", MUTED, 12)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setContentsMargins(0, 24, 0, 24)
        self.empty.hide()
        card.body.addWidget(self.empty)
        return card

    def _detail_card(self):
        card = Card(margins=(18, 14, 18, 14))
        card.setMinimumHeight(150)

        top = QHBoxLayout()
        top.setSpacing(10)
        text = QVBoxLayout()
        text.setSpacing(3)
        self.d_title = title("Nothing selected", 15)
        self.d_where = mono("", MUTED, 12)
        self.d_window = small("", MUTED, 12)
        # The ticket, as a link you can actually see is one. The pill in the
        # table is clickable too, but a pill does not look like a link, and
        # nobody tries clicking one to find out.
        self.d_ticket = small("", MUTED, 12)
        self.d_ticket.setOpenExternalLinks(True)
        self.d_ticket.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.d_ticket.setCursor(Qt.PointingHandCursor)
        self.d_ticket.hide()
        self.d_note = small("", MUTED, 12)
        self.d_note.setWordWrap(True)
        for w in (self.d_title, self.d_where, self.d_window, self.d_ticket,
                  self.d_note):
            text.addWidget(w)
        top.addLayout(text, 1)

        buttons = QVBoxLayout()
        buttons.setSpacing(8)
        self.replay_btn = QPushButton("Re-download this window")
        self.replay_btn.setObjectName("primary")
        self.replay_btn.setCursor(Qt.PointingHandCursor)
        self.replay_btn.clicked.connect(self._replay)
        buttons.addWidget(self.replay_btn)
        self.open_btn = QPushButton("Show in Finder")
        self.open_btn.clicked.connect(self._reveal)
        buttons.addWidget(self.open_btn)
        self.rename_btn = QPushButton("Rename…")
        self.rename_btn.clicked.connect(self._rename)
        buttons.addWidget(self.rename_btn)
        self.analyze_btn = QPushButton("Analyze…")
        self.analyze_btn.clicked.connect(self._analyze)
        buttons.addWidget(self.analyze_btn)
        self.jira_btn = QPushButton("Attach to Jira…")
        self.jira_btn.clicked.connect(self._attach)
        buttons.addWidget(self.jira_btn)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.runner.stop)
        self.stop_btn.hide()
        buttons.addWidget(self.stop_btn)

        # A floor, because the column is now five buttons tall and the card
        # under a 700px window is not. Without one the layout takes the space
        # out of the buttons -- 16px high, labels crushed to a smear -- rather
        # than out of the table above, which is the thing that scrolls.
        for btn in (self.replay_btn, self.open_btn, self.rename_btn,
                    self.analyze_btn, self.jira_btn, self.stop_btn):
            btn.setMinimumHeight(btn.sizeHint().height())
        top.addLayout(buttons, 0)
        card.body.addLayout(top)

        # The same row of circles the Fetch page draws, for the same reason: a
        # re-download and an upload both work through the drivers one at a
        # time, and "which one is slow" is the question being asked. Hidden
        # until something is running, so a panel you are only reading stays a
        # panel you are only reading.
        self.steps = StepBar()
        self.steps.hide()
        card.body.addSpacing(6)
        card.body.addWidget(self.steps)
        self.step = small("", MUTED, 12)
        self.step.setAlignment(Qt.AlignCenter)
        self.step.hide()
        card.body.addWidget(self.step)

        # What went wrong, in one place, and only when something did. This was
        # a terminal box: unread when an upload worked, and when one failed the
        # sentence that mattered was its last line. The script still says
        # everything it said before -- it is kept rather than shown.
        self.d_error = small("", RED, 12)
        self.d_error.setWordWrap(True)
        self.d_error.hide()
        card.body.addWidget(self.d_error)

        self.console = OutputTail()
        self._set_detail_enabled(False)
        return card

    # ── saying what went wrong ────────────────────────────────────────────────

    def _clear_error(self):
        self.d_error.setText("")
        self.d_error.hide()

    def _show_error(self, headline, tail=True):
        """What went wrong, in the most specific words available.

        When a script failed it has already said why, and its sentence names
        the file and the reason. `headline` is the fallback for when it said
        nothing useful, and the whole message for the cases this panel knows
        more about than the script does.
        """
        said = [line for line in self.console.tail(3) if line] if tail else []
        self.d_error.setText("\n".join(said) if said else headline)
        self.d_error.show()

    def _mark_failures(self):
        """A failed circle is red; so is the line counting them off."""
        failed = sum(1 for s in self.steps.states if s == self.steps.FAILED)
        self.step.setStyleSheet(
            f"color:{RED if failed else MUTED}; font-size:12px;")
        return failed

    def _set_detail_enabled(self, on, can_replay=True):
        self.replay_btn.setEnabled(on and can_replay)
        self.open_btn.setEnabled(on)
        self.analyze_btn.setEnabled(on)
        self.jira_btn.setEnabled(on and scripts.jira_ready())
        # Not gated on the files. The nickname lives in the history record,
        # and a run whose logs have been cleaned up is exactly the one you
        # want to label, because its row is all that is left of it.
        self.rename_btn.setEnabled(on)

    # ── filling it in ─────────────────────────────────────────────────────────

    def refresh(self):
        runs = self.win.runs
        self._days = history.days_with_runs(runs)
        self._mark_days()

        wanted = self.host_filter.currentData()
        self.host_filter.blockSignals(True)
        self.host_filter.clear()
        self.host_filter.addItem(ALL_HOSTS, None)
        for h in sorted({r.host for r in runs if r.host}):
            self.host_filter.addItem(host_label(h), h)
        if wanted:
            idx = self.host_filter.findData(wanted)
            if idx >= 0:
                self.host_filter.setCurrentIndex(idx)
        self.host_filter.blockSignals(False)
        self._fill()

    def _fill(self):
        runs = history.filter_runs(self.win.runs, day=self.day,
                                   host=self.host_filter.currentData(),
                                   text=self.search.text().strip())
        self.shown = runs
        self.all_btn.setEnabled(self.day is not None)

        total = len(self.win.runs)
        when = self.day.strftime("%b %-d, %Y") if self.day else "all dates"
        self.counts.setText(f"{len(runs)} of {total} runs  ·  {when}")
        self._fill_top_hosts(runs)
        self.header.set_sub(f"{total} run{'s' if total != 1 else ''} recorded  ·  "
                            f"{len(self._days)} day{'s' if len(self._days) != 1 else ''}")

        reset_rows(self.table, len(runs))
        for row, run in enumerate(runs):
            label, detail = run.describe_window()
            self.table.setItem(row, WHEN, SortItem(run.at.strftime("%b %-d  %H:%M"),
                                                key=run.at.timestamp()))
            self.table.item(row, WHEN).setData(Qt.UserRole, run.run_dir)
            sub = run.type or "—"
            if run.nick:
                sub += f"  ·  {run.nick}"
            device = SortItem("", key=natural(run.host))
            device.setData(TOP_ROLE, host_label(run.host) or "?")
            device.setData(SUB_ROLE, sub)
            self.table.setItem(row, DEVICE, device)
            self.table.setItem(row, WINDOW, SortItem(detail, key=detail))
            ticket = SortItem("—" if not run.ticket else "",
                              key=natural(run.ticket) if run.ticket else ["\uffff"])
            ticket.setData(PILL_ROLE, run.ticket or "")
            self.table.setItem(row, TICKET, ticket)
            if run.exists():
                files = f"{len(run.files())} · {human_size(run.size())}"
                if run.compressed():
                    files += "  ↓"           # gzipped; the detail panel says so
            else:
                files = "deleted"
            self.table.setItem(row, FILES, SortItem(files, key=run.size() if run.exists() else -1))
        self.table.setSortingEnabled(True)
        self._restore_selection()

        self.empty.setVisible(not runs)
        self.table.setVisible(bool(runs))
        if not runs:
            if not total:
                self.empty.setText("Nothing pulled yet — the Fetch page is where runs start.")
            elif self.day and not self.search.text().strip() \
                    and not self.host_filter.currentData():
                when = "today" if self.day == date.today() else f"on {self.day:%b %-d}"
                self.empty.setText(f"Nothing pulled {when}.  "
                                   f"“All dates” shows all {total} runs.")
            else:
                self.empty.setText("No runs match that.")
        self._show_detail()

    # ── the Jira pill, which is a link ────────────────────────────────────────

    def eventFilter(self, obj, event):
        """Open the ticket when its pill is clicked, and say so on hover.

        A delegate paints the pill, so there is no widget underneath it to
        take a click -- the table's viewport is the only thing that sees one.
        """
        if obj is self.table.viewport():
            kind = event.type()
            if kind == QEvent.MouseMove:
                self.table.viewport().setCursor(
                    Qt.PointingHandCursor if self._ticket_link_at(event.pos())
                    else Qt.ArrowCursor)
            elif kind == QEvent.MouseButtonDblClick:
                # Two clicks on one link is still one link. Swallowing this
                # also keeps the double-click from opening Finder, which is
                # not what you were pointing at.
                if self._ticket_link_at(event.pos()):
                    self._in_double_click = True
                    return True
            elif kind == QEvent.MouseButtonRelease:
                if self._in_double_click:
                    self._in_double_click = False
                    return False
                if event.button() == Qt.LeftButton:
                    url = self._ticket_link_at(event.pos())
                    if url:
                        QDesktopServices.openUrl(QUrl(url))
        return super().eventFilter(obj, event)

    def _show_ticket_link(self, run):
        """The run's tickets, linked, or nothing at all.

        Nothing rather than "no ticket": a run without one is the normal
        case, and a line saying so on every other row is noise.
        """
        links = jira.linked_keys(run.ticket or "")
        if not links:
            self.d_ticket.hide()
            return
        self.d_ticket.setText("On " + links)
        self.d_ticket.show()

    def _ticket_link_at(self, pos):
        """The ticket URL under `pos`, or "" -- the pill only, not the cell.

        The cell is most of a column wide and the pill is a word; treating
        the whole cell as the link would open a browser every time somebody
        clicked that part of a row to select it.
        """
        index = self.table.indexAt(pos)
        if not index.isValid() or index.column() != TICKET:
            return ""
        key = index.data(PILL_ROLE)
        if not key:
            return ""
        rect = PillDelegate.pill_rect(self.table.visualRect(index), key,
                                      self.table.font())
        return jira.browse_url(key) if rect.contains(pos) else ""

    # ── the selected run ──────────────────────────────────────────────────────

    def _restore_selection(self):
        """Land back on the row we were on, after a rebuild that was our idea.

        Renaming a run reloads the history and redraws the table from nothing,
        so the row deselects and the detail card empties -- which reads as the
        rename having thrown you out of the run rather than relabelled it.

        Only honoured once, and only when something asked for it: a reload
        that happens for its own reasons should not drag the selection around.
        """
        wanted, self._keep = self._keep, None
        if not wanted:
            return
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, WHEN)
            if cell and cell.data(Qt.UserRole) == wanted:
                self.table.selectRow(row)
                self.table.scrollToItem(cell)
                return

    def _selected(self):
        row = self.table.currentRow()
        cell = self.table.item(row, WHEN) if row >= 0 else None
        run_dir = cell.data(Qt.UserRole) if cell else None
        return next((r for r in self.shown if r.run_dir == run_dir), None)

    def _show_detail(self):
        if not self.runner.running() and not self.win.jira.running():
            self._hide_steps()
        run = self._selected()
        if run is None:
            self.d_title.setText("Nothing selected")
            self.d_where.setText("")
            self.d_window.setText("Pick a row to re-download it, open it, or attach it to a ticket.")
            self.d_note.setText("")
            self.d_ticket.hide()
            self._set_detail_enabled(False)
            return

        self.d_title.setText(f"{host_label(run.host)}  ·  "
                             f"{run.type or 'services not recorded'}"
                             + (f"  ·  {run.nick}" if run.nick else ""))
        self.d_where.setText(run.path() or f"{run.run_dir}  (no longer on disk)")
        since, until = run.replay_window()
        self.d_window.setText(f"Covers {since} → {until}"
                              + (f"   ({run.minutes} min)" if run.minutes else ""))

        notes = []
        first, last = run.coverage()
        if first and last:
            notes.append(f"The log lines themselves run {first:%H:%M:%S} → {last:%H:%M:%S} "
                         f"on {run.host}'s own clock.")
        skew = run.skew_minutes()
        if skew is not None and abs(skew) > 2:
            notes.append(f"⚠ {run.host}'s clock looks about {abs(skew):.0f} minutes "
                         f"{'ahead of' if skew > 0 else 'behind'} this Mac, so a re-download "
                         f"of this window may be shifted by that much.")
        if run.exists() and run.compressed():
            notes.append(f"Compressed to save room — {human_size(run.size())} on disk, "
                         f"{human_size(run.original_size())} of log. Everything here "
                         f"still works; attaching to Jira unpacks it first.")
        empty = run.empty_files() if run.exists() else []
        if empty:
            notes.append(f"{len(empty)} of {len(run.files())} files are empty.")
        if not run.exists():
            notes.append("The folder is gone, but the window is remembered — "
                         "re-downloading pulls it again from the device.")
        self.d_note.setText("  ".join(notes))
        self._show_ticket_link(run)
        self._set_detail_enabled(True, can_replay=bool(run.host))
        self.open_btn.setEnabled(run.exists())
        self.analyze_btn.setEnabled(run.exists())
        self.jira_btn.setEnabled(run.exists() and scripts.jira_ready())

    def _analyze(self):
        run = self._selected()
        if run and run.exists():
            self.win.analyze_run(run)

    def _reveal(self):
        run = self._selected()
        if run and not reveal(run.path()):
            QMessageBox.information(self, APP_TITLE, "That folder isn't on this Mac any more.")

    def _rename(self):
        """Change what a run is called. Nothing else about it moves.

        The nickname is the only part of a run worth editing afterwards: the
        timestamp, the window and the device are what the run is, and the
        folder on disk is named after them. Usually this is because what the
        run turned out to show is not what you went looking for.
        """
        run = self._selected()
        if not run:
            return
        from PyQt5.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(
            self, "Rename this run",
            "Label for this run (letters, numbers, . - _):", text=run.nick)
        if not ok:
            return
        wanted = text.strip()
        cleaned = history.clean_nick(wanted)
        if cleaned == run.nick:
            return                      # nothing to write, nothing to reload
        if wanted and not cleaned:
            QMessageBox.information(
                self, APP_TITLE,
                "That leaves nothing to label it with. Use letters, numbers, "
                "a dot, a dash or an underscore.")
            return
        history.set_nick(run.run_dir, cleaned)
        self._keep = run.run_dir
        self.win.reload_history()

    def _open_folder(self, _item=None):
        """Double-clicking a run opens it, the way double-clicking a folder
        does. The button beside it reveals where the folder lives; this is
        the one you want when you are after the logs themselves."""
        run = self._selected()
        if run and not open_folder(run.path()):
            QMessageBox.information(self, APP_TITLE,
                                    "That folder isn't on this Mac any more.")

    def _attach(self):
        run = self._selected()
        if not run:
            return
        from PyQt5.QtWidgets import QInputDialog
        ticket, ok = QInputDialog.getText(self, "Attach to Jira",
                                          "Ticket key or a pasted link:", text=run.ticket)
        ticket = (ticket or "").strip()
        if not (ok and ticket):
            return
        self.console.clear()
        self._clear_error()
        # An absolute path, because yesterday's runs have been moved into
        # OLD_LOGS and the relative one no longer resolves from the log root.
        path = run.path()
        temp_root = ""
        if run.compressed():
            # glj uploads .txt files so Jira can preview them in the browser.
            # A .gz would attach fine and be unreadable without downloading it,
            # so unpack a copy and hand that over instead.
            import tempfile
            temp_root = tempfile.mkdtemp(prefix="lorekeeper-attach-")
            self.console.append_text("Unpacking the compressed run first…\n")
            written = archive.expand_run(run.path(), os.path.join(temp_root, run.host))
            if not written:
                self._show_error("Couldn't unpack the compressed run, so "
                                 "nothing was attached.", tail=False)
                return
            path = os.path.join(temp_root, run.host)
        self.win.attach_to_jira(ticket, run.run_dir, self.console, None, path=path,
                                temp_root=temp_root, feed=self._attach_feed,
                                on_done=self._attach_finished)

    def _attach_finished(self, code):
        failed = self._mark_failures()
        if code == 0 and not failed:
            return
        # Either way the uploader has already named the file and the reason;
        # these are the fallbacks for when it managed neither.
        total = len(self.steps.states)
        self._show_error(f"{failed} of {total} didn't attach." if failed and total
                         else "Nothing was attached.")

    # ── re-downloading ────────────────────────────────────────────────────────

    def _replay(self):
        run = self._selected()
        if run is None or self.runner.running():
            return
        device_type = run.type or scripts.default_type_for(run.host)
        if not device_type:
            QMessageBox.information(
                self, APP_TITLE,
                f"This run didn't record which services it pulled, and {run.host} has no "
                f"default set. Fetch it from the Fetch page, where you can choose.")
            return
        since, until = run.replay_window()
        argv, pretty = scripts.fetch_command(run.host, device_type, since=since, until=until,
                                             nickname=run.nick)
        if QMessageBox.question(
                self, "Re-download",
                f"Pull {since} → {until} from {run.host} again?\n\n$ {pretty}",
                QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok) != QMessageBox.Ok:
            return

        self._pending = dict(host=run.host, type=device_type, since=since, until=until,
                             nick=run.nick, ticket=run.ticket)
        self.console.clear()
        self.console.append_text(f"$ {pretty}\n\n")
        self._clear_error()
        self.replay_btn.setEnabled(False)
        self.stop_btn.show()
        self.win.set_busy(True, f"Re-downloading from {run.host}…")
        # The services this device normally pulls, so the circles are named
        # from the first frame. The script corrects any of them it disagrees
        # with as it reaches them.
        self._fetch_feed.start(
            [driver_label(s) for s in scripts.services_for(device_type)],
            "Connecting…")
        self.runner.start(argv, want_run_dir=True,
                          env_extra={"GL_SOURCE": "replay", "GL_PROGRESS": "1"})

    def _show_steps(self):
        self.steps.show()
        self.step.show()

    def _hide_steps(self):
        """A finished row of circles belongs to the run it was drawn for."""
        self.steps.hide()
        self.step.hide()
        self.step.setText("")
        self._clear_error()

    def _replay_output(self, text):
        plain = self._fetch_feed.feed(text)
        if plain:
            self.console.append_text(plain)

    def _replay_finished(self, code, run_dir):
        rest = self._fetch_feed.flush()
        if rest:
            self.console.append_text(rest + "\n")
        self._fetch_feed.done()
        self.console.flush()
        pending, self._pending = self._pending, None
        self.stop_btn.hide()
        self.replay_btn.setEnabled(True)
        if code != 0 or not run_dir or not pending:
            stopped = code == -1
            self.win.set_busy(False, "Re-download stopped." if stopped
                              else "Re-download failed.")
            if not stopped:
                self._show_error("The re-download didn't work.")
            return
        failed = self._mark_failures()
        if failed:
            # The folder landed and is worth keeping. Some of it is missing,
            # and that is the one thing worth saying out loud.
            self._show_error(f"{failed} of {len(self.steps.states)} services "
                             f"didn't come back. The rest were saved.",
                             tail=False)
        self.win.set_busy(False, f"Re-downloaded to {run_dir}")
        self.win.reload_history()
