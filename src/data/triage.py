"""
Reading a run the way someone who knows these logs would read it.

A run is about 12 MB of journald text and roughly 97% of it is DEBUG chatter
from status polling. Handing that to anything -- a person or a model -- is
useless. This walks it once and comes back with a few kilobytes: what was
running, what went wrong first, what followed, and which of the known failure
signatures showed up and how often.

Nothing here decides *why* something failed. It gathers the evidence and keeps
it honest: exact strings, real counts, real timestamps. The judgement happens
later, with this as its input, and anything that could not be established is
said plainly rather than guessed at.

Two things these logs give us for free, which is why so little work is needed:

  2026-12-03T09:41:54.894142-05:00 proto-0028-3725-007 \
      conductor-4.20.12-e3c0ce2[1132]: [WARN ] \
      <vital_host_shared::unix::problink_over_fd:302> socket_client: channel \
      queue overflow

Every line carries the build that wrote it -- `4.20.12-e3c0ce2`, where the
short hash resolves to an exact commit in device-sw -- and the module and line
number that raised it. So "which code did this" is a lookup, not a grep, and
there is no ambiguity about which of four identical warn! calls it was.
"""

import gzip
import os
import re
from collections import Counter, OrderedDict
from datetime import datetime

from data import archive

# ---------------------------------------------------------------------------
# Line format
#
#   <timestamp> <hostname> <process>[<pid>]: [<LEVEL>] <module:line> <message>
#
# The process name is `<component>[-<variant>]-<semver>-<hash>`. The variant is
# a real hardware personality on the drivers -- ch-driver-beta1,
# ht-driver-spinnaker, ht-driver-cx3 -- and is the only hardware revision these
# logs carry. On the conductor the same slot holds a build name
# (conductor-research, on most runs here), which is not a hardware difference
# and is reported separately so it cannot be read as one.

LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T[\d:.]+[+-]\d{2}:\d{2})\s+"
    r"(?P<host>\S+)\s+"
    r"(?P<proc>[A-Za-z0-9_-]+?)"
    r"-(?P<version>\d+\.\d+\.\d+)"
    r"-(?P<commit>[0-9a-f]{6,40})"
    r"\[(?P<pid>\d+)\]:\s+"
    r"\[(?P<level>[A-Za-z]+)\s*\]\s+"
    # Builds before about 4.13 logged no source location at all, and spelled
    # the level in lower case with wider padding: `[debug   ] fixture.x {...}`.
    # Those lines still carry counts, timings and the error text; what they
    # cannot give is a file and line to read device-sw at, and the pack says so
    # rather than quietly producing fewer signatures.
    r"(?:<(?P<module>[^>]+)>\s*)?"
    r"(?P<message>.*)$"
)

# The trailing :NNN on a module path is the line number in that file.
MODULE_RE = re.compile(r"^(?P<path>.+?):(?P<line>\d+)$")

LEVELS = ("ERROR", "WARN", "INFO", "DEBUG", "TRACE")
LOUD = ("ERROR", "WARN")

# journald's own notes, not log lines. One list, kept in archive, because the
# empty-run check and this parser have to agree on what counts as content --
# two copies of it would drift the first time journald words one differently.
JOURNALD_NOTE = tuple(n.decode() for n in archive.JOURNALD_NOTE)


def _is_journald_note(raw):
    text = raw.strip()
    return bool(text) and any(text.startswith(n) for n in JOURNALD_NOTE)


# ---------------------------------------------------------------------------
# Known signatures
#
# Straight from the team's own debugging notes. Each is an exact string from a
# real log -- never a paraphrase, because a paraphrase that drifts is worse
# than no match at all. `tells` is what the string means on its own; it is
# deliberately not a classification. Several of these are benign in isolation
# and only matter in combination, which is the next stage's job, not this one's.

class Signature:
    def __init__(self, key, needle, tells, where=""):
        self.key = key
        self.needle = needle          # matched literally, case-sensitively
        self.tells = tells
        self.where = where            # which log it is expected in, for context

    def matches(self, message):
        return self.needle in message


SIGNATURES = (
    # -- problink transport ------------------------------------------------
    Signature("channel_queue_overflow", "channel queue overflow",
              "A bounded consumer channel could not keep up with its producer. "
              "One is noise; a build-up before a fault is backpressure.",
              "conductor and driver"),
    Signature("buffer_overflow", "BufferError(Overflow)",
              "The driver-side outgoing send buffer overflowed. The other half "
              "of a channel-queue-overflow picture, seen from the far end.",
              "driver"),
    Signature("problink_fault", "problink fault",
              "The driver-to-conductor connection died.", "conductor"),
    Signature("subsystem_unrecoverable", "SubsystemUnrecoverableError",
              "A subsystem was declared unrecoverable and the run aborted.",
              "conductor"),
    Signature("problink_recv", "ProblinkRecv",
              "A receive on the problink transport failed.", "conductor"),
    Signature("firmware_info_timeout", "timed out while waiting for main firmware info",
              "problink was not running when the driver started.", "driver"),

    # -- driver and firmware ----------------------------------------------
    Signature("unexpected_firmware_response", "UnexpectedFirmwareResponse",
              "The driver got a message type it did not expect.", "driver"),
    Signature("io_expander_comms", "IoExpanderCommsFailed",
              "The detector I/O expander was unreachable.", "driver"),
    Signature("i2c_nack", "I2cWriteError(Nack)",
              "An I2C write was not acknowledged -- the device did not answer.",
              "firmware"),
    Signature("init_temp_control_failed", "init_temp_control_failed",
              "Firmware rejected temperature control at boot.", "firmware"),
    Signature("init_detector_io_expander_failed", "init_detector_io_expander_failed",
              "Firmware could not bring up the detector I/O expander at boot.",
              "firmware"),
    Signature("disc_temp_out_of_range", "DiscSensor(TempOutOfRange)",
              "The disc sensor read outside its allowed range at init.",
              "firmware"),
    Signature("max_capture_attempts", "reached max capture attempts",
              "A hardware capture retried to its limit, which can stall the "
              "IPC thread behind it.", "driver"),
    Signature("not_functional_gain", "not_functional_gain",
              "A detector gain command failed.", "firmware"),

    # -- motion and temperature -------------------------------------------
    Signature("move_timeout", "MoveTimeout",
              "A commanded move did not complete in time.", "firmware"),
    Signature("motor_velocity_timeout", "motor.velocity.timeout",
              "The motor never reached its acceptance window.", "firmware"),
    Signature("temp_watch_timeout", "TempWatchTimeout",
              "A temperature watch expired before reaching setpoint.",
              "conductor"),

    # -- orchestration ------------------------------------------------------
    Signature("execution_error", "ExecutionError",
              "A workflow step failed. After the first one these cascade, so "
              "only the earliest is informative.", "conductor"),
    Signature("driver_error_resp", "DriverErrorResp",
              "The driver returned an error to the conductor.", "conductor"),

    # -- gantry, recovery and run state -------------------------------------
    #
    # None of these are in the shared skill. They came out of a real proto-0028
    # run whose nine distinct errors matched exactly one known signature, which
    # is the argument for never trusting this list to be complete -- see
    # Pack.distinct_errors, which reports every error whether it matches here
    # or not.
    Signature("encoder_error_over_limit", "encoder_error_over_limit",
              "A motor's encoder error passed its allowed limit -- commanded "
              "and measured position had drifted too far apart.", "firmware"),
    Signature("gantry_cannot_home", "cannot home safely",
              "The gantry faulted while holding a disc or tip, so homing was "
              "refused rather than risk the payload.", "driver"),
    Signature("gantry_disabling", "gantry.controller.disabling",
              "The gantry controller disabled its drive.", "firmware"),
    Signature("recovery_failed", "recovery failed",
              "Automatic recovery was attempted and did not succeed.",
              "conductor"),
    Signature("self_recovery_failed", "selfRecoveryFailed",
              "The instrument entered the self-recovery-failed operating mode. "
              "This is the state the Remove Unrecoverable Flag command clears.",
              "conductor"),
    Signature("order_run_failed", "order run failed",
              "The order run as a whole was abandoned.", "conductor"),
    Signature("write_after_close", "write after close",
              "Something wrote to a connection that was already closed -- "
              "usually a consequence of a teardown elsewhere, not a cause.",
              "conductor"),

    # -- network and edge ---------------------------------------------------
    Signature("edge_probe_failed", "edge probe request failed",
              "The 3s edge probe (DNS plus connect) failed. Three in a row "
              "raise the N01001 modal, which is the modal working as designed.",
              "conductor"),
    Signature("internet_probe_failed", "internet probe request failed",
              "The internet probe failed -- tells NO_CONNECTIONS from NO_EDGE.",
              "conductor"),
)

SIGNATURES_BY_KEY = {s.key: s for s in SIGNATURES}

# Numbers, hex ids, timestamps and durations differ on every line and would
# make every message unique. Blanking them is what turns 2,000 warnings into
# "six distinct things, one of which happened 1,841 times".
NOISE_RE = (
    (re.compile(r"\b\d{4}-\d{2}-\d{2}T[\d:.]+(?:[+-]\d{2}:\d{2}|Z)?"), "<ts>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<hex>"),
    (re.compile(r"\b\d+(?:\.\d+)?(ms|us|ns|s)\b"), r"<dur>"),
    (re.compile(r"-?\b\d+\.\d+\b"), "<float>"),
    (re.compile(r"\b\d+\b"), "<n>"),
)

MAX_MESSAGE = 400          # one example line, trimmed; payloads run to kilobytes


def normalise(message):
    """A message with its varying parts blanked, so repeats group together."""
    out = message.strip()
    for pattern, repl in NOISE_RE:
        out = pattern.sub(repl, out)
    return out


def _open(path):
    """Run files are plain text until the archive gzips them."""
    if path.endswith(".gz"):
        return gzip.open(path, "rt", errors="replace")
    return open(path, "r", errors="replace")


def _parse_ts(text):
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


# ---------------------------------------------------------------------------


class Event:
    """One parsed log line, kept only when it is worth keeping."""

    __slots__ = ("ts", "level", "component", "variant", "version", "commit",
                 "module", "line_no", "message", "source")

    def __init__(self, **kw):
        for name in self.__slots__:
            setattr(self, name, kw.get(name))

    def where(self):
        """`conductor::http::probes:77` -- what the source lookup needs.

        Empty on pre-4.13 builds, which logged no source location.
        """
        if not self.module:
            return ""
        return f"{self.module}:{self.line_no}" if self.line_no else self.module

    def to_dict(self):
        return {"at": self.ts.isoformat() if self.ts else None,
                "level": self.level, "component": self.component,
                "at_source": self.where(),
                "message": self.message[:MAX_MESSAGE],
                "log": self.source}


class Build:
    """What was running: one entry per component in the run."""

    def __init__(self, component, variant, version, commit):
        self.component = component
        self.variant = variant
        self.version = version
        self.commit = commit
        self.lines = 0

    @property
    def name(self):
        return f"{self.component}-{self.variant}" if self.variant else self.component

    def to_dict(self):
        return {"component": self.component, "variant": self.variant,
                "version": self.version, "commit": self.commit,
                "lines": self.lines}


class Hit:
    """A signature, and every time it fired."""

    def __init__(self, signature):
        self.signature = signature
        self.count = 0
        self.first = None
        self.last = None
        self.components = Counter()
        self.sources = Counter()
        self.example = ""

    def add(self, event):
        self.count += 1
        if self.first is None or (event.ts and event.ts < self.first):
            self.first = event.ts
        if self.last is None or (event.ts and event.ts > self.last):
            self.last = event.ts
        if event.component:
            self.components[event.component] += 1
        self.sources[event.where()] += 1
        if not self.example:
            self.example = event.message[:MAX_MESSAGE]

    def span_seconds(self):
        if self.first and self.last:
            return (self.last - self.first).total_seconds()
        return 0.0

    def rate_per_minute(self):
        span = self.span_seconds()
        return (self.count / span * 60.0) if span > 0 else 0.0

    def to_dict(self):
        return {"key": self.signature.key, "string": self.signature.needle,
                "means": self.signature.tells, "count": self.count,
                "first": self.first.isoformat() if self.first else None,
                "last": self.last.isoformat() if self.last else None,
                "span_seconds": round(self.span_seconds(), 1),
                "per_minute": round(self.rate_per_minute(), 2),
                "components": dict(self.components),
                "raised_at": dict(self.sources),
                "example": self.example}


class Pack:
    """The evidence pack: what a run says about itself, small enough to read."""

    def __init__(self, run_path):
        self.run_path = run_path
        self.host = ""
        self.builds = OrderedDict()      # name -> Build
        self.hits = OrderedDict()        # key -> Hit
        self.errors = Counter()          # normalised ERROR -> count
        self.warnings = Counter()        # normalised WARN  -> count
        self.loud_example = {}           # normalised -> first Event seen
        self.loud_components = {}        # normalised -> Counter of components
        self.first_error = None
        self.later_errors = []
        self.started = None
        self.ended = None
        self.lines = 0
        self.unparsed = 0
        self.logs = []                   # (name, lines, bytes, parsed)
        self.empty = []
        self.notes = []                  # what could not be established
        self.stopped = False             # True when the walk was given up on

    # -- what was running ---------------------------------------------------

    def versions(self):
        """Distinct version-commit pairs. More than one is worth saying out loud."""
        seen = OrderedDict()
        for build in self.builds.values():
            seen.setdefault((build.version, build.commit), []).append(build.name)
        return seen

    def commit(self):
        """The commit to read device-sw at, when every component agrees."""
        versions = self.versions()
        return next(iter(versions))[1] if len(versions) == 1 else ""

    def hardware_variants(self):
        """Driver personalities -- `ch-driver` beta1, `ht-driver` spinnaker.

        These are genuine hardware differences and the nearest thing journald
        text carries to a revision: an `ht-driver-cx3` run and an
        `ht-driver-spinnaker` run are not the same instrument.
        """
        return {b.component: b.variant for b in self.builds.values()
                if b.variant and b.component.endswith("-driver")}

    def build_flavours(self):
        """Everything else -- `conductor-research` and the like.

        Deliberately kept apart from the hardware variants. `research` is on
        most conductor logs here; reporting it as a hardware revision would
        hand the next stage a difference that does not exist.
        """
        return {b.component: b.variant for b in self.builds.values()
                if b.variant and not b.component.endswith("-driver")}

    def variants(self):
        return {b.component: b.variant for b in self.builds.values() if b.variant}

    def duration_seconds(self):
        if self.started and self.ended:
            return (self.ended - self.started).total_seconds()
        return 0.0

    # -- the shape of the failure ------------------------------------------

    def cascade(self):
        """Errors after the first, with how long after it they arrived.

        The conductor fails every remaining step once one fails, so the list
        below is mostly consequence. It is here to be recognised and set aside,
        not to be read as twelve separate problems.
        """
        if not self.first_error or not self.first_error.ts:
            return []
        out = []
        for event in self.later_errors:
            if not event.ts:
                continue
            out.append({"after_seconds": round((event.ts - self.first_error.ts)
                                               .total_seconds(), 3),
                        **event.to_dict()})
        return out

    def matched(self):
        """Signatures that fired, most frequent first."""
        return sorted(self.hits.values(), key=lambda h: -h.count)

    def distinct_errors(self):
        """Every distinct ERROR message, numbers blanked. Never truncated.

        The signature list above will always be behind the hardware. On the run
        this was first tested against, nine distinct errors matched exactly one
        known signature -- so the complete list is what makes an unrecognised
        failure visible instead of silently absent.
        """
        return self.errors.most_common()

    def dominant(self, limit=10):
        """The loudest distinct WARN messages, numbers blanked."""
        return self.warnings.most_common(limit)

    def unmatched_errors(self):
        """Distinct errors that no signature recognised.

        This is the honest part of the pack: it says what the tool does not
        know about, rather than leaving the reader to assume the signature
        list covered everything.
        """
        out = []
        for message, count in self.distinct_errors():
            event = self.loud_example.get(message)
            raw = event.message if event else message
            if not any(s.matches(raw) for s in SIGNATURES):
                out.append({"message": message, "count": count,
                            "at_source": event.where() if event else ""})
        return out

    # -- output -------------------------------------------------------------

    def _census(self, message, count):
        event = self.loud_example.get(message)
        return {"message": message, "count": count,
                "at_source": event.where() if event else "",
                "components": dict(self.loud_components.get(message, {})),
                "component": self.who(message),
                "first": event.ts.isoformat() if event and event.ts else None}

    def who(self, message):
        """Which components raised this message, with counts when it is more
        than one. A single name against a count that spans two drivers reads
        as fact and is not one."""
        counts = self.loud_components.get(message)
        if not counts:
            return ""
        if len(counts) == 1:
            return next(iter(counts))
        return ", ".join(f"{name} {n}" for name, n in
                         sorted(counts.items(), key=lambda kv: -kv[1]))

    def to_dict(self):
        return {
            "run": os.path.basename(self.run_path),
            "run_path": self.run_path,
            "host": self.host,
            "started": self.started.isoformat() if self.started else None,
            "ended": self.ended.isoformat() if self.ended else None,
            "duration_seconds": round(self.duration_seconds(), 1),
            "lines": self.lines,
            "unparsed_lines": self.unparsed,
            "builds": [b.to_dict() for b in self.builds.values()],
            "hardware_variants": self.hardware_variants(),
            "build_flavours": self.build_flavours(),
            "version_agreement": len(self.versions()) == 1,
            "commit": self.commit(),
            "logs": [{"name": n, "lines": ln, "bytes": by, "parsed": p}
                     for n, ln, by, p in self.logs],
            "empty_logs": self.empty,
            "first_error": self.first_error.to_dict() if self.first_error else None,
            "cascade": self.cascade(),
            "signatures": [h.to_dict() for h in self.matched()],
            "distinct_errors": [self._census(m, c) for m, c in self.distinct_errors()],
            "dominant_warnings": [self._census(m, c) for m, c in self.dominant()],
            "unmatched_errors": self.unmatched_errors(),
            "notes": self.notes,
            "stopped": self.stopped,
        }


# ---------------------------------------------------------------------------


# Often enough to keep a progress bar honest, rarely enough that the check
# costs nothing: at roughly 160k lines a second, this is about four a second.
PROGRESS_EVERY = 40_000


def triage(run_path, max_cascade=25, on_progress=None, should_stop=None):
    """Walk every log in a run once and come back with the pack.

    The biggest run on the Mac this was written against is 2.5 GB and five
    million lines, and takes half a minute. That is long enough that the caller
    needs to be able to show progress and to give up, so both are offered:
    `on_progress(lines_so_far, file_index, file_count, name)` is called
    periodically, and `should_stop()` returning True ends the walk early.

    A stopped walk still returns its pack, marked `stopped`, because what it
    read is real -- but it says so, since an absent signature in a half-read
    run means nothing at all.
    """
    pack = Pack(run_path)
    if not run_path or not os.path.isdir(run_path):
        pack.notes.append(f"No run folder at {run_path}.")
        return pack

    names = sorted(f for f in os.listdir(run_path)
                   if f.endswith(".txt") or f.endswith(".txt.gz"))
    if not names:
        pack.notes.append("The folder holds no log files.")
        return pack

    errors = []
    for index, name in enumerate(names):
        path = os.path.join(run_path, name)
        size = os.path.getsize(path)
        lines = parsed = notes = blank = 0
        try:
            with _open(path) as handle:
                for raw in handle:
                    lines += 1
                    if lines % PROGRESS_EVERY == 0:
                        if on_progress:
                            on_progress(pack.lines + lines, index, len(names), name)
                        if should_stop and should_stop():
                            pack.stopped = True
                            break
                    if not raw.strip():
                        blank += 1
                        continue
                    if _is_journald_note(raw):
                        notes += 1
                        continue
                    event = _read_line(raw, name, pack)
                    if event is None:
                        continue
                    parsed += 1
                    if event.level == "ERROR":
                        errors.append(event)
        except OSError as exc:
            pack.notes.append(f"Could not read {name}: {exc}")
            continue

        pack.lines += lines
        pack.unparsed += lines - parsed - notes - blank
        pack.logs.append((name, lines, size, parsed))
        if pack.stopped:
            pack.notes.append(
                "Stopped before the whole run was read. What is here was really "
                "in the logs, but nothing can be concluded from a signature "
                "being absent.")
            break
        # Nothing but journald notes means the service logged nothing in the
        # window -- which is a finding, not an empty file to pass over.
        if parsed == 0:
            pack.empty.append(name)

    # The earliest error across every log, not just the conductor's -- a driver
    # often fails a beat before the conductor notices.
    errors.sort(key=lambda e: (e.ts is None, e.ts))
    if errors:
        pack.first_error = errors[0]
        pack.later_errors = errors[1:max_cascade + 1]
        if len(errors) > max_cascade + 1:
            pack.notes.append(
                f"{len(errors)} errors in all; the {max_cascade} after the "
                f"first are listed and the rest summarised by frequency.")

    if pack.empty and len(pack.empty) == len(pack.logs):
        pack.notes.append(
            "Every log in this run is empty -- journald had no entries for any "
            "service in the window fetched. There is nothing here to analyse: "
            "re-fetch over a window that covers the failure.")
    elif pack.empty:
        pack.notes.append(
            f"{len(pack.empty)} log(s) came back empty: {', '.join(pack.empty)}. "
            "That service may not have been running, or logged nothing in the "
            "window fetched.")
    if len(pack.versions()) > 1:
        pack.notes.append(
            "Components were running different builds -- see the table. Nothing "
            "below should be attributed to a version until that is explained.")
    sourced = sum(1 for h in pack.hits.values()
                  if any(k for k in h.sources if k))
    if pack.hits and not sourced:
        pack.notes.append(
            "These logs carry no source locations -- a build older than about "
            "4.13. Counts and error text are intact, but no line can be traced "
            "back to the code that raised it.")
    if not pack.first_error:
        pack.notes.append(
            "No ERROR-level line in the window fetched. Either the fault was "
            "outside it, or it was reported at WARN.")
    return pack


def _read_line(raw, source, pack):
    """Parse one line into the pack. Returns the Event, or None if it is prose."""
    match = LINE_RE.match(raw)
    if not match:
        # Continuation of a multi-line payload, or a journald notice. Neither
        # is evidence on its own.
        return None

    bits = match.groupdict()
    component, variant = _split_proc(bits["proc"])
    build = pack.builds.get(f"{component}-{variant}" if variant else component)
    if build is None:
        build = Build(component, variant, bits["version"], bits["commit"])
        pack.builds[build.name] = build
    build.lines += 1

    if not pack.host:
        pack.host = bits["host"]

    module, line_no = _split_module(bits["module"] or "")
    ts = _parse_ts(bits["ts"])
    if ts:
        if pack.started is None or ts < pack.started:
            pack.started = ts
        if pack.ended is None or ts > pack.ended:
            pack.ended = ts

    event = Event(ts=ts, level=bits["level"].strip().upper(), component=component,
                  variant=variant, version=bits["version"],
                  commit=bits["commit"], module=module, line_no=line_no,
                  message=bits["message"].strip(), source=source)

    message = event.message
    for signature in SIGNATURES:
        if signature.matches(message):
            hit = pack.hits.get(signature.key)
            if hit is None:
                hit = Hit(signature)
                pack.hits[signature.key] = hit
            hit.add(event)

    if event.level in LOUD:
        key = normalise(message)[:MAX_MESSAGE]
        bucket = pack.errors if event.level == "ERROR" else pack.warnings
        bucket[key] += 1
        pack.loud_example.setdefault(key, event)
        # Per message, not per example: the same warning raised by two drivers
        # was being credited entirely to whichever one logged it first.
        pack.loud_components.setdefault(key, Counter())[event.component] += 1

    return event


def _split_proc(proc):
    """Split a process name into component and variant.

    `ch-driver-beta1`   -> ("ch-driver", "beta1")      drawer personality
    `ht-driver-spinnaker` -> ("ht-driver", "spinnaker")
    `cc-ia-driver-cc`   -> ("cc-ia-driver", "cc")
    `conductor-research` -> ("conductor", "research")  build flavour

    The variant is the nearest thing these logs carry to a hardware revision,
    so it is kept rather than folded into the name.
    """
    head, sep, tail = proc.partition("-driver")
    if sep and head:
        return head + sep, tail.lstrip("-")
    if proc.startswith("conductor"):
        return "conductor", proc[len("conductor"):].lstrip("-")
    return proc, ""


def _split_module(module):
    match = MODULE_RE.match(module)
    if match:
        return match.group("path"), int(match.group("line"))
    return module, 0


# ---------------------------------------------------------------------------
# Rendering
#
# The pack is read by three audiences -- a model, the panel in the app, and
# whoever pastes it into a ticket -- so it renders once, as markdown, and all
# three get the same text. Nothing here interprets: no "this looks like", no
# severity, no ranking by suspicion. Counts, times, exact strings.


def _clock(ts):
    return ts.strftime("%H:%M:%S") if ts else "?"


def _render(pack, sources=None):
    """The pack as markdown. `sources` is optional.

    When the caller has a device-sw clone it passes {where: Location} from
    source.for_pack, and the first error and the cascade gain a file and a
    line of real code. Without it everything below is unchanged: a citation
    enriches the evidence, it is never what makes the evidence valid.
    """
    out = []
    add = out.append
    sources = sources or {}

    def cite(where):
        """` — host/shared/src/x.rs:302` when that is known, else nothing."""
        loc = sources.get(where)
        return f" — `{loc.cite()}`" if loc is not None and loc.found() else ""

    add(f"# Run {os.path.basename(pack.run_path)}")
    add("")
    add(f"- Instrument: `{pack.host or 'unknown'}`")
    if pack.started:
        add(f"- Window: {pack.started:%Y-%m-%d %H:%M:%S} to {_clock(pack.ended)} "
            f"({pack.duration_seconds():.0f}s)")
    add(f"- Parsed: {pack.lines:,} lines across {len(pack.logs)} logs"
        + (f", {pack.unparsed:,} unreadable" if pack.unparsed else ""))

    # -- what was running ---------------------------------------------------
    add("")
    add("## Build")
    add("")
    versions = pack.versions()
    if len(versions) == 1:
        (version, commit), names = next(iter(versions.items()))
        add(f"All components on **{version}-{commit}**.")
        hardware = pack.hardware_variants()
        if hardware:
            add("")
            add("Driver hardware variants: "
                + ", ".join(f"`{k}` {v}" for k, v in sorted(hardware.items())))
        flavours = pack.build_flavours()
        if flavours:
            add("")
            add("Build flavour: "
                + ", ".join(f"`{k}` {v}" for k, v in sorted(flavours.items()))
                + " — a build name, not a hardware difference.")
    else:
        add("**Components are on different builds.** Nothing below should be "
            "attributed to a version change until this is explained.")
        add("")
        add("| Build | Components |")
        add("|---|---|")
        for (version, commit), names in versions.items():
            add(f"| `{version}-{commit}` | {', '.join(names)} |")

    # -- the first failure --------------------------------------------------
    add("")
    add("## First error")
    add("")
    if pack.first_error:
        e = pack.first_error
        add(f"`{_clock(e.ts)}` **{e.component}** at `{e.where()}`{cite(e.where())}")
        add("")
        add("```")
        add(e.message[:MAX_MESSAGE])
        add("```")
        first_loc = sources.get(e.where())
        if first_loc is not None and first_loc.found():
            add("")
            add("The line that raised it:")
            add("")
            add("```rust")
            add(first_loc.text())
            add("```")
            if first_loc.is_target:
                add("")
                add(f"`{e.where()}` is a tracing target, not a module — these "
                    "lines are forwarded from elsewhere, so the file above is "
                    "where they are printed, not where the failure happened.")
            elif first_loc.inline_of:
                add("")
                add(f"`{first_loc.inline_of}` is written inline in that file, "
                    "so it has no file of its own.")
        cascade = pack.cascade()
        if cascade:
            add("")
            add(f"{len(cascade)} error(s) followed. A failed step fails every "
                "step after it, so these are consequence until shown otherwise.")
            add("")
            add("| +s | Component | Raised at | Message |")
            add("|---|---|---|---|")
            for item in cascade[:10]:
                msg = item["message"].split("{")[0].strip()[:70]
                add(f"| {item['after_seconds']:.3f} | {item['component']} | "
                    f"`{item['at_source']}`{cite(item['at_source'])} | {msg} |")
    else:
        add("No ERROR-level line in this window.")

    # -- signatures ---------------------------------------------------------
    matched = pack.matched()
    if matched:
        add("")
        add("## Known signatures")
        add("")
        add("| Signature | Count | Window | Components | Means |")
        add("|---|---|---|---|---|")
        for hit in matched:
            window = (f"{_clock(hit.first)}–{_clock(hit.last)} "
                      f"({hit.rate_per_minute():.1f}/min)"
                      if hit.span_seconds() > 1 else _clock(hit.first))
            comps = ", ".join(f"{k} {v}" for k, v in
                              sorted(hit.components.items(), key=lambda kv: -kv[1]))
            add(f"| `{hit.signature.needle}` | {hit.count} | {window} | {comps} "
                f"| {hit.signature.tells} |")

    # -- the complete error census -----------------------------------------
    errors = pack.distinct_errors()
    if errors:
        add("")
        add("## Every distinct error")
        add("")
        add("Numbers blanked so repeats group. This list is complete.")
        add("")
        add("| Count | Component | Raised at | Message |")
        add("|---|---|---|---|")
        for message, count in errors:
            event = pack.loud_example.get(message)
            where = event.where() if event else ""
            add(f"| {count} | {pack.who(message)} | "
                f"`{where}`{cite(where)} | {message[:110]} |")

    unmatched = pack.unmatched_errors()
    if unmatched:
        add("")
        add(f"**{len(unmatched)} of these match no known signature** — "
            "the signature list is not a complete description of this run.")

    warnings = pack.dominant()
    if warnings:
        add("")
        add("## Loudest warnings")
        add("")
        add("| Count | Component | Raised at | Message |")
        add("|---|---|---|---|")
        for message, count in warnings:
            event = pack.loud_example.get(message)
            where = event.where() if event else ""
            add(f"| {count} | {pack.who(message)} | "
                f"`{where}`{cite(where)} | {message[:110]} |")

    # -- what this cannot tell you -----------------------------------------
    add("")
    add("## Not established here")
    add("")
    for note in pack.notes:
        add(f"- {note}")
    add("- These logs cover only the window that was fetched. A cause outside "
        "it leaves no trace here.")
    add("- Journald text carries no hardware revision beyond the driver "
        "variants above, and no unit serial. The conductor's own suffix is a "
        "build name and says nothing about hardware.")
    if not pack.commit():
        add("- Components disagreed on build, so there is no single commit to "
            "read the source at.")
    if sources:
        unresolved = Counter(loc.missing for loc in sources.values()
                             if not loc.found() and loc.missing)
        for reason, count in unresolved.most_common():
            add(f"- {count} source location(s) could not be read: {reason}.")
    add("")
    return "\n".join(out)


Pack.to_markdown = _render
