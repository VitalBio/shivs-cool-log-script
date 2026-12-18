"""
The Analysis page.

Today this shows the evidence pack: what a run says about itself, pulled out of
twelve megabytes of journald text in under a second. It does not say what went
wrong. That judgement comes later, from a model reading this same pack, and
until it exists the page is careful not to imply it already has an answer --
a tool that looks like it concluded something when it only counted things is
worse than one that plainly counted things.

The run comes from wherever the user was: History's Analyze button, or the one
next to Open folder after a fetch. Both land here with the run already chosen.
"""

import html
import os
import time

from PyQt5.QtCore import QObject, QRunnable, Qt, QThreadPool, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QTextBrowser, QVBoxLayout, QWidget)

from app_info import APP_TITLE, APP_VERSION
from data import analysis_setup, config, history, jira_logs
from data import reason, source, triage, worktree
from data import ticket as jira
from data.triage import _clock
from ui import report
from ui import common
from ui.common import Card, host_label
from ui.theme import BORDER, INK, MUTED, SUBTLE
from ui.widgets import PageHeader


# ---------------------------------------------------------------------------
# Off the UI thread
#
# A run is usually read in well under a second, but a compressed one that has
# to be decompressed first can take several. Freezing the window for that --
# even briefly, even rarely -- is the kind of thing people remember about an
# app, so it runs on the pool and reports back.

class Result:
    """Everything one press of Analyze produced.

    Bundled rather than added to the signal as it grows: the pack, the source
    citations and the ticket arrive together and are read together, and three
    of the four can be empty without the result being a failure. Only `error`
    means the run could not be read at all.
    """

    def __init__(self, pack=None, sources=None, issue=None, issue_error="",
                 verdict=None, error=""):
        self.pack = pack
        self.sources = sources or {}
        self.issue = issue              # a ticket.Ticket, when one was asked for
        self.issue_error = issue_error  # why not, when one was asked for
        self.verdict = verdict          # reason.Verdict -- what it all means
        self.error = error


class _Signals(QObject):
    done     = pyqtSignal(int, object)              # token, Result
    progress = pyqtSignal(int, int, int, int, str)  # token, lines, i, n, name


class _CheckoutSignals(QObject):
    done = pyqtSignal(str, str)          # path, detail


class CheckoutJob(QRunnable):
    """Put the build on disk, off the UI thread.

    Usually half a second, because the objects are already in the clone and a
    worktree is only a checkout. It is on the pool anyway for the case that is
    not: a build newer than the last fetch needs the network, and a window
    that stops answering for three minutes looks broken rather than busy.
    """

    def __init__(self, repo, version, commit):
        super().__init__()
        self.repo, self.version, self.commit = repo, version, commit
        self.signals = _CheckoutSignals()

    @pyqtSlot()
    def run(self):
        try:
            path, detail = worktree.ensure(self.repo, self.version, self.commit)
            if not path and not analysis_setup.has_commit(self.repo, self.commit):
                got, why = analysis_setup.fetch_commit(self.repo, self.commit)
                if got:
                    path, detail = worktree.ensure(self.repo, self.version,
                                                   self.commit)
                else:
                    detail = f"{detail} The fetch did not help: {why}."
        except Exception as exc:                     # never kill the pool
            path, detail = "", f"{type(exc).__name__}: {exc}"
        self.signals.done.emit(path, detail)


class _CollectSignals(QObject):
    step = pyqtSignal(str)
    done = pyqtSignal(str, str)          # run_path, detail


class CollectJob(QRunnable):
    """Pull a ticket's attachments down and unpack them, off the UI thread.

    Always off it: this is a network download of files someone else uploaded,
    and some of them are hundreds of megabytes.
    """

    def __init__(self, key):
        super().__init__()
        self.key = key
        self.signals = _CollectSignals()
        self._stop = False

    def cancel(self):
        self._stop = True

    @pyqtSlot()
    def run(self):
        try:
            run, detail = jira_logs.collect(
                self.key, on_step=self.signals.step.emit,
                should_stop=lambda: self._stop)
        except Exception as exc:                     # never kill the pool
            run, detail = "", f"{type(exc).__name__}: {exc}"
        self.signals.done.emit(run, detail)


class TriageJob(QRunnable):
    """One run, read on the pool.

    Carries a token so a result that arrives late can be told apart from the
    one the page is waiting for. The largest run here is 2.5 GB and takes half
    a minute -- long enough to start a second one and be shown the first one's
    findings under the second one's name.
    """

    def __init__(self, token, run_path, repo="", issue_key=""):
        super().__init__()
        self.token = token
        self.run_path = run_path
        self.repo = repo              # device-sw, or "" when it is switched off
        self.issue_key = issue_key    # a ticket to read alongside, or ""
        self.signals = _Signals()
        self._stop = False

    def cancel(self):
        self._stop = True

    @pyqtSlot()
    def run(self):
        try:
            pack = triage.triage(
                self.run_path,
                on_progress=lambda lines, i, n, name:
                    self.signals.progress.emit(self.token, lines, i, n, name),
                should_stop=lambda: self._stop)
        except Exception as exc:                     # never kill the pool
            self.signals.done.emit(
                self.token, Result(error=f"{type(exc).__name__}: {exc}"))
            return

        # Source resolution runs here too: it is a handful of short git reads,
        # a third of a second on a typical run, and doing it on the UI thread
        # would stutter the window for no reason. It is also allowed to fail
        # without taking the run down -- the evidence stands on its own, and a
        # citation is something added to it.
        sources = {}
        if self.repo and not self._stop:
            try:
                sources = source.for_pack(pack, self.repo)
            except Exception:
                sources = {}
        # The ticket is network, so it belongs off the UI thread too. It is
        # also the part most likely to fail -- a typo, a VPN, a ticket someone
        # cannot see -- and none of that should cost the run that was already
        # read. The failure is carried back and shown beside the evidence.
        issue = None
        issue_error = ""
        if self.issue_key and not self._stop:
            try:
                issue, issue_error = jira.fetch(self.issue_key)
            except Exception as exc:
                issue, issue_error = None, f"{type(exc).__name__}: {exc}"

        # And then the part that is actually the point. Reading a run only
        # rearranges errors someone could already have read themselves; the
        # reason to open this page is to be told what they mean, so asking is
        # not an extra step behind another button. It is the step.
        verdict = None
        if not self._stop:
            self.signals.progress.emit(self.token, -1, 0, 0, "")
            evidence = pack.to_markdown(sources=sources)
            if issue is not None:
                evidence = jira.to_markdown(issue, pack) + "\n---\n\n" + evidence
            verdict = reason.analyze(evidence, should_stop=lambda: self._stop)

        self.signals.done.emit(
            self.token, Result(pack, sources, issue, issue_error, verdict))


class _PostSignals(QObject):
    done = pyqtSignal(int, bool, str)               # token, ok, detail


class PostJob(QRunnable):
    """Put the findings on the ticket.

    The one thing in this app that changes something outside this Mac, so it
    only ever runs after the person has read the exact text and pressed Post.
    """

    def __init__(self, token, key, body):
        super().__init__()
        self.token = token
        self.key = key
        self.body = body
        self.signals = _PostSignals()

    @pyqtSlot()
    def run(self):
        try:
            ok, detail = jira.post_comment(self.key, self.body)
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.signals.done.emit(self.token, ok, detail)


# ---------------------------------------------------------------------------


class AnalysisPage(QWidget):

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.run = None
        self.pack = None
        self._checking_out = False
        self._collecting = False
        self._collect_job = None
        self.sources = {}          # where: Location, when device-sw is on
        self.issue = None          # a ticket.Ticket, when one was asked for
        self.issue_error = ""
        self.verdict = None        # reason.Verdict, once asked for
        self._posting = False
        self._show_evidence = False   # the pack is for checking, not reading
        self._post_token = 0       # posting is never disowned, only ignored
        self._busy = False
        self._token = 0            # which read the page is waiting for
        self._job = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)

        self.header = PageHeader("Analysis")
        self.header.sub.setText("Pick a run in History, or fetch one, and read what it says.")
        root.addWidget(self.header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        self.col = QVBoxLayout(inner)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(14)
        scroll.setWidget(inner)
        root.addWidget(scroll, 1)

        self.col.addWidget(self._subject_card())
        self.col.addWidget(self._result_card(), 1)
        self._show_empty()

    # -- the run, and what the user can add to it ---------------------------

    def _subject_card(self):
        card = Card("Run", "What is being read, and anything you can add that "
                           "the logs cannot say for themselves.")
        self.subject = QLabel("No run chosen yet.")
        self.subject.setStyleSheet(f"color:{INK}; font-size:13px; font-weight:600;")
        self.subject.setWordWrap(True)
        card.body.addWidget(self.subject)

        self.subject_sub = QLabel("")
        self.subject_sub.setStyleSheet(f"color:{SUBTLE}; font-size:12px;")
        self.subject_sub.setWordWrap(True)
        # It names the run's ticket, and a QLabel will happily render a link
        # it has not been told to open -- which looks exactly like the bug
        # this was meant to fix.
        self.subject_sub.setOpenExternalLinks(True)
        self.subject_sub.setTextInteractionFlags(Qt.TextBrowserInteraction)
        card.body.addWidget(self.subject_sub)

        card.body.addSpacing(4)
        form = QVBoxLayout()
        form.setSpacing(6)

        # Optional, both of them. The logs are the only thing this needs; the
        # symptom and the ticket widen what can be said, they do not gate it.
        form.addWidget(self._label("What went wrong, in your words (optional)"))
        self.symptom = QLineEdit()
        self.symptom.setPlaceholderText(
            "e.g. gantry missed the subsystem opening and the run aborted")
        form.addWidget(self.symptom)

        form.addSpacing(6)
        form.addWidget(self._label("Ticket (optional)"))
        self.ticket = QLineEdit()
        self.ticket.setPlaceholderText("V1P-6049, or a pasted link")
        form.addWidget(self.ticket)
        card.body.addLayout(form)

        card.body.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.run_btn = QPushButton("Analyze this run")
        self.run_btn.setObjectName("primary")
        self.run_btn.setCursor(Qt.PointingHandCursor)
        self.run_btn.clicked.connect(self._start)
        row.addWidget(self.run_btn)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stop)
        self.stop_btn.hide()
        row.addWidget(self.stop_btn)
        self.pick_btn = QPushButton("Choose in History")
        self.pick_btn.clicked.connect(lambda: self.win.show_page("history"))
        row.addWidget(self.pick_btn)
        self.from_ticket_btn = QPushButton("Get the logs from the ticket")
        self.from_ticket_btn.clicked.connect(self._from_ticket)
        row.addWidget(self.from_ticket_btn)
        row.addStretch(1)
        card.body.addLayout(row)
        return card

    def _label(self, text):
        label = QLabel(text)
        label.setStyleSheet(f"color:{MUTED}; font-size:11px; font-weight:600;")
        return label

    # -- what came back -----------------------------------------------------

    def _result_card(self):
        card = Card("What the logs say", "Counts, timings and the exact strings "
                                         "-- no interpretation.")
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color:{SUBTLE}; font-size:12px;")
        # The line that says a comment went up carries the link to it, and a
        # URL you have to retype is not a link.
        self.note.setOpenExternalLinks(True)
        self.note.setTextInteractionFlags(Qt.TextBrowserInteraction)
        card.body.addWidget(self.note)

        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(True)
        self.view.setMinimumHeight(360)
        self.view.setStyleSheet(
            f"QTextBrowser {{ border:1px solid {BORDER}; border-radius:8px; "
            f"padding:18px 20px; background:#FFFFFF; color:{INK}; }}")
        # Set as the app sets everything else. This was Menlo at 11pt, which
        # made a finding look like the log line next to it; monospace now
        # appears only around strings where the characters matter.
        font = QFont(report.sans())
        font.setPointSize(13)
        self.view.setFont(font)
        self.view.document().setDefaultStyleSheet(report.style())
        self.view.document().setDocumentMargin(0)
        card.body.addWidget(self.view, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.evidence_btn = QPushButton("Show the evidence")
        self.evidence_btn.clicked.connect(self._toggle_evidence)
        self.evidence_btn.setToolTip(
            "The counts, the error census and the log lines behind the "
            "finding — exactly what Claude was given.")
        row.addWidget(self.evidence_btn)
        self.post_btn = QPushButton("Post to ticket")
        self.post_btn.clicked.connect(self._post)
        row.addWidget(self.post_btn)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self._copy)
        row.addWidget(self.copy_btn)
        self.save_btn = QPushButton("Save next to the logs")
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        self.build_btn = QPushButton("Open the build")
        self.build_btn.clicked.connect(self._open_build)
        row.addWidget(self.build_btn)
        row.addStretch(1)
        card.body.addLayout(row)
        self.result_card = card
        return card

    # -- state --------------------------------------------------------------

    def _show_empty(self):
        self.view.setHtml(report.document(
            "Nothing analyzed yet.\n\n"
            "Choose a run in History and press **Analyze this run**, or fetch "
            "one and press **Analyze** beside Open folder."))
        self.note.setText("")
        self._set_enabled()

    def _set_enabled(self):
        has_run = self.run is not None and self.run.exists()
        self.run_btn.setEnabled(has_run and not self._busy)
        self.run_btn.setText("Working…" if self._busy else "Analyze this run")
        self.stop_btn.setVisible(self._busy)
        has_pack = self.pack is not None
        self.evidence_btn.setEnabled(has_pack)
        self.evidence_btn.setText("Hide the evidence" if self._show_evidence
                                  else "Show the evidence")
        self.copy_btn.setEnabled(has_pack)
        self.save_btn.setEnabled(has_pack and has_run)
        self._set_build_enabled()
        ready = jira.ready() and not self._collecting and not self._busy
        self.from_ticket_btn.setEnabled(ready)
        self.from_ticket_btn.setText("Reading the ticket…" if self._collecting
                                     else "Get the logs from the ticket")
        self.from_ticket_btn.setToolTip(
            "Download everything attached to the ticket above, unpack it and "
            "read it — for a run somebody else fetched."
            if jira.ready() else
            "Set up Jira in Settings to read logs off a ticket.")
        can_post = (self.issue is not None and self.verdict is not None
                    and self.verdict.ok and not self._posting)
        self.post_btn.setEnabled(can_post)
        self.post_btn.setText("Posting…" if self._posting else "Post to ticket")
        if self.issue is None:
            self.post_btn.setToolTip("Give a ticket above and read the run "
                                     "again to enable this.")
        elif self.verdict is None:
            self.post_btn.setToolTip("Ask Claude first — what gets posted is "
                                     "the findings, not the evidence pack.")
        else:
            self.post_btn.setToolTip(
                f"Shows you the exact comment, then posts it to "
                f"{self.issue.key} once you confirm.")

    def set_run(self, run, start=False):
        """Point the page at a run. `start` reads it straight away."""
        self.run = run
        self.pack = None
        self.sources = {}
        self.issue = None
        self.issue_error = ""
        self.verdict = None
        if run is None:
            self.subject.setText("No run chosen yet.")
            self.subject_sub.setText("")
            self._show_empty()
            return
        self.subject.setText(f"{host_label(run.host or '?')}  ·  "
                             f"{os.path.basename(run.run_dir)}")
        # This line is rich text as soon as the ticket in it is a link, so
        # every other piece of it is escaped rather than assumed harmless.
        bits = []
        if run.ticket:
            bits.append("on " + jira.linked_keys(run.ticket))
            if not self.ticket.text().strip():
                # A run can be attached to more than one ticket, and History
                # hands them over as one comma-separated string. The box takes
                # one; the rest stay visible in the line above it.
                keys = jira.keys_from(run.ticket)
                self.ticket.setText(keys[0] if keys else run.ticket)
        if run.exists():
            bits.append(html.escape(f"{len(run.files())} logs"))
            if run.compressed():
                bits.append(html.escape("compressed — it will be read as it "
                                        "is, nothing is unpacked"))
        else:
            bits.append(html.escape("the folder is gone from this Mac"))
        self.subject_sub.setText("  ·  ".join(bits))
        self._show_empty()
        if start and run.exists():
            self._start()

    # -- reading it ---------------------------------------------------------

    def _start(self):
        if self.run is None or not self.run.exists():
            return
        if self._busy:                      # pressing it again means "that one instead"
            self.stop()
        self._busy = True
        self.pack = None
        self.sources = {}
        self.issue = None
        self.issue_error = ""
        self.verdict = None
        self._token += 1
        self._set_enabled()
        self.note.setText("Reading…")
        self.view.setHtml("")
        self.win.set_busy(True, "Reading the run…")
        self._job = TriageJob(self._token, self.run.path(), repo=self._repo(),
                              issue_key=self.ticket.text().strip())
        self._job.signals.done.connect(self._finished)
        self._job.signals.progress.connect(self._progress)
        QThreadPool.globalInstance().start(self._job)

    def _progress(self, token, lines, index, count, name):
        if token != self._token:
            return
        if lines < 0:
            self.note.setText("Read. Asking Claude what it means — this is "
                              "the slow part, about half a minute.")
            self.win.set_busy(True, "Asking Claude…")
            return
        self.note.setText(f"Reading… {lines:,} lines so far "
                          f"({index + 1} of {count}: {name[:48]})")

    def _finished(self, token, result):
        if token != self._token:
            # A read the page is no longer waiting for. Letting it through
            # would show one run's findings under another run's name.
            return
        self._busy = False
        self._job = None
        self.win.set_busy(False, "")
        if result.error:
            self.note.setText("")
            self.view.setHtml(report.document(
                f"## Could not read the run\n\n```\n{result.error}\n```"))
            self._set_enabled()
            return

        pack = result.pack
        self.pack = pack
        self.sources = result.sources
        self.issue = result.issue
        self.issue_error = result.issue_error
        self.verdict = result.verdict
        self.view.setHtml(report.document(self._with_context(pack)))

        # One line, and it reports the analysis rather than the parse. What
        # was counted is in the report; what it cost is not, and people should
        # not have to guess at that.
        bits = []
        verdict = self.verdict
        if verdict is None:
            bits.append("read, but not analyzed")
        elif not verdict.ok:
            bits.append(f"Claude could not answer: {verdict.error}")
        else:
            bits.append(verdict.classification or "no classification")
            if verdict.unsupported:
                bits.append(f"{len(verdict.unsupported)} quotation(s) did not "
                            "check out against the logs")
            elif verdict.quoted:
                bits.append(f"all {verdict.quoted} quotations found in the logs")
            bits.append(f"{verdict.seconds:.0f}s"
                        + (f", ${verdict.cost:.2f}" if verdict.cost else ""))
        bits.append(f"{pack.lines:,} lines read")
        self.note.setText(" — ".join(bits) + ".")
        self._set_enabled()

    def _toggle_evidence(self):
        if self.pack is None:
            return
        self._show_evidence = not self._show_evidence
        self.view.setHtml(report.document(self._with_context(self.pack)))
        self._set_enabled()

    # -- posting -----------------------------------------------------------

    def _post(self):
        """Show the exact comment, then post it if the person says so.

        Nothing is sent until they have seen the text itself. A summary of
        what is about to be posted is not the same as the posting, and this is
        the only action here that other people will read.
        """
        if not (self.issue is not None and self.verdict is not None
                and self.verdict.ok) or self._posting:
            return
        run_name = os.path.basename(self.run.path()) if self.run else ""
        body = reason.for_ticket(self.verdict, self.pack, run_name,
                                 f"{APP_TITLE} {APP_VERSION}")
        if not body.strip():
            return
        if not self._confirm_post(body):
            return

        self._posting = True
        self._post_token += 1
        self._set_enabled()
        self.note.setText(f"Posting to {self.issue.key}…")
        job = PostJob(self._post_token, self.issue.key, body)
        job.signals.done.connect(self._posted)
        QThreadPool.globalInstance().start(job)

    def _confirm_post(self, body):
        from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QTextBrowser,
                                     QVBoxLayout)
        box = QDialog(self)
        box.setWindowTitle(f"Post to {self.issue.key}?")
        box.setMinimumSize(620, 520)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        warn = QLabel()
        warn.setWordWrap(True)
        if self.verdict.unsupported:
            warn.setText(
                f"<b>{len(self.verdict.unsupported)} quotation(s) in this "
                "answer could not be found in the logs.</b> They are listed "
                "in the comment below, so whoever reads the ticket sees the "
                "same caveat you do — but consider checking them before this "
                "goes on the record.")
            warn.setStyleSheet(f"color: {INK};")
        else:
            warn.setText(f"This will be added to <b>{self.issue.key}</b> as a "
                         "comment from you. Everyone watching the ticket will "
                         "see it.")
            warn.setStyleSheet(f"color: {MUTED};")
        lay.addWidget(warn)

        view = QTextBrowser()
        # The stylesheet has to be set before the html, or the document is
        # already laid out by the time it arrives and nothing changes.
        view.document().setDefaultStyleSheet(report.style())
        view.document().setDocumentMargin(0)
        view.setHtml(report.document(body))
        view.setOpenExternalLinks(True)
        lay.addWidget(view, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        post = buttons.addButton(f"Post to {self.issue.key}",
                                 QDialogButtonBox.AcceptRole)
        post.setDefault(False)
        buttons.rejected.connect(box.reject)
        buttons.accepted.connect(box.accept)
        lay.addWidget(buttons)
        return box.exec_() == QDialog.Accepted

    def _posted(self, token, ok, detail):
        if token != self._post_token:
            return
        self._posting = False
        self._set_enabled()
        if ok:
            where = (f'<a href="{detail}">{detail}</a>'
                     if detail.startswith("http") else html.escape(detail))
            self.note.setText(f"Posted to {html.escape(self.issue.key)}. {where}")
            self.win.toast.show_message(f"Posted to {self.issue.key}")
        else:
            self.note.setText(f"Not posted: {detail}")
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, APP_TITLE, detail)

    def _repo(self):
        """The device-sw clone, or "" -- the opt-in is checked here, once.

        Off by default and off for everyone who has not said they have the
        repo. The page works without it; findings then cite the log line
        rather than the code.
        """
        cfg = config.load()
        if not analysis_setup.device_sw_enabled(cfg):
            return ""
        path = analysis_setup.device_sw_path(cfg)
        ok, _ = analysis_setup.device_sw_state(path)
        return path if ok else ""

    # -- logs off a ticket ---------------------------------------------------

    def _from_ticket(self):
        key = jira.key_from(self.ticket.text().strip())
        if not key:
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, APP_TITLE,
                                "Put a ticket key in the Ticket box first — "
                                "V1P-6049, or a pasted link to it.")
            return
        self._collecting = True
        self._set_enabled()
        self.note.setText(f"Reading {key}…")
        job = CollectJob(key)
        job.signals.step.connect(self.note.setText)
        job.signals.done.connect(lambda run, detail, k=key:
                                 self._collected(k, run, detail))
        self._collect_job = job
        QThreadPool.globalInstance().start(job)

    def _collected(self, key, run_path, detail):
        self._collecting = False
        self._collect_job = None
        self._set_enabled()
        if not run_path:
            self.note.setText("")
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, APP_TITLE, detail or
                                f"Nothing could be read from {key}.")
            return
        # A run like any other from here on, so everything downstream -- the
        # evidence pack, the source lookup, Save next to the logs -- behaves
        # exactly as it does for a run fetched off a device.
        run = history.Run({"run_dir": run_path, "host": key,
                           "source": "jira", "ticket": key,
                           "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        self.set_run(run, start=True)
        if detail:
            self.note.setText(f"Some attachments were skipped — {detail}")

    # -- the build ----------------------------------------------------------

    def _build_of(self):
        """(version, commit) when the run names exactly one build, else ("","").

        Exactly one on purpose. A run whose components disagree about the
        build has no single answer to "open the code this came from", and
        picking one of them would be a guess presented as a fact -- the pack
        already flags that disagreement as something to look at.
        """
        if self.pack is None:
            return "", ""
        versions = self.pack.versions()
        if len(versions) != 1:
            return "", ""
        (version, commit), _ = next(iter(versions.items()))
        return version or "", commit or ""

    def _set_build_enabled(self):
        version, _ = self._build_of()
        repo = self._repo()
        ready = bool(repo and version and not self._checking_out)
        self.build_btn.setEnabled(ready)
        self.build_btn.setText("Checking out…" if self._checking_out
                               else "Open the build")
        if not repo:
            self.build_btn.setToolTip(
                "Turn on device-sw in Settings to open the code a run was "
                "built from.")
        elif not version:
            self.build_btn.setToolTip(
                "These logs name no single build, so there is no one version "
                "to open." if self.pack is not None else
                "Read a run first.")
        else:
            self.build_btn.setToolTip(
                f"Check out {version} in a folder of its own and show it in "
                "the Finder. Your own clone is not touched — not its branch, "
                "not anything uncommitted.")

    def _open_build(self):
        version, commit = self._build_of()
        repo = self._repo()
        if not (repo and version):
            return
        self._checking_out = True
        self._set_build_enabled()
        self.note.setText(f"Checking out {version}…")
        job = CheckoutJob(repo, version, commit)
        job.signals.done.connect(self._build_ready)
        QThreadPool.globalInstance().start(job)

    def _build_ready(self, path, detail):
        self._checking_out = False
        self._set_build_enabled()
        if path:
            self.note.setText(f"{os.path.basename(path)} — {detail}")
            common.reveal(path)
            return
        self.note.setText("")
        from PyQt5.QtWidgets import QMessageBox
        QMessageBox.warning(self, APP_TITLE, detail or
                            "That build could not be checked out.")

    def _with_context(self, pack, evidence=None):
        """What goes on screen: the finding, then enough context to place it.

        The evidence pack is what Claude read, and it is thousands of words of
        tables and log strings. Putting it on screen made the one thing worth
        reading -- what the failure was -- something you had to go looking
        for, past errors anyone could have read for themselves. So the finding
        leads, a handful of lines say which run and which build it came from,
        and the pack is behind a button for when somebody wants to check.
        """
        show = self._show_evidence if evidence is None else evidence
        out = []

        if self.verdict is not None:
            out.append(reason.to_markdown(self.verdict))
        elif self._busy:
            out.append("Reading…")
        else:
            out += ["## Not analyzed", "",
                    "The run was read, but nothing judged it. The evidence is "
                    "below.", ""]

        out += ["---", "", "### This run", ""] + self._context_lines(pack)

        if show:
            out += ["", "---", "",
                    "_Everything below was counted from the logs. This is what "
                    "Claude was given._", "",
                    pack.to_markdown(sources=self.sources)]
        return "\n".join(out)

    def _context_lines(self, pack):
        """Four or five lines saying what this is, instead of four tables."""
        lines = []
        where = [f"`{pack.host}`"] if pack.host else []
        versions = pack.versions()
        if len(versions) == 1:
            (version, commit), _ = next(iter(versions.items()))
            where.append(f"build `{version}-{commit}`")
        elif len(versions) > 1:
            where.append("**components on different builds**")
        if pack.started:
            where.append(f"{pack.started:%d %b %H:%M:%S}–{_clock(pack.ended)}"
                         f" ({pack.duration_seconds():.0f}s)")
        if where:
            lines.append("- " + " · ".join(where))

        counted = [f"{pack.lines:,} lines across {len(pack.logs)} logs"]
        errors = len(pack.distinct_errors())
        if errors:
            counted.append(f"{errors} distinct error(s)")
        cited = sum(1 for loc in self.sources.values() if loc.found())
        if cited:
            counted.append(f"{cited} traced to source")
        if pack.empty:
            counted.append(f"**{len(pack.empty)} log(s) came back empty**")
        lines.append("- " + " · ".join(counted))

        symptom = self.symptom.text().strip()
        if symptom:
            lines.append(f"- Reported symptom: *{symptom}*")

        key = self.ticket.text().strip()
        if self.issue is not None:
            notes = jira.cross_check(self.issue, pack)
            clashes = [n for n in notes if n.agrees is False]
            if clashes:
                lines.append(f"- **{self.issue.key} does not match these "
                             "logs:**")
                lines += [f"    - {n.text}" for n in clashes]
            else:
                # Named precisely. "Consistent with these logs" would claim
                # more than was checked: this compares the build and the
                # instrument, and says nothing about whether the symptom the
                # ticket describes is the failure in these logs.
                agreed = [n.topic for n in notes if n.agrees]
                tail = (f" · {' and '.join(agreed)} match" if agreed else
                        " · it states no build or instrument, so there was "
                        "nothing to check against the logs")
                lines.append(f"- {self.issue.key} — "
                             f"{self.issue.summary[:70]}{tail}")
            others = [k for k in jira.keys_from(self.ticket.text())
                      if k != self.issue.key]
            if others:
                lines.append("- Also attached to " + ", ".join(others)
                             + " — only the first was read.")
            if not self.issue.reproducible:
                lines.append("- The ticket does not say whether this "
                             "reproduces. Worth filling in.")
        elif self.issue_error:
            lines.append(f"- **Ticket {key or '(none)'} could not be read:** "
                         f"{self.issue_error} Nothing here was checked against "
                         "it.")
        return lines

    # -- taking it away -----------------------------------------------------

    def _copy(self):
        if not self.pack:
            return
        from PyQt5.QtWidgets import QApplication
        QApplication.clipboard().setText(
            self._with_context(self.pack, evidence=True))
        self.win.toast.show_message("Copied.")

    def _save(self):
        if not (self.pack and self.run and self.run.exists()):
            return
        # .md, so it is never mistaken for a log: the archive only compresses
        # .txt, and History only lists .txt as files of the run.
        path = os.path.join(self.run.path(), "analysis.md")
        try:
            with open(path, "w") as handle:
                handle.write(self._with_context(self.pack, evidence=True))
        except OSError as exc:
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(self, APP_TITLE, f"Couldn't write it: {exc}")
            return
        self.win.toast.show_message(f"Saved to {os.path.basename(path)}")

    # -- the page protocol --------------------------------------------------

    def refresh(self):
        if self.run is not None:
            self._set_enabled()

    def stop(self):
        """Give up on whatever is running. Closing the window calls this too."""
        if self._job is not None:
            self._job.cancel()
        self._token += 1                    # disown whatever it reports
        self._busy = False
        self._job = None
        self.win.set_busy(False, "")
        self._set_enabled()


def _human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"
