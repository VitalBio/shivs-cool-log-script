"""
The short list of commands this app is allowed to run on a device.

Two lists, read fresh every time the page opens:

  the shared one   commands.json, carried inside the app. Editing that file in
                   the repo and cutting a release is how a command reaches
                   everyone — there is no syncing to go wrong, because the app
                   simply reads whatever it was built with.

  local additions  ~/.gl_commands.json, this Mac only. Optional, usually absent.
                   An entry with the same id as a shared one replaces it here
                   and nowhere else.

The app offers these and nothing else. There is no free-text box, so a mis-click
can't invent a command; adding one means editing a file, which keeps the
decision somewhere it can be read back.

Editing is behind a passcode. That is a guard rail against a wrong click, not a
security boundary: the code is a constant in this file, so anyone who can open
the app bundle can read it. It exists to make editing deliberate.
"""

import hashlib, json, os, sys

from data import scripts

SHARED_NAME = "commands.json"
LOCAL_FILE = os.path.join(scripts.LOG_ROOT, ".gl_commands.json")

# Not a secret: see the note at the top of this file.
ADMIN_CODE = "admin"

# The red line in the confirmation. It was fixed text, written for the one
# command that existed when the dialog was built -- a SQL delete, where both
# halves of it are true. They are not true of everything: stopping a service
# changes no data, and Restart puts it back. A warning that overstates is read
# past, and then the one that doesn't is read past too.
DEFAULT_WARNING = "This changes data on the device. It cannot be undone."


def check_code(entered):
    return (entered or "").strip().lower() == ADMIN_CODE


def shared_path():
    """The shared list inside the app, or in the repo when run from source."""
    roots = [getattr(sys, "_MEIPASS", ""),
             os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                           "..", ".."))]
    for root in roots:
        path = os.path.join(root, SHARED_NAME)
        if root and os.path.exists(path):
            return path
    return ""


class Command:
    def __init__(self, rec, shared=True):
        self.id          = str(rec.get("id") or rec.get("label") or "")
        self.label       = str(rec.get("label") or self.id)
        self.description = str(rec.get("description") or "")
        self.command     = str(rec.get("command") or "")
        self.danger      = bool(rec.get("danger"))
        self.warning     = str(rec.get("warning") or DEFAULT_WARNING)
        self.hosts       = [str(h) for h in rec.get("hosts") or []]
        self.shared      = shared          # from the app, or added on this Mac
        self.is_new      = False           # set by mark_new(), for the badge

    def allowed_on(self, host):
        """An empty host list means every device; otherwise only the ones named."""
        return not self.hosts or host in self.hosts

    def valid(self):
        return bool(self.label and self.command)

    def argv(self, host):
        """ssh <target> <command> — one argv entry for the command, so the remote
        shell sees it exactly as written rather than re-split on spaces."""
        return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                "-o", "StrictHostKeyChecking=accept-new",
                scripts.ssh_target(host), self.command]

    def pretty(self, host):
        return f"ssh {scripts.ssh_target(host)} {self.command!r}"


def _read(path):
    """(records, error) from one command file. A missing file is not an error."""
    if not path or not os.path.exists(path):
        return [], ""
    try:
        with open(path) as fh:
            data = json.load(fh)
    except OSError as exc:
        return [], f"Can't read {path}: {exc}"
    except ValueError as exc:
        return [], f"{os.path.basename(path)} isn't valid JSON: {exc}"
    raw = data.get("commands") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        return [], f'{os.path.basename(path)} should hold a "commands" list.'
    return raw, ""


def _fingerprint(cmd):
    return (cmd.id, cmd.label, cmd.description, cmd.command, cmd.danger,
            cmd.warning, tuple(cmd.hosts))


def _digest(cmd):
    """A short hash of everything that matters, for spotting a changed command."""
    return hashlib.sha256(repr(_fingerprint(cmd)).encode()).hexdigest()[:16]


def load():
    """(commands, note). The shared list, with any local additions folded in."""
    out, notes, skipped = [], [], 0
    by_id = {}

    for path, shared in ((shared_path(), True), (LOCAL_FILE, False)):
        records, error = _read(path)
        if error:
            notes.append(error)
            continue
        for rec in records:
            if not isinstance(rec, dict):
                skipped += 1
                continue
            cmd = Command(rec, shared=shared)
            if not cmd.valid():
                skipped += 1
                continue
            if cmd.id in by_id:
                existing = out[by_id[cmd.id]]
                # A local copy that says exactly what the shared one says isn't an
                # override of anything — usually it's the seeded file an older
                # version left behind. Keep the shared entry, so it stays shared
                # and goes on tracking the app.
                if _fingerprint(existing) == _fingerprint(cmd):
                    continue
                out[by_id[cmd.id]] = cmd
            else:
                by_id[cmd.id] = len(out)
                out.append(cmd)

    if skipped:
        notes.append(f"{skipped} entr{'y was' if skipped == 1 else 'ies were'} skipped — "
                     f"each needs a label and a command.")
    if not shared_path():
        notes.append("The shared list is missing from this copy of the app.")
    return out, "  ".join(notes)


def local_count(commands):
    return sum(1 for c in commands if not c.shared)


# ── what has this Mac seen before ────────────────────────────────────────────
#
# The list can change without anyone here doing anything -- an app update now,
# and a live source later. Picking up a new button silently is the point, but
# picking up a *destructive* one without ever noticing is not, so a command this
# Mac hasn't seen before is marked until it has been looked at once.

SEEN_KEY = "commands_seen"


def mark_new(commands, cfg):
    """Set .is_new on anything added or changed since this Mac last looked.

    The first run marks nothing: everything is new then, and a page of "new"
    badges says less than none at all.
    """
    seen = cfg.get(SEEN_KEY)
    first_time = not isinstance(seen, dict)
    for cmd in commands:
        cmd.is_new = False if first_time else seen.get(cmd.id) != _digest(cmd)
    return commands


def mark_seen(commands, cfg):
    """Remember the list as it stands now. Returns True if that changed anything."""
    seen = cfg.get(SEEN_KEY)
    fresh = {c.id: _digest(c) for c in commands}
    if isinstance(seen, dict) and seen == fresh:
        return False
    cfg[SEEN_KEY] = fresh
    return True


def ensure_local_file():
    """Create ~/.gl_commands.json with a worked example, ready to edit."""
    if os.path.exists(LOCAL_FILE):
        return
    example = {
        "_comment": [
            "Commands for this Mac only. The shared list arrives with the app;",
            "anything here is added on top of it, and an entry whose id matches a",
            "shared one replaces that one here and nowhere else.",
            "",
            "To give a command to everyone, add it to commands.json in the repo",
            "and cut a release instead.",
        ],
        "commands": [],
    }
    try:
        with open(LOCAL_FILE, "w") as fh:
            json.dump(example, fh, indent=2)
            fh.write("\n")
    except OSError:
        pass


def tidy_stale_local():
    """Drop a local file left by an older version that only held the shipped list.

    Before the list was shared, every Mac got its own copy of the same three
    commands. Leaving those behind would show them as local overrides of
    themselves, and quietly pin them to what shipped back then.
    """
    records, error = _read(LOCAL_FILE)
    if error or not records:
        return False
    shared_records, _ = _read(shared_path())
    shipped = {(r.get("id"), r.get("command")) for r in shared_records
               if isinstance(r, dict)}
    mine = {(r.get("id"), r.get("command")) for r in records if isinstance(r, dict)}
    if not mine or not mine <= shipped:
        return False              # it has something of its own; leave it alone
    try:
        os.replace(LOCAL_FILE, LOCAL_FILE + ".replaced-by-shared-list")
    except OSError:
        return False
    return True
