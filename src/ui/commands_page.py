"""
The Commands page: the short list of things this app may do to a device.

The list comes with the app, so changing it in the repo and cutting a release
changes it for everyone. There is no place to type a command, so the only way to
add one is to edit a file — which means a new command is a decision someone made
on purpose, somewhere it can be read back. Editing is behind a passcode.

Every run shows the exact line and which device it goes to, and asks first. One
marked `danger` asks harder: a dialog naming the device, with a box to tick
before the button does anything.
"""

import os
import subprocess
import sys

from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt

from app_info import APP_TITLE
from data import commands, config, problink, scripts, services
from ui.common import Card, host_label, mono, pill, reveal, small, title
from ui.runner import ProcRunner
from ui.theme import AMBER, BORDER, INK, MUTED, SUBTLE
from ui.widgets import Console, PageHeader


class DangerDialog(QDialog):
    """The confirmation for a command that changes something on a device.

    A message box is too easy to click through for something with no undo, so
    this one names the device in the heading, shows the command as it will be
    sent, and keeps the button dead until the box is ticked.
    """

    def __init__(self, parent, cmd, host, target):
        super().__init__(parent)
        self.setWindowTitle(f"Run on {host}")
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)

        heading = QLabel(f"{cmd.label} on {host}")
        heading.setStyleSheet(f"font-size:18px; font-weight:700; color:{INK};")
        heading.setWordWrap(True)
        root.addWidget(heading)

        warning = QLabel(cmd.warning)
        warning.setWordWrap(True)
        warning.setStyleSheet("background:#FBE3E1; color:#A32D2D; border:1px solid #F3C4BF; "
                              "border-radius:8px; padding:10px 12px; font-weight:600;")
        root.addWidget(warning)

        if cmd.description:
            what = small(cmd.description, MUTED, 12)
            what.setWordWrap(True)
            root.addWidget(what)

        root.addWidget(small("THIS IS WHAT GETS SENT", SUBTLE, 11))
        line = mono(f"ssh {target}\n{cmd.command}", INK, 12)
        line.setWordWrap(True)
        line.setStyleSheet(line.styleSheet() +
                           f"background:#F4F2EC; border:1px solid {BORDER}; "
                           f"border-radius:8px; padding:10px 12px;")
        root.addWidget(line)

        # Not "changes data": the tick has to be true of a service stop as
        # well as of a delete, and someone ticking a box that misdescribes what
        # they are doing has confirmed nothing.
        self.agree = QCheckBox(f"I understand what this does to {host}")
        self.agree.toggled.connect(lambda on: self.run.setEnabled(on))
        root.addWidget(self.agree)

        buttons = QDialogButtonBox()
        cancel = buttons.addButton("Cancel", QDialogButtonBox.RejectRole)
        self.run = buttons.addButton(f"Run on {host}", QDialogButtonBox.AcceptRole)
        self.run.setObjectName("danger")
        self.run.setEnabled(False)
        self.run.setAutoDefault(False)
        # Return cancels. Nothing destructive should be one reflex keystroke away.
        cancel.setDefault(True)
        cancel.setAutoDefault(True)
        cancel.setFocus()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)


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
        edit_btn.setToolTip("Needs the admin passcode.")
        edit_btn.clicked.connect(self._edit_list)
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

        self.service_btns = []
        root.addWidget(self._services_card())

        self.problink_btns = []
        root.addWidget(self._problink_card())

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

    def _services_card(self):
        """The five services a fetch reads from, Restart above Stop.

        Deliberately not entries in commands.json: that list is for things
        somebody chose to add, and these are fixed -- the same five the fetch
        already knows. They are built as Command objects all the same, so a
        button here goes down exactly the path a listed command does and there
        is one answer to "what can this app send to a device".
        """
        card = Card("Services",
                    "Stop or restart what a fetch reads from. Restart also "
                    "starts a service that is stopped.")
        grid = QGridLayout()
        grid.setSpacing(8)
        grid.setContentsMargins(0, 4, 0, 0)

        for col, (service, cmds) in enumerate(services.all_commands()):
            name = small(services.short(service), SUBTLE, 11)
            name.setAlignment(Qt.AlignCenter)
            grid.addWidget(name, 0, col)
            for row, (action, cmd) in enumerate(zip(services.ACTIONS, cmds), 1):
                btn = QPushButton(services.VERB[action])
                # Red is kept for the one that leaves the device worse off than
                # it found it. Ten red buttons say nothing; one row of them says
                # which row to read twice. Both still open the same dialog --
                # the colour is a signal, the tick-box is the safeguard.
                if action == services.STOP:
                    btn.setObjectName("danger")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip(cmd.description)
                btn.clicked.connect(lambda _, c=cmd: self._run(c))
                grid.addWidget(btn, row, col)
                self.service_btns.append(btn)
            grid.setColumnStretch(col, 1)

        card.body.addLayout(grid)
        return card

    def _problink_card(self):
        """Which subsystem to problink into, and nothing else.

        Everything else on this page runs to completion and prints what the
        device said. This one is a prompt you sit at, so the app does the part
        that is identical every time and hands over a terminal.
        """
        card = Card("Problink",
                    "Opens a terminal already connected. Root on the device, "
                    "the right binary found, the port connected and init run.")
        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 4, 0, 0)

        for name in problink.names():
            btn = QPushButton(name)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumWidth(96)
            if problink.has_init(name):
                btn.setToolTip(f"Connect {problink.device(name)} and run "
                               f"{problink.init_script(name)}.")
            else:
                btn.setToolTip(f"Connect {problink.device(name)}. "
                               f"{name}'s init isn't automated yet.")
            btn.clicked.connect(lambda _, n=name: self._problink(n))
            row.addWidget(btn)
            self.problink_btns.append(btn)

        row.addStretch(1)
        card.body.addLayout(row)
        return card

    def _problink(self, subsystem):
        """Confirm, then hand the session to Terminal.

        Asked about even though nothing is destroyed: it becomes root on an
        instrument and runs init on a subsystem, and the lines it will type
        are worth seeing once before they are typed.
        """
        host = self.host.currentData()
        if not host:
            return

        lines = problink.repl_lines(subsystem)
        box = QMessageBox(self)
        box.setWindowTitle(f"Problink {subsystem} on {host}")
        box.setIcon(QMessageBox.Question)
        box.setText(f"Open a Problink session on {subsystem} at {host}?")
        detail = ("This opens a terminal, becomes root on the device, and runs:"
                  "\n\n    " + "\n    ".join(lines) + "\n")
        if not problink.has_init(subsystem):
            detail += (f"\n{subsystem} connects only — its init needs more than "
                       f"one line and isn't automated yet.\n")
        detail += "\nThe session is yours; close the window when you're done."
        box.setInformativeText(detail)
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText("Open the session")
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec_() != QMessageBox.Ok:
            return

        from ui import terminal
        ok, detail = terminal.run(
            problink.command(host, subsystem),
            problink.note(host, subsystem),
            shown=problink.shown(host, subsystem),
            done_note="Problink closed. Nothing here is still connected.")
        if not ok:
            QMessageBox.warning(self, APP_TITLE,
                                f"Couldn't open Terminal.\n\n{detail}")

    # ── filling it in ─────────────────────────────────────────────────────────

    def refresh(self):
        wanted = self.host.currentData()
        self.host.blockSignals(True)
        self.host.clear()
        for h in scripts.hosts():
            self.host.addItem(host_label(h), h)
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
        for btn in self.service_btns + self.problink_btns:
            btn.setEnabled(bool(host))
        cmds, note = commands.load()
        commands.mark_new(cmds, self.win.cfg)
        allowed = [c for c in cmds if c.allowed_on(host)] if host else cmds
        local = commands.local_count(allowed)
        if host:
            line = f"{len(allowed)} command{'s' if len(allowed) != 1 else ''} for {host}"
            line += "  ·  shared with everyone, updated with the app"
            if local:
                line += f"  ·  {local} added on this Mac"
            self.header.set_sub(line)
        else:
            self.header.set_sub("No devices to send to yet.")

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
        if not cmd.shared:
            head.addWidget(pill("this Mac only", "neutral"))
        if cmd.is_new:
            new = pill("new", "info")
            new.setToolTip("Added or changed since you last looked at this page.")
            head.addWidget(new)
        head.addStretch(1)
        run = QPushButton("Run")
        # The red button is the marker. It used to carry a "changes data" tag
        # beside the title as well, which said the same thing twice.
        run.setObjectName("danger" if cmd.danger else "primary")
        run.setToolTip("Changes data on the device. You'll be asked to confirm."
                       if cmd.danger else "")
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

    def hideEvent(self, event):
        """Leaving the page counts as having seen it, so the badges clear next time."""
        cmds, _ = commands.load()
        if commands.mark_seen(cmds, self.win.cfg):
            config.save(self.win.cfg)
        super().hideEvent(event)

    # ── running one ───────────────────────────────────────────────────────────

    def _run(self, cmd):
        host = self.host.currentData()
        if not host or self.runner.running():
            return
        target = scripts.ssh_target(host)
        if cmd.danger:
            if DangerDialog(self, cmd, host, target).exec_() != QDialog.Accepted:
                return
        else:
            box = QMessageBox(self)
            box.setWindowTitle("Run on " + host)
            box.setIcon(QMessageBox.Question)
            box.setText(f"Run “{cmd.label}” on {host}?")
            box.setInformativeText(f"This runs on {target}:\n\n    {cmd.command}\n")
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
        # BatchMode and ConnectTimeout live on Command.argv, where the argv is
        # ours: a device that isn't reachable should say so in ten seconds
        # rather than sit there with no terminal to ask for a password.
        self.runner.start(cmd.argv(host))

    def _finished(self, code, _run_dir):
        self.console.flush()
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

    def _edit_list(self):
        """Behind the passcode: open this Mac's additions file.

        The shared list lives in the app and can't be written here, which is the
        point — a command everyone gets should come from the repo and a release,
        not from whoever happened to open this dialog.
        """
        code, said_ok = QInputDialog.getText(
            self, "Admin passcode",
            "Editing the command list needs the admin passcode:",
            QLineEdit.Password)
        if not said_ok:
            return
        if not commands.check_code(code):
            QMessageBox.warning(self, APP_TITLE, "That isn't the passcode.")
            return

        commands.ensure_local_file()
        path = commands.LOCAL_FILE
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
            f"Opened {path}.\n\n"
            f"Anything you add there is for this Mac only, on top of the shared "
            f"list. Come back to this page afterwards — it re-reads both files "
            f"each time you open it.\n\n"
            f"To give a command to everyone, add it to commands.json in the repo "
            f"and cut a release. That file is what every copy of the app carries.")
