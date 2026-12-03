"""
Keeping OLD_LOGS from eating the disk.

Journald text compresses about 34 times over, so the choice is never between
keeping logs and having space — it is only about how quickly you want to read
them. Runs are gzipped oldest first until what is left uncompressed fits under
a cap; everything stays where it was, under the same names, so the History page
and Finder show the same folders either way.

What is deliberately *not* here: deleting anything. Compression is enough by a
wide margin, and a tool that quietly removes someone's logs to save space is a
tool people stop trusting.
"""

import gzip
import os
import shutil

from data import scripts

SUFFIX = ".gz"
DEFAULT_CAP_GB = 5
CHUNK = 1 << 20


def old_logs_dir():
    return os.path.join(scripts.LOG_ROOT, scripts.ARCHIVE_DIR)


# ── measuring ─────────────────────────────────────────────────────────────────

def _run_dirs():
    """Every run folder under OLD_LOGS, as (path, newest mtime, size, compressible).

    Only LOGS_<date>/<host>/<stamp> is treated as a run. Anything else that ends
    up in there — a stray screenshot folder, say — is left alone entirely.
    """
    root = old_logs_dir()
    out = []
    try:
        days = sorted(d for d in os.listdir(root) if d.startswith("LOGS_"))
    except OSError:
        return out
    for day in days:
        day_path = os.path.join(root, day)
        if not os.path.isdir(day_path):
            continue
        try:
            hosts = sorted(os.listdir(day_path))
        except OSError:
            continue
        for host in hosts:
            host_path = os.path.join(day_path, host)
            if not os.path.isdir(host_path):
                continue
            try:
                stamps = sorted(os.listdir(host_path))
            except OSError:
                continue
            for stamp in stamps:
                run = os.path.join(host_path, stamp)
                if not os.path.isdir(run):
                    continue
                size, newest, plain = 0, 0.0, 0
                for name in os.listdir(run):
                    f = os.path.join(run, name)
                    try:
                        st = os.stat(f)
                    except OSError:
                        continue
                    size += st.st_size
                    newest = max(newest, st.st_mtime)
                    # An empty file gzips to about twenty bytes of header, which
                    # is worse than leaving it. 46 of them here say that matters.
                    if name.endswith(".txt") and st.st_size > 0:
                        plain += 1
                out.append({"path": run, "mtime": newest, "size": size, "plain": plain})
    return out


def total_size():
    """Everything under OLD_LOGS, run folders or not."""
    total = 0
    for dirpath, _, files in os.walk(old_logs_dir()):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return total


def disk_breakdown():
    """Plain text, compressed, and what the compressed part holds — across both
    today's logs and the archive.

    One implementation, because the Fetch page and Settings were otherwise free
    to disagree about what "size" means. OLD_LOGS sits inside the home folder,
    so the roots are listed explicitly rather than walked from the top: walking
    both counts the archive twice, which is a very easy mistake to make here.
    """
    roots = []
    try:
        roots += [os.path.join(scripts.LOG_ROOT, d) for d in os.listdir(scripts.LOG_ROOT)
                  if d.startswith("LOGS_")]
    except OSError:
        pass
    roots.append(old_logs_dir())

    plain = packed = held = 0
    for root in roots:
        for dirpath, _, files in os.walk(root):
            for name in files:
                path = os.path.join(dirpath, name)
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                if name.endswith(SUFFIX):
                    packed += size
                    held += original_size(path)
                else:
                    plain += size
    return {"plain": plain, "packed": packed, "held": held,
            "on_disk": plain + packed, "saved": max(0, held - packed)}


def summary(cap_bytes=None):
    """What Settings shows.

    `to_compress` is the number of runs a compaction would actually touch, not
    how far the total is over the cap. Those differ once the oldest runs are
    gzipped: the compressed ones still take a little room, so the total can sit
    a few hundred MB above the cap with nothing left to do about it. Reporting
    the gap would leave a button promising work that doesn't exist.
    """
    cap = cap_bytes if cap_bytes is not None else DEFAULT_CAP_GB * (1 << 30)
    runs = _run_dirs()
    return {"total": total_size(), "cap": cap, "runs": len(runs),
            "plain_runs": sum(1 for r in runs if r["plain"]),
            "plain_bytes": sum(r["size"] for r in runs if r["plain"]),
            "to_compress": len(plan(cap))}


# ── choosing what to squeeze ──────────────────────────────────────────────────

def plan(cap_bytes):
    """Run folders to compress, oldest first, to bring the total under the cap.

    Newest stays readable: the logs people actually open again are the recent
    ones, and those are the ones left as plain text.
    """
    runs = _run_dirs()
    total = total_size()
    if total <= cap_bytes:
        return []
    # Newest first, keeping them uncompressed until the budget runs out.
    runs.sort(key=lambda r: r["mtime"], reverse=True)
    kept = 0
    chosen = []
    for run in runs:
        if kept + run["size"] <= cap_bytes:
            kept += run["size"]
            continue
        if run["plain"]:
            chosen.append(run["path"])
    return chosen


# ── doing it ──────────────────────────────────────────────────────────────────

def compress_file(path):
    """Replace one .txt with .txt.gz. Returns bytes saved, or 0 if it didn't happen.

    The original goes only after the compressed copy is closed and in place, so
    an interruption costs a .part file and never the log.
    """
    target = path + SUFFIX
    part = target + ".part"
    try:
        before = os.path.getsize(path)
        with open(path, "rb") as src, gzip.open(part, "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst, CHUNK)
        os.replace(part, target)
        shutil.copystat(path, target)       # keep the timestamps History sorts by
        os.remove(path)
        return before - os.path.getsize(target)
    except OSError:
        for leftover in (part,):
            try:
                os.remove(leftover)
            except OSError:
                pass
        return 0


def compress_run(run_path):
    """Gzip every non-empty .txt in one run folder. Returns (files, bytes saved)."""
    done = saved = 0
    try:
        names = sorted(os.listdir(run_path))
    except OSError:
        return 0, 0
    for name in names:
        if not name.endswith(".txt"):
            continue
        path = os.path.join(run_path, name)
        try:
            if os.path.getsize(path) == 0:
                continue
        except OSError:
            continue
        freed = compress_file(path)
        if freed:
            done += 1
            saved += freed
    return done, saved


def compact(cap_bytes, should_stop=None, on_progress=None):
    """Compress oldest runs until OLD_LOGS fits under the cap.

    should_stop() lets a closing window cut it short; it stops between runs, so
    it never leaves one half done.
    """
    targets = plan(cap_bytes)
    runs = files = saved = 0
    for i, run_path in enumerate(targets):
        if should_stop and should_stop():
            break
        done, freed = compress_run(run_path)
        if done:
            runs += 1
            files += done
            saved += freed
        if on_progress:
            on_progress(i + 1, len(targets))
    return {"runs": runs, "files": files, "saved": saved, "planned": len(targets)}


# ── reading it back ───────────────────────────────────────────────────────────

def open_log(path):
    """Open a log file for reading as bytes, compressed or not."""
    return gzip.open(path, "rb") if path.endswith(SUFFIX) else open(path, "rb")


def original_size(path):
    """What a file holds once uncompressed.

    gzip records that in the last four bytes, so this costs a seek rather than a
    full decompression. It wraps at 4 GB, which no single log here approaches.
    """
    if not path.endswith(SUFFIX):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    try:
        with open(path, "rb") as fh:
            if os.path.getsize(path) < 4:
                return 0
            fh.seek(-4, os.SEEK_END)
            return int.from_bytes(fh.read(4), "little")
    except OSError:
        return 0


# journald prints its own notes into the output: `-- No entries --` when the
# window held nothing, and `-- Reboot --` or a `-- Logs begin at ... --` header
# around real content. None of them are log lines.
JOURNALD_NOTE = (b"-- No entries", b"-- Reboot --", b"-- Logs begin at",
                 b"-- Journal begins at")

# Enough to settle it. A file holding nothing but notes is a few dozen bytes;
# one line of a real log is already longer than that, so the first chunk always
# decides and a 2 GB log is never read to answer this.
PEEK = 4096


def holds_nothing(path):
    """True when a log file carries no log lines at all.

    Size is not the test. `-- No entries --` is sixteen bytes, so a service that
    logged nothing in the window produces a file that a size check calls
    perfectly healthy -- and a fetch where every service did that looks like it
    worked until somebody opens the folder.
    """
    if original_size(path) == 0:
        return True
    try:
        with open_log(path) as fh:
            head = fh.read(PEEK)
    except OSError:
        return False
    for raw in head.splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(line.startswith(note) for note in JOURNALD_NOTE):
            continue
        return False          # a real line: it holds something
    # Everything so far was a note. If there is more beyond the first chunk,
    # say it holds something rather than guess -- the wrong way round here
    # would hide a log that does have content.
    return len(head) < PEEK


def expand_run(run_path, dest_dir):
    """Write a plain-text copy of a run into dest_dir, for something that needs
    real files — attaching to Jira, say, where .gz would stop Jira previewing it."""
    os.makedirs(dest_dir, exist_ok=True)
    written = []
    try:
        names = sorted(os.listdir(run_path))
    except OSError:
        return written
    for name in names:
        src = os.path.join(run_path, name)
        if not os.path.isfile(src):
            continue
        out_name = name[: -len(SUFFIX)] if name.endswith(SUFFIX) else name
        out = os.path.join(dest_dir, out_name)
        try:
            with open_log(src) as fh, open(out, "wb") as dst:
                shutil.copyfileobj(fh, dst, CHUNK)
        except OSError:
            continue
        written.append(out)
    return written
