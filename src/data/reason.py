r"""
Turning the evidence pack into a judgement, and checking it afterwards.

Everything up to here counts things. This is the one part that decides what
the counts mean, which makes it the one part that can be confidently wrong --
so it is built to be checkable rather than trusted. Two things follow from
that.

The model is given the pack and nothing else. No tools, no repo, no network.
Whatever it cites has to come from text that was measured, which makes the
answer verifiable: `verify()` reads every backticked span out of the reply and
asks whether that string is actually in the evidence. A quoted error that
appears nowhere in the logs is the failure mode that matters here -- it reads
exactly like the real thing -- and it is the one thing an automated check can
reliably catch.

The classification table, the two key distinctions and the failure patterns
below are from the team's own analysis skill, condensed. The gathering half of
that skill (browser, downloads, Slack) is what this app already did, so what
is left is the reasoning.

On cost: the CLI's cached preamble dominates a call like this. Overriding the
system prompt to shrink it makes things worse, not better -- measured at
$0.28 against $0.08, because a custom prompt misses the shared cache. So the
default prompt is left alone and everything goes in the instruction.
"""

import json
import re
import time

from data import analysis_setup

# What the answer has to look like. The compact form is a standing preference
# of the team's, arrived at by comparison: the long multi-section writeup was
# judged worse for a ticket. Nobody reads a wall of text under a bug.
FORMAT = """\
**Root cause: <the cause in a few words> (<SW/FW/Driver/HW/Network/Not \
determined>). <one sentence on what that means>.**

- <key log evidence: counts, time span, exact error strings>
- <code reference: file path and line, where the pack gives one>
- <corroborating or contradicting evidence from the ticket>
- **Unverified:** <what this evidence cannot settle, and why>

**Next steps**
- <action>
- <action>"""

RULES = """\
| Class | What points to it |
|---|---|
| HW | Sensor out of range with no stimulus; I2C NACK at init; a motor that \
cannot reach target RPM on one unit while others on the same build pass; \
optical data missing because the I/O expander failed; failures that follow \
one unit across software versions |
| FW | A firmware init check failing at boot; firmware rejecting commands \
with InitError; a failure specific to one firmware version on identical \
hardware |
| Driver | UnexpectedFirmwareResponse; driver-level message parsing failing; \
communication-layer errors with no matching firmware-side fault |
| SW | Test logic or acceptance criteria wrong; behaviour introduced in a \
version that affects every unit equally; undersized buffers or queues in the \
driver-to-conductor messaging layer that cannot absorb a legitimate data rate |
| Network/env | Device logs clean but conductor-to-edge calls fail or time \
out; slow DNS, VPN or office network; the same signature across several \
instruments |

Two distinctions that are easy to get backwards:

- New firmware that adds an early-exit guard, catching at boot a fault older
  firmware tolerated, has not caused anything. The root cause is still the
  hardware; the guard surfaced it earlier. Say so explicitly.
- A fault on a fraction of runs with no correlation to a unit, where the same
  operation succeeded repeatedly before failing, points to a timing or
  backpressure race in software rather than a deterministic hardware defect.

Signatures worth recognising:

- `channel queue overflow` building up before a `problink fault` /
  SubsystemUnrecoverableError is conductor-side consumer backpressure. The
  driver-side counterpart is `BufferError(Overflow)` on a socket_client or
  socket_listener line. Both ends of the same connection, same timestamp.
  Whether that is a sizing defect (SW) or a stalled hardware call
  (HW/Driver) depends on which side stalled -- the top-level error shape is
  the same either way, so do not conclude from it alone.
- `edge probe request failed` every 10s with no `internet probe request
  failed` is the 3s probe timeout covering DNS and connect. Three consecutive
  failures raise the GUI's N01001 modal, which is working as designed. A
  failing edge probe on an otherwise healthy device is usually network or DNS.
- `timed out while waiting for main firmware info` at the start of every
  session is problink not starting on boot: a configuration problem, separate
  from any hardware fault in the same run, and fixing it fixes nothing else.
- A disc reading 38-45C with the heater off and a setpoint near -105C is the
  thermal assembly or the disc sensor.
- `app.init_detector_io_expander_failed` with `I2cWriteError(Nack)` takes out
  every detector gain command and leaves optical analysis `missing` while
  motor and heater still pass -- they do not use that I2C expander."""

INSTRUCTION = """\
You are reading an evidence pack produced from the logs of one run of a \
VitalOne instrument. Everything in it was counted from those logs, except any \
section marked as reported -- a symptom someone typed, or fields copied from a \
Jira ticket. Treat the reported parts as claims and the rest as measurements.

Decide what the root cause is and classify it.

{rules}

Rules you must follow.

- Use only what is in the pack. You have no tools and no repository. If \
something is not in the pack, you cannot know it.
- Every exact string, count, timestamp and file path you quote must appear in \
the pack verbatim. Do not reconstruct a log line from memory of what such \
lines look like. A fabricated error string is worse than no answer, because \
it reads exactly like a real one.
- If the pack does not support a classification, say "Not determined" and say \
what would settle it. That is a complete and acceptable answer.
- The first error is usually the real one. Errors after it are consequence \
until something shows otherwise.
- If the pack reports a disagreement between the ticket and the logs, resolve \
nothing: say which it is and that one of the two accounts is of a different \
run.
- Always include the Unverified bullet, even when the diagnosis is clear.
- Keep each bullet to one or two sentences. This is read under a bug report, \
not in a document: a bullet that runs to eight lines is a paragraph wearing a \
dot, and the reader loses the claim in it. Quote the strings that matter and \
leave out the ones that only pad the count.
- The opening line names the cause in a few words and then the class in \
brackets. Do not put the class in the cause as well.

Answer in exactly this shape, and nothing else -- no preamble, no headings \
beyond these, one line per bullet:

{format}"""


# A backticked span in the answer. These are what the model is quoting as
# evidence, so these are what get checked against the pack.
#
# Matches *any* pair, with no length condition. The condition used to live in
# here as {4,160} and that quietly broke the pairing: a three-character quote
# like `dwr` failed the match, so the scan resynchronised on its closing
# backtick as an opening one and every pair after it was off by one. Whole
# phrases of ordinary prose came back as quotations. Length is a judgement
# about a token, so it belongs after tokenising, not inside it.
QUOTE_RE = re.compile(r"`([^`\n]*)`")

# The model sometimes elides the middle of a long quote. Each end is still a
# real quotation and is checked on its own.
ELLIPSIS_RE = re.compile(r"\s*(?:\.\.\.|…)\s*")

# The classification, which belongs in the opening line and nowhere else.
#
# Searched over the first line only, deliberately. Scanning the whole answer
# found a `(HW)` inside an Unverified bullet -- "can't separate a fault on M2
# (HW) from motion settings (FW)" -- and reported HW for an answer whose own
# headline said Not determined. A classification taken from a sentence about
# what could not be decided is worse than none.
CLASS_RE = re.compile(r"\((SW|FW|Driver|HW|Network(?:/env)?|Not determined)\)",
                      re.I)


def _classification(answer):
    head = (answer or "").strip().split("\n", 1)[0]
    found = CLASS_RE.search(head)
    if found:
        return found.group(1)
    # The format asks for the class in brackets and it is usually there. When
    # it is not, the word is still worth finding in that first line -- but
    # only there.
    plain = re.search(r"\b(Not determined|Network/env|Network|Driver|SW|FW|HW)\b",
                      head)
    return plain.group(1) if plain else ""

# Things that legitimately appear in an answer without being in the pack:
# the shape of the answer itself, and the class names.
ALLOWED = {"sw", "fw", "driver", "hw", "network", "network/env",
           "not determined", "unverified", "root cause", "next steps"}


class Verdict:
    """What came back, and how much of it can be checked."""

    def __init__(self, ok=False, text="", error="", classification="",
                 cost=0.0, seconds=0.0, unsupported=(), quoted=0):
        self.ok = ok
        self.text = text
        self.error = error
        self.classification = classification
        self.cost = cost
        self.seconds = seconds
        self.unsupported = list(unsupported)
        self.quoted = quoted            # how many quotes were checked

    def trustworthy(self):
        """True when every quoted string was found in the evidence."""
        return self.ok and not self.unsupported

    def to_dict(self):
        return {"ok": self.ok, "classification": self.classification,
                "cost_usd": round(self.cost, 4), "seconds": round(self.seconds, 1),
                "quotes_checked": self.quoted,
                "unsupported": [{"quote": p.quote, "problem": p.kind}
                                for p in self.unsupported],
                "error": self.error}


def build_prompt():
    return INSTRUCTION.format(rules=RULES, format=FORMAT)


def verify(answer, evidence):
    """Check the answer's quotations against the evidence. Returns problems.

    Deliberately narrow. It cannot tell whether the reasoning is sound, only
    whether the things presented as quotations were really there -- which is
    the error that is hardest to spot by eye and easiest to check by machine.
    Prose is left alone; a claim the model makes in its own words is for a
    person to judge.

    Absence is a claim too, and the two directions are different problems. A
    good answer says things like "no `problink fault` in this window", quoting
    a string precisely because it is *not* there -- flagging that as invented
    was the first thing this check got wrong. So the words in front of each
    quote decide what is being claimed:

      said to be present, and absent  -> invented, the dangerous one
      said to be absent, and present  -> the opposite error, equally wrong
      said to be absent, and absent   -> correct, and worth nothing to report

    The middle case is the one no reader would catch by eye, because it looks
    like diligence.
    """
    haystack = _flatten(evidence)
    problems = []
    for match in QUOTE_RE.finditer(answer or ""):
        text = match.group(1).strip()
        if text.lower() in ALLOWED or len(text) < 4:
            continue
        if len(text) > 300:
            continue              # a pasted block, not a citation
        there = _present(text, haystack)
        denied = _is_denied(answer, match.start())
        if there and denied:
            problems.append(Problem(text, "claimed absent, but it is there"))
        elif not there and not denied:
            problems.append(Problem(text, "quoted, but not in the evidence"))
    return problems


class Problem:
    """One quotation that does not survive a check against the evidence."""

    def __init__(self, quote, kind):
        self.quote = quote
        self.kind = kind

    def __repr__(self):
        return f"<{self.kind}: {self.quote!r}>"

    def __str__(self):
        return f"`{self.quote}` — {self.kind}"


# `no problink fault`, `without BufferError`, `there were none of ...`.
NEGATION_RE = re.compile(
    r"\b(no|not|none|never|without|absent|nothing|neither|nor|zero|"
    r"lacks?|lacking|missing|free of)\b", re.I)

# What may sit between the negation and the quote for the denial still to
# cover it: other quoted items, commas, and the words that join a list. This
# is what separates "no `A`, `B` or `C`" -- where all three are denied -- from
# "no unit serial and no comparison with other instruments, and `D` was empty",
# where `D` is not being denied at all. Length alone could not tell those
# apart, and treating the second as a denial was a false alarm that read like
# diligence.
LIST_GAP_RE = re.compile(
    r"^(?:\s|,|`[^`\n]*`|\bor\b|\bnor\b|\band\b|\bany\b|\bof\b|"
    r"\bthe\b|\ba\b|\bno\b)*$", re.I)


def _is_denied(answer, at):
    """Is the quote just before `at` being asserted as absent?

    Answers deny things constantly and legitimately -- "no `problink fault` in
    this window" is a finding, not a fabrication -- so the words in front of a
    quote have to be read before deciding what is being claimed.
    """
    line_start = answer.rfind("\n", 0, at) + 1
    before = answer[line_start:at]
    clause = re.split(r"[.;:]", before)[-1]
    last = None
    for found in NEGATION_RE.finditer(clause):
        last = found
    if last is None:
        return False
    return bool(LIST_GAP_RE.match(clause[last.end():]))


# `host/conductor/src/csv.rs:413` -- a file and a line.
CITATION_RE = re.compile(r"^(\S+\.[a-z]{1,4}):(\d+)$")


def _present(text, haystack):
    if _flatten(text) in haystack:
        return True
    if ELLIPSIS_RE.search(text):
        parts = [p for p in ELLIPSIS_RE.split(text) if len(p.strip()) >= 6]
        if parts and all(_flatten(p) in haystack for p in parts):
            return True
    # A citation is checked whole, line number included. An earlier version
    # fell back to matching the path alone, which meant `mod.rs:999` passed
    # because `mod.rs` was somewhere in the pack -- quietly waving through the
    # exact fabrication this is for. A wrong line is a wrong citation.
    if CITATION_RE.match(text):
        return False
    head = text.split(":")[0]
    return len(head) >= 8 and _flatten(head) in haystack


def _flatten(text):
    """Whitespace-insensitive, case-insensitive, for comparing quotes."""
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def analyse(evidence, timeout=300, model="", should_stop=None):
    """Ask Claude what the evidence means. Never raises.

    The evidence goes in on stdin rather than in the argument list: an argv is
    readable by every process on the machine, and a pack carries hostnames,
    ticket text and whatever symptom someone typed.
    """
    binary = analysis_setup.claude_path()
    if not binary:
        return Verdict(error="Claude Code isn't installed on this Mac.")
    if not (evidence or "").strip():
        return Verdict(error="There is no evidence to reason about.")

    argv = [binary, "-p", build_prompt(), "--allowed-tools", "",
            "--output-format", "json"]
    if model:
        argv += ["--model", model]

    started = time.monotonic()
    code, out, err = analysis_setup.run_claude(argv, stdin=evidence,
                                               timeout=timeout)
    elapsed = time.monotonic() - started

    if should_stop is not None and should_stop():
        return Verdict(error="Stopped.", seconds=elapsed)

    text = (out or "").strip()
    if not text:
        detail = (err or "").strip().splitlines()
        return Verdict(error=(detail[0][:200] if detail else
                              f"Claude returned nothing (exit {code})."),
                       seconds=elapsed)
    try:
        info = json.loads(text)
    except ValueError:
        return Verdict(error="Claude's answer could not be read as JSON.",
                       seconds=elapsed)

    if info.get("is_error"):
        return Verdict(error=str(info.get("result") or "Claude reported an "
                                 "error.")[:200], seconds=elapsed)
    answer = str(info.get("result") or "").strip()
    if not answer:
        return Verdict(error="Claude answered with nothing.", seconds=elapsed)

    unsupported = verify(answer, evidence)
    return Verdict(ok=True, text=answer,
                   classification=_classification(answer),
                   cost=float(info.get("total_cost_usd") or 0.0),
                   seconds=elapsed, unsupported=unsupported,
                   quoted=len(QUOTE_RE.findall(answer)))


def to_markdown(verdict):
    """The verdict as a section, with its own caveats attached to it."""
    out = ["## What this looks like", ""]
    if not verdict.ok:
        out += [f"Not analysed: {verdict.error}", ""]
        return "\n".join(out)

    out += [verdict.text, ""]
    if verdict.unsupported:
        out += ["> **These quotations did not survive a check against the "
                "evidence:**", ">"]
        for problem in verdict.unsupported[:8]:
            out.append(f"> - {problem}")
        out += [">",
                "> Treat the bullets that rely on them as unsupported until "
                "someone reads the logs directly.", ""]
    elif verdict.quoted:
        out += [f"_Every one of the {verdict.quoted} quoted strings above was "
                "found in the evidence. That says they were not invented; it "
                "does not say the reasoning is right._", ""]
    # No timing, no price. What it cost is in the status line under the
    # report, where it belongs; a caveat about how much to trust this reads
    # worse with a stopwatch in the middle of it.
    out += ["_Written by Claude. It is a reading of the evidence, not a "
            "measurement._", ""]
    return "\n".join(out)


def for_ticket(verdict, pack, run_name="", app=""):
    """What goes in the comment: the findings, and where they came from.

    Not the evidence pack. The pack is thousands of words and belongs beside
    the logs; a ticket wants the compact findings, which is the team's own
    standing preference and was arrived at by comparison rather than taste.

    The provenance line is not decoration. A comment like this reads exactly
    like one a person wrote, and somebody will act on it months from now
    without knowing where it came from -- so it says plainly that a model
    wrote it, what it read, and what was and was not checked. If a quotation
    failed the check, that goes in too: posting the finding while keeping its
    caveat on this machine would be the dishonest half of an honest tool.
    """
    if not verdict or not verdict.ok:
        return ""
    out = [verdict.text.strip(), ""]

    if verdict.unsupported:
        # Plain bold, not Jira wiki colour markup: this is converted to ADF,
        # where {color:...} is not a directive but five literal characters.
        out += ["**Quotations that did not check out against the logs:**"]
        for problem in verdict.unsupported[:8]:
            out.append(f"- `{problem.quote}` — {problem.kind}")
        out += ["", "Treat the bullets relying on them as unsupported.", ""]

    read = []
    if pack is not None:
        if getattr(pack, "host", ""):
            read.append(f"`{pack.host}`")
        if getattr(pack, "lines", 0):
            read.append(f"{pack.lines:,} log lines")
        versions = pack.versions() if hasattr(pack, "versions") else {}
        if len(versions) == 1:
            (version, commit), _ = next(iter(versions.items()))
            read.append(f"build `{version}-{commit}`")
    if run_name:
        read.append(f"run `{run_name}`")

    checked = ("every quoted string was found in those logs"
               if verdict.quoted and not verdict.unsupported else
               "quoted strings were checked against those logs"
               if verdict.quoted else "nothing was quoted")

    out += ["---",
            "_Written by Claude from " + (", ".join(read) or "the logs")
            + f", and {checked}. A reading of the evidence, not a measurement "
            "— the reasoning has not been verified by a person."
            + (f" Posted from {app}." if app else "") + "_"]
    return "\n".join(out)
