r"""
The logs off a ticket, when the ticket is all you have.

Half the time the run is already on this Mac, because the person fetching it
is the person reading it. The other half it is not: someone else pulled the
logs, attached them to the ticket and went home, and the person now asking
"what happened" has a key and nothing else. That used to be a manual download,
an unpack, and a folder chosen by hand, which is three chances to point the
analysis at the wrong thing.

Everything lands in a folder shaped the way `gl` writes one -- a flat folder
of `.txt` -- because that is what `triage` reads, and a second shape would be
a second set of bugs.

On trusting the contents: an attachment is a file a stranger uploaded. Jira
is not the author of it and neither is the person reading the ticket, so the
archives here are opened the way any untrusted archive should be. Every entry
is checked before it is written:

  * a path that escapes the destination is refused, not sanitised -- `../`
    and absolute paths are how an archive writes outside the folder you
    thought you were unpacking into, and a sanitised one is a guess about
    what the archive meant;
  * symlinks, hardlinks, devices and anything else that is not a plain file
    or directory are skipped, because a symlink in an archive is a way to
    make the *next* entry land somewhere else entirely;
  * the total is capped, so an archive that expands to fill the disk stops
    at the cap instead.

None of this is theoretical for a tool whose whole job is reading files other
people produced.
"""

import os
import shutil
import tarfile
import time
import zipfile

from data import ticket

ROOT = os.path.join(os.path.expanduser("~"), "LOGS_FROM_JIRA")

ARCHIVES = (".tar.gz", ".tgz", ".tar", ".zip", ".gz")
LOGS = (".txt", ".log")

# Caps for unpacking. The largest real run seen is 2.5 GB uncompressed, so
# this leaves plenty of room while still stopping an archive built to fill
# the disk.
MAX_TOTAL = 8 * 1024 ** 3
MAX_ENTRIES = 20000


def run_folder(key, when=None):
    stamp = time.strftime("%m-%d-%y" "T" "%H-%M-%S", when or time.localtime())
    return os.path.join(ROOT, key.upper(), stamp)


def collect(key, on_step=None, should_stop=None):
    """Every attachment on a ticket, unpacked into one run folder.

    (run_path, detail). A run_path with a detail is a partial success: some
    attachments arrived and some did not, which is worth reading rather than
    worth failing, because one unreadable screenshot should not stop an
    analysis of the four log files beside it.
    """
    def say(text):
        if on_step:
            on_step(text)

    key = ticket.key_from(key) or ""
    if not key:
        return "", "That doesn't look like a ticket key."

    items, detail = ticket.attachments(key)
    if detail:
        return "", detail
    if not items:
        return "", f"{key} has no attachments."

    run = run_folder(key)
    raw = os.path.join(run, "_attachments")
    os.makedirs(raw, exist_ok=True)

    problems = []
    got = 0
    for index, item in enumerate(items, 1):
        if should_stop and should_stop():
            problems.append("stopped before the rest were fetched")
            break
        name = _safe_name(item["filename"]) or f"attachment-{item['id']}"
        say(f"Downloading {name} ({index} of {len(items)})…")
        dest = os.path.join(raw, name)
        ok, why = ticket.download_attachment(item["id"], dest)
        if not ok:
            problems.append(f"{name}: {why}")
            continue
        got += 1
        say(f"Unpacking {name}…")
        problems += _unpack(dest, run)

    if not got:
        shutil.rmtree(run, ignore_errors=True)
        return "", "Nothing could be downloaded. " + " ".join(problems[:3])

    logs = [f for f in os.listdir(run) if f.endswith(".txt")]
    if not logs:
        return run, (f"{got} attachment(s) downloaded, but none of them held "
                     "log files this can read. They are in _attachments.")
    return run, ("; ".join(problems) if problems else "")


# ---------------------------------------------------------------------------


def _safe_name(name):
    """A filename and nothing else -- no folders, no climbing."""
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    if name in ("", ".", ".."):
        return ""
    return "".join(c for c in name if c not in '\0/')[:180]


def _unpack(path, run):
    """Get the log files out of one attachment and into the run folder."""
    lowered = path.lower()
    try:
        if lowered.endswith(".zip"):
            return _unzip(path, run)
        if lowered.endswith((".tar.gz", ".tgz", ".tar")):
            return _untar(path, run)
        if lowered.endswith(LOGS):
            shutil.copy2(path, os.path.join(run, _flat(os.path.basename(path))))
            return []
        if lowered.endswith(".gz"):
            return _ungz(path, run)
    except Exception as exc:                 # a bad archive is not a crash
        return [f"{os.path.basename(path)}: {type(exc).__name__}: {exc}"]
    return []                                # a screenshot, a PDF: kept, ignored


def _flat(name):
    """Log files land flat, since that is the shape triage reads."""
    return _safe_name(name) or "log.txt"


def _escapes(dest, name):
    """Would this entry be written outside `dest`?"""
    target = os.path.realpath(os.path.join(dest, name))
    root = os.path.realpath(dest)
    return not (target == root or target.startswith(root + os.sep))


def _untar(path, run):
    problems = []
    total = 0
    with tarfile.open(path) as archive:
        for count, member in enumerate(archive):
            if count > MAX_ENTRIES:
                problems.append(f"{os.path.basename(path)}: too many entries, "
                                "stopped unpacking")
                break
            if not member.isfile():
                # Directories are made as needed; a symlink, hardlink, fifo or
                # device in a log archive has no honest purpose.
                continue
            if member.name.startswith("/") or _escapes(run, member.name):
                problems.append(f"{os.path.basename(path)}: refused an entry "
                                f"that would write outside the folder "
                                f"({member.name[:60]})")
                continue
            total += max(0, member.size)
            if total > MAX_TOTAL:
                problems.append(f"{os.path.basename(path)}: stopped at "
                                f"{MAX_TOTAL // 1024 ** 3} GB unpacked")
                break
            if not member.name.lower().endswith(LOGS):
                continue
            source = archive.extractfile(member)
            if source is None:
                continue
            with source, open(os.path.join(run, _flat(member.name)), "wb") as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
    return problems


def _unzip(path, run):
    problems = []
    total = 0
    with zipfile.ZipFile(path) as archive:
        for count, info in enumerate(archive.infolist()):
            if count > MAX_ENTRIES:
                problems.append(f"{os.path.basename(path)}: too many entries, "
                                "stopped unpacking")
                break
            if info.is_dir():
                continue
            if info.filename.startswith("/") or _escapes(run, info.filename):
                problems.append(f"{os.path.basename(path)}: refused an entry "
                                f"that would write outside the folder "
                                f"({info.filename[:60]})")
                continue
            total += max(0, info.file_size)
            if total > MAX_TOTAL:
                problems.append(f"{os.path.basename(path)}: stopped at "
                                f"{MAX_TOTAL // 1024 ** 3} GB unpacked")
                break
            if not info.filename.lower().endswith(LOGS):
                continue
            with archive.open(info) as source, \
                    open(os.path.join(run, _flat(info.filename)), "wb") as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
    return problems


def _ungz(path, run):
    import gzip
    name = os.path.basename(path)[: -len(".gz")]
    if not name.lower().endswith(LOGS):
        name += ".txt"
    with gzip.open(path, "rb") as source, \
            open(os.path.join(run, _flat(name)), "wb") as out:
        shutil.copyfileobj(source, out, 1024 * 1024)
    return []
