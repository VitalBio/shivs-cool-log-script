"""
What was pulled, when, and where it went.

Every fetch appends one line to ~/.gl_history.jsonl — from this app and from `gl`
in the terminal alike, so the history is the whole picture and not just the part
that went through the UI.

The point of the file is the *absolute* window. "Last 10 minutes" asked at 1:30pm
is stored as 1:20pm–1:30pm, so asking for it again next week pulls that same ten
minutes rather than the last ten minutes of next week.
"""

import json
import os
import re
from datetime import datetime, timedelta

from data import archive, ticket, scripts

HISTORY_FILE = os.path.join(scripts.LOG_ROOT, ".gl_history.jsonl")

STAMP_FMT = "%m-%d-%yT%H-%M-%S"          # the run folder's name
ABS_FMT   = "%Y-%m-%d %H:%M:%S"          # what journalctl is given back
ISO_FMT   = "%Y-%m-%dT%H:%M:%S"          # what we store in the file

# "2026-12-01T14:12:03.123456-0500 cherry conductor[912]: …"
_LOG_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})")


def _strip_rpi(host):
    return host[len("rpi-"):] if host.startswith("rpi-") else host


def abs_window(minutes, now=None):
    """(since, until) as absolute local wall-clock strings for a "last N minutes" ask."""
    now = now or datetime.now()
    return (now - timedelta(minutes=int(minutes))).strftime(ABS_FMT), now.strftime(ABS_FMT)


# ── one run ───────────────────────────────────────────────────────────────────

class Run:
    """One fetch. Reads nothing from disk until something actually asks."""

    def __init__(self, rec):
        self.rec = rec
        self.run_dir = rec.get("run_dir") or rec.get("id") or ""
        self.host    = rec.get("host", "")
        # The folder and the file names drop an "rpi-" prefix; ssh still needs it.
        self.host_short = rec.get("host_short") or _strip_rpi(self.host)
        self.type    = rec.get("type", "")
        self.nick    = rec.get("nick", "")
        self.mode    = rec.get("mode", "minutes")
        self.minutes = rec.get("minutes")
        self.since   = rec.get("since", "")
        self.until   = rec.get("until", "")
        self.source  = rec.get("source", "cli")
        self.ticket  = rec.get("ticket", "")
        self._files  = None
        self._cover  = None

    # -- identity ------------------------------------------------------------

    @property
    def id(self):
        return self.run_dir

    @property
    def at(self):
        """When the fetch was asked for, as a datetime."""
        try:
            return datetime.strptime(self.rec["at"], ISO_FMT)
        except (KeyError, TypeError, ValueError):
            pass
        # No timestamp recorded (an old or backfilled line): take it from the folder name.
        stamp = os.path.basename(self.run_dir).split("_")[0]
        try:
            return datetime.strptime(stamp, STAMP_FMT)
        except ValueError:
            return datetime.fromtimestamp(0)

    @property
    def day(self):
        return self.at.date()

    # -- what landed on disk -------------------------------------------------

    def path(self):
        """The run folder, wherever it is now — yesterday's runs get moved to OLD_LOGS."""
        live = os.path.join(scripts.LOG_ROOT, self.run_dir)
        if os.path.isdir(live):
            return live
        archived = os.path.join(scripts.LOG_ROOT, scripts.ARCHIVE_DIR, self.run_dir)
        return archived if os.path.isdir(archived) else ""

    def exists(self):
        return bool(self.path())

    def files(self):
        """The log files, compressed or not. A gzipped run is still a run."""
        if self._files is None:
            root = self.path()
            self._files = sorted(
                os.path.join(root, f) for f in os.listdir(root)
                if f.endswith(".txt") or f.endswith(".txt" + archive.SUFFIX)
            ) if root else []
        return self._files

    def compressed(self):
        return any(f.endswith(archive.SUFFIX) for f in self.files())

    def size(self):
        """What it takes up on disk now."""
        return sum(os.path.getsize(f) for f in self.files() if os.path.exists(f))

    def original_size(self):
        """What it holds — the same as size() until it has been compressed."""
        return sum(archive.original_size(f) for f in self.files())

    def drivers(self):
        """"cc, conductor" — taken from the file names, which is how the menu does it."""
        out = []
        for f in self.files():
            name = os.path.basename(f)
            if name.endswith(archive.SUFFIX):
                name = name[: -len(archive.SUFFIX)]
            prefix = self.host_short + "_"
            name = name[len(prefix):] if name.startswith(prefix) else name
            name = name.split("_log_")[0]
            out.append(name[: -len("_driver")] if name.endswith("_driver") else name)
        return ", ".join(out)

    def empty_files(self):
        """Files that came back with nothing in them — usually a service that isn't running.

        Not a size check. journald writes `-- No entries --` when the window
        held nothing, which is sixteen bytes of perfectly healthy-looking file,
        so a run where every service logged nothing used to report as a clean
        fetch.
        """
        return [f for f in self.files()
                if os.path.exists(f) and archive.holds_nothing(f)]

    # -- the window the device actually gave us ------------------------------

    def coverage(self):
        """(first, last) timestamps seen in the logs, on the *device's* clock, or (None, None).

        This is the honest answer to "what is in these files", which can differ from
        the window asked for: the Mac's clock and the device's may not agree, and a
        quiet device simply has no line at the end of the window.

        Worked out once and then remembered in the history file. A gzip stream
        can't be seeked, so finding the last line of a compressed run means
        decompressing all of it — about a second for a big one, which is a lot
        to pay every time a row is clicked and nothing to pay once.
        """
        if self._cover is not None:
            return self._cover
        stored = self._stored_coverage()
        if stored is not None:
            self._cover = stored
            return self._cover

        first = last = None
        for f in self.files():
            a, b = _file_span(f)
            if a and (first is None or a < first):
                first = a
            if b and (last is None or b > last):
                last = b
        self._cover = (first, last)
        if self.files():        # don't record an answer for a folder that's gone
            set_coverage(self.run_dir, first, last)
        return self._cover

    def _stored_coverage(self):
        """What an earlier look recorded, or None if it was never looked at."""
        if "cover" not in self.rec:
            return None

        def parse(value):
            try:
                return datetime.strptime(value, ISO_FMT) if value else None
            except (TypeError, ValueError):
                return None

        first, last = self.rec["cover"]
        return parse(first), parse(last)

    def skew_minutes(self):
        """Roughly how far the device clock sits from this Mac's, or None if unknowable.

        Only meaningful for a "last N minutes" pull, where the window ended at the
        moment of the fetch, so the newest log line should be within a minute of it.
        """
        if self.mode != "minutes":
            return None
        _, last = self.coverage()
        if last is None:
            return None
        return (last - self.at).total_seconds() / 60.0

    # -- replaying -----------------------------------------------------------

    def replay_window(self):
        """(since, until) to hand back to `gl` — the stored absolute times."""
        if self.since and self.until:
            return self.since, self.until
        # A line written before absolute times were recorded: rebuild from the folder stamp.
        end = self.at
        start = end - timedelta(minutes=int(self.minutes or 10))
        return start.strftime(ABS_FMT), end.strftime(ABS_FMT)

    def describe_window(self):
        """(a short label, a line that fits in a table column)."""
        since, until = self.replay_window()
        label = f"{self.minutes} min" if self.mode == "minutes" and self.minutes else "range"
        return label, self.window_short()

    def window_short(self):
        """The window without the date, for a table whose rows already show it."""
        since, until = self.replay_window()
        try:
            a = datetime.strptime(since, ABS_FMT)
            b = datetime.strptime(until, ABS_FMT)
        except (TypeError, ValueError):
            return f"{since} → {until}"
        if a.date() == b.date() == self.day:
            return f"{a:%H:%M:%S} → {b:%H:%M:%S}"
        return self.window_label()

    def window_label(self):
        """"Nov 30  13:48:26 → 13:58:29", dropping the date on the far side when
        both ends fall on the same day, which is nearly always."""
        since, until = self.replay_window()
        try:
            a = datetime.strptime(since, ABS_FMT)
            b = datetime.strptime(until, ABS_FMT)
        except (TypeError, ValueError):
            return f"{since} → {until}"
        if a.date() == b.date():
            return f"{a:%b %-d}  {a:%H:%M:%S} → {b:%H:%M:%S}"
        return f"{a:%b %-d %H:%M} → {b:%b %-d %H:%M}"


def _file_span(path):
    """The first and last journald timestamps in one log file.

    For a plain file this seeks to the tail rather than reading it all. A gzip
    stream can't be seeked, so a compressed file is streamed — still cheap next
    to decompressing it to disk, and only done when a run's detail is opened.
    """
    try:
        if archive.holds_nothing(path):
            return None, None
        if path.endswith(archive.SUFFIX):
            first = last = None
            with archive.open_log(path) as fh:
                for raw in fh:
                    stamp = _stamp(raw.decode("utf-8", "replace"))
                    if stamp:
                        if first is None:
                            first = stamp
                        last = stamp
            return first, last
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            first = _stamp(fh.readline().decode("utf-8", "replace"))
            # The last line, by reading only the tail.
            fh.seek(max(0, size - 8192))
            tail = fh.read().decode("utf-8", "replace").splitlines()
            last = next((s for s in (_stamp(ln) for ln in reversed(tail)) if s), None)
        return first, last
    except (OSError, EOFError):
        return None, None


def _stamp(line):
    m = _LOG_LINE.match(line or "")
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)}", ABS_FMT)
    except ValueError:
        return None


# ── the file ──────────────────────────────────────────────────────────────────

def _append(rec):
    rec.setdefault("v", 1)
    try:
        with open(HISTORY_FILE, "a") as fh:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
    except OSError:
        pass


def record(host, device_type, mode, minutes, since, until, nickname, run_dir, source="ui"):
    """Note one fetch, for callers that aren't the fetch script itself.

    The script writes its own line for every run it does, from the terminal and
    from this app alike, so the app does not normally need this. It is here for
    a run made some other way, and it is harmless if both write: `load()` keeps
    the last line for a given run folder.
    """
    _append({"kind": "run", "at": datetime.now().strftime(ISO_FMT), "host": host,
             "host_short": _strip_rpi(host), "type": device_type, "mode": mode,
             "minutes": minutes, "since": since, "until": until, "nick": nickname,
             "run_dir": run_dir, "source": source})


def set_coverage(run_dir, first, last):
    """Remember what a run's files actually span, so they are read once.

    Appended like everything else here: nothing is rewritten, and a later line
    for the same run simply wins.
    """
    _append({"kind": "coverage", "run_dir": run_dir,
             "first": first.strftime(ISO_FMT) if first else "",
             "last": last.strftime(ISO_FMT) if last else ""})


def set_ticket(run_dir, key):
    """Note that a run was attached to a Jira ticket.

    The uploader writes this record itself when an attach succeeds, so the app
    calling it too put the same attach on file twice in two spellings. Kept
    for anything that genuinely has no script behind it, and normalised now so
    a second writer cannot disagree with the first.
    """
    key = ticket.key_from(key)
    if not key:
        return
    _append({"kind": "ticket", "at": datetime.now().strftime(ISO_FMT),
             "run_dir": run_dir, "ticket": key})


# What a nickname is allowed to be. The fetch script pastes it into every log
# filename, so it keeps to this set -- and a nickname typed here can end up
# there too, because re-downloading a run hands its nickname back to the
# script. One rule in one place, rather than two that agree until they don't.
NICK_OK = re.compile(r"[^A-Za-z0-9._-]")
NICK_MAX = 60


def clean_nick(text):
    """A nickname the fetch script would also accept."""
    return NICK_OK.sub("_", (text or "").strip())[:NICK_MAX].strip("_")


def set_nick(run_dir, nickname):
    """Rename a run's label. Nothing else about the run changes.

    The timestamp, the window, the device and the folder on disk are what the
    run *is*; the nickname is what you called it, and it is the only part of a
    run worth being able to change afterwards -- usually because what the run
    turned out to show is not what you went looking for.

    Appended like every other change here. Two processes write this file --
    this app and `gl` in a terminal -- so rewriting it to edit one field is a
    good way to lose a run that was recorded while we were busy.
    """
    if not run_dir:
        return ""
    nickname = clean_nick(nickname)
    _append({"kind": "nick", "at": datetime.now().strftime(ISO_FMT),
             "run_dir": run_dir, "nick": nickname})
    return nickname


def _read_lines():
    try:
        with open(HISTORY_FILE) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue            # a half-written line; skip it rather than stop
    except OSError:
        return


def load():
    """Every run, newest first, with its ticket folded in."""
    runs, tickets, covers, nicks = {}, {}, {}, {}
    for rec in _read_lines():
        kind = rec.get("kind", "run")
        key = rec.get("run_dir") or rec.get("id")
        if not key:
            continue
        if kind == "ticket":
            # Folded on the key rather than on the text. The uploader records
            # the normalised key and older versions of this app recorded
            # whatever was typed, so the same attach can be on file twice --
            # once as `V1P-6049`, once as its URL. Comparing the raw strings
            # kept both and joined them with a comma, which is not a ticket.
            # The log is append-only, so this is fixed on the way out and no
            # history is rewritten.
            tickets.setdefault(key, [])
            for found in ticket.keys_from(rec.get("ticket", "")):
                if found not in tickets[key]:
                    tickets[key].append(found)
        elif kind == "coverage":
            covers[key] = (rec.get("first", ""), rec.get("last", ""))
        elif kind == "nick":
            # Stored even when empty: clearing a nickname is a rename too, and
            # `nicks.get(key) or rec["nick"]` would quietly undo it.
            nicks[key] = rec.get("nick", "")
        else:
            runs[key] = rec            # a later line for the same run wins
    out = []
    for key, rec in runs.items():
        rec = dict(rec, ticket=", ".join(tickets.get(key, [])))
        if key in nicks:
            rec["nick"] = nicks[key]       # the last rename wins
        if key in covers:
            rec["cover"] = covers[key]
        out.append(Run(rec))
    out.sort(key=lambda r: r.at, reverse=True)
    return out


def warm_coverage(runs, should_stop=None):
    """Work out and remember the span of every compressed run that hasn't one.

    A compressed run costs about a second to read the first time. Doing them in
    the background after a compaction means nobody meets that second by clicking
    a row. Plain runs are skipped: seeking to their tail is already instant.
    """
    done = 0
    for run in runs:
        if should_stop and should_stop():
            break
        if run.rec.get("cover") or not run.exists() or not run.compressed():
            continue
        run.coverage()              # computes, and records what it found
        done += 1
    return done


def days_with_runs(runs):
    return {r.day for r in runs}


def filter_runs(runs, day=None, month=None, host=None, text=""):
    """Narrow the list for the calendar and the search box."""
    out = runs
    if day:
        out = [r for r in out if r.day == day]
    elif month:
        out = [r for r in out if (r.day.year, r.day.month) == (month.year, month.month)]
    if host:
        out = [r for r in out if r.host == host]
    if text:
        t = text.lower()
        out = [r for r in out if t in r.host.lower() or t in r.type.lower()
               or t in (r.ticket or "").lower() or t in (r.nick or "").lower()]
    return out


# ── picking up runs the history file never saw ────────────────────────────────

def backfill():
    """Add folders that exist on disk but aren't in the file yet.

    Runs made before this version, or by a copy of `gl` too old to write history,
    would otherwise be invisible. Their window is reconstructed from the log
    timestamps, which is the device's own record of what it handed over.
    """
    known = {r.run_dir for r in load()}
    added = 0
    for root, prefix in ((scripts.LOG_ROOT, ""),
                         (os.path.join(scripts.LOG_ROOT, scripts.ARCHIVE_DIR), "")):
        if not os.path.isdir(root):
            continue
        for day_dir in sorted(os.listdir(root)):
            if not day_dir.startswith("LOGS_"):
                continue
            day_path = os.path.join(root, day_dir)
            if not os.path.isdir(day_path):
                continue
            for host in sorted(os.listdir(day_path)):
                host_path = os.path.join(day_path, host)
                if not os.path.isdir(host_path):
                    continue
                for stamp in sorted(os.listdir(host_path)):
                    run_dir = f"{day_dir}/{host}/{stamp}"
                    if run_dir in known or not os.path.isdir(os.path.join(host_path, stamp)):
                        continue
                    added += _backfill_one(run_dir, host, stamp)
                    known.add(run_dir)
    return added


def _backfill_one(run_dir, host, stamp):
    base, _, nick = stamp.partition("_")
    try:
        at = datetime.strptime(base, STAMP_FMT)
    except ValueError:
        return 0
    run = Run({"run_dir": run_dir, "host": host, "host_short": host, "nick": nick,
               "at": at.strftime(ISO_FMT), "mode": "range", "source": "found"})
    first, last = run.coverage()
    if first and last:
        since, until = first.strftime(ABS_FMT), last.strftime(ABS_FMT)
    else:
        # Nothing in the files to go on. Ten minutes is the script's own default.
        since, until = abs_window(10, at)
    _append({"kind": "run", "at": at.strftime(ISO_FMT), "host": host, "host_short": host,
             "type": "", "mode": "range", "minutes": None, "since": since, "until": until,
             "nick": nick, "run_dir": run_dir, "source": "found"})
    return 1
