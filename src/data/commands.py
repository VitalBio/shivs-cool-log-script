"""
The short list of commands this app is allowed to run on a device.

Everything runnable lives in ~/.gl_commands.json. The app offers those and
nothing else: there is no free-text box, so a mis-click can't invent a command.
Editing the file is how a new one gets added, which keeps the decision in a
reviewable place rather than in a text field.
"""

import json, os

from data import scripts

COMMANDS_FILE = os.path.join(scripts.LOG_ROOT, ".gl_commands.json")

# Seeded on first run. Shipped as a starting point, not a fixed list — the file
# is yours to edit, and the app re-reads it every time the page is opened.
DEFAULTS = [
    {
        "id": "remove-unrecoverable-flag",
        "label": "Remove Unrecoverable Flag",
        "description": "Clears conductor's recovery state, so the instrument stops "
                       "reporting itself as unrecoverable.",
        "command": 'db psql -c "delete from conductor.recovery_state;"',
        "danger": True,
        "hosts": [],
    },
    {
        "id": "conductor-status",
        "label": "Conductor status",
        "description": "Is conductor running, and since when?",
        "command": "systemctl status conductor-integrated.service --no-pager",
        "danger": False,
        "hosts": [],
    },
    {
        "id": "disk-free",
        "label": "Disk space",
        "description": "How full the device's disk is.",
        "command": "df -h /",
        "danger": False,
        "hosts": [],
    },
]


class Command:
    def __init__(self, rec):
        self.id          = str(rec.get("id") or rec.get("label") or "")
        self.label       = str(rec.get("label") or self.id)
        self.description = str(rec.get("description") or "")
        self.command     = str(rec.get("command") or "")
        self.danger      = bool(rec.get("danger"))
        self.hosts       = [str(h) for h in rec.get("hosts") or []]

    def allowed_on(self, host):
        """An empty host list means every device; otherwise only the ones named."""
        return not self.hosts or host in self.hosts

    def valid(self):
        return bool(self.label and self.command)

    def argv(self, host):
        """ssh <target> <command> — one argv entry for the command, so the remote
        shell sees it exactly as written rather than re-split on spaces."""
        return ["ssh", scripts.ssh_target(host), self.command]

    def pretty(self, host):
        return f"ssh {scripts.ssh_target(host)} {self.command!r}"


def ensure_file():
    """Write the starter file the first time, so the page is never empty."""
    if os.path.exists(COMMANDS_FILE):
        return
    try:
        with open(COMMANDS_FILE, "w") as fh:
            json.dump({"v": 1, "commands": DEFAULTS}, fh, indent=2)
            fh.write("\n")
    except OSError:
        pass


def load():
    """(commands, error). A broken file gives an error to show rather than a crash."""
    ensure_file()
    try:
        with open(COMMANDS_FILE) as fh:
            data = json.load(fh)
    except OSError as exc:
        return [], f"Can't read {COMMANDS_FILE}: {exc}"
    except ValueError as exc:
        return [], f"{COMMANDS_FILE} isn't valid JSON: {exc}"

    raw = data.get("commands") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        return [], f'{COMMANDS_FILE} should hold a "commands" list.'

    out, skipped = [], 0
    for rec in raw:
        if not isinstance(rec, dict):
            skipped += 1
            continue
        cmd = Command(rec)
        if cmd.valid():
            out.append(cmd)
        else:
            skipped += 1
    note = f"{skipped} entr{'y' if skipped == 1 else 'ies'} skipped — each needs a label and a command." \
        if skipped else ""
    return out, note
