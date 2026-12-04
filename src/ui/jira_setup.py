"""
Setting up Jira without leaving the window.

This was the one step that dropped someone out of the app and into a terminal,
and it is the step most likely to be skipped -- skip it and ticket attachment,
the ticket cross-check and posting an analysis back all quietly stay off, with
nothing obviously broken to notice.

Three rules shaped what is here:

  The token never goes in an argument list. Every process on the machine can
  read one. It goes to the uploader on stdin, the same way the uploader hands
  it to curl.

  The uploader stays the only thing that writes the credential files. A window
  and a terminal setting this up two different ways is how the two drift, and
  `glj --setup` in a terminal keeps working exactly as it did.

  Nothing is saved until Jira has accepted it. A wrong token leaves a working
  setup alone, and a typo in the site, the email or the token comes back as
  itself rather than as a failed upload an hour later.
"""

import os
import subprocess

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QVBoxLayout)

from data import scripts
from ui.common import small, title
from ui.theme import ACCENT, MUTED, RED, SUBTLE

TOKENS_URL = "https://id.atlassian.com/manage-profile/security/api-tokens"
TIMEOUT = 45          # a real request to their site, not a local check


def saved_details():
    """Whatever is already on file, to fill the dialog in with.

    The token is deliberately not read: it is write-only as far as this window
    is concerned. Someone changing their details is given the two harmless
    fields back and types the token again.
    """
    site = email = ""
    try:
        with open(scripts.JIRA_CONF) as handle:
            for line in handle:
                key, _, value = line.strip().partition("=")
                if key == "JIRA_SITE":
                    site = value
                elif key == "JIRA_EMAIL":
                    email = value
    except OSError:
        pass
    return site, email


def save(site, email, token):
    """Hand the three to the uploader. Returns (ok, what it said)."""
    script = scripts.jira_script()
    if not script:
        return False, "The Jira uploader isn't installed on this Mac."
    try:
        done = subprocess.run(
            [script, "--save-credentials"],
            input=f"{site}\n{email}\n{token}\n",
            capture_output=True, text=True, timeout=TIMEOUT,
            env=dict(os.environ, GL_PROGRESS=""))
    except subprocess.TimeoutExpired:
        return False, f"{site or 'Jira'} didn't answer within {TIMEOUT} seconds."
    except OSError as problem:
        return False, str(problem)
    said = (done.stdout or "") + (done.stderr or "")
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    return done.returncode == 0, "\n".join(lines) or "It said nothing at all."


class JiraSetup(QDialog):
    """Site, email, token, and a real request to prove they work."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Set up Jira")
        self.setMinimumWidth(520)
        self.saved = False

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(10)

        root.addWidget(title("Set up Jira", 15))
        lede = small("Attaching a run to a ticket, reading what the ticket "
                     "says, and posting an analysis back all use these. They "
                     "are stored on this Mac, in a file only you can read.",
                     SUBTLE, 12)
        lede.setWordWrap(True)
        root.addWidget(lede)

        site, email = saved_details()
        self.site = self._field(root, "Jira site",
                                "vitalbio.atlassian.net", site)
        self.email = self._field(root, "Your Jira email",
                                 "you@vitalbio.com", email)
        self.token = self._field(root, "API token", "", "")
        # Not shown as it is typed, for the same reason the terminal doesn't:
        # a token on screen is a token in a screen share.
        self.token.setEchoMode(QLineEdit.Password)

        link = QLabel(f'<a href="{TOKENS_URL}" style="color:{ACCENT};">'
                      f'Create an API token</a>')
        link.setOpenExternalLinks(True)
        link.setStyleSheet("font-size:12px;")
        root.addWidget(link)

        self.note = small("", MUTED, 12)
        self.note.setWordWrap(True)
        root.addWidget(self.note)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.save_btn = QPushButton("Save and check")
        self.save_btn.setObjectName("primary")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        root.addLayout(row)

    def _field(self, root, label, placeholder, value):
        root.addWidget(small(label, MUTED, 11))
        box = QLineEdit(value)
        box.setPlaceholderText(placeholder)
        root.addWidget(box)
        return box

    # -- saving --------------------------------------------------------------

    def _save(self):
        site = self.site.text().strip()
        email = self.email.text().strip()
        token = self.token.text().strip()
        missing = [name for name, value in
                   (("the site", site), ("your email", email),
                    ("the token", token)) if not value]
        if missing:
            self._say("Still needs " + " and ".join(missing) + ".", ok=False)
            return

        self.save_btn.setEnabled(False)
        self._say(f"Asking {site} whether these work…", ok=None)
        from PyQt5.QtWidgets import QApplication
        QApplication.processEvents()
        try:
            ok, said = save(site, email, token)
        finally:
            self.save_btn.setEnabled(True)

        if ok:
            self.saved = True
            self.accept()
            return
        self._say(said, ok=False)

    def _say(self, text, ok):
        self.note.setText(text)
        colour = MUTED if ok is None else (ACCENT if ok else RED)
        self.note.setStyleSheet(f"color:{colour}; font-size:12px;")
