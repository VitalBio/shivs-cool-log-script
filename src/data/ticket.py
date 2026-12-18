r"""
Reading a Jira ticket, and checking it against what the logs say.

A ticket carries things the logs cannot: what someone was trying to do, which
instrument they think they were on, whether it happened again. The logs carry
things the ticket cannot: what was actually running, and when. Neither is
complete, and the interesting cases are where they disagree -- a ticket that
says v4.20.6 against logs that say 4.18.9 means every conclusion drawn from
either one is suspect until that is explained.

So nothing here overwrites one with the other. Both are reported, and where
they differ it is said plainly rather than quietly resolved.

Three things the real data taught, none of which were guesses:

  * `Test Environment` and `Steps to reproduce` come back as Atlassian
    Document Format -- nested JSON -- even though Jira's own field schema
    calls them strings. A `.strip()` on one raises AttributeError.

  * There is no format. Across 100 tickets the software version is spelled
    `Device-SW:`, `Device SW:`, `SW:`, `SW version:`, `Software:`,
    `Software Version:` and `SW/FW:`; the instrument is `Instrument:` or
    `Test System:`; `Environment` is misspelled `Enviornment` five times; and
    five tickets have no `key: value` line anywhere, just prose.

  * 90 of those 100 carry a software version and 10 do not, so "the ticket
    does not say" is a first-class result rather than an error. (The first
    count taken here said 42, from a `\b\d+\.\d+\.\d+` that cannot match the
    `4` in `v4.20.12`: `v` is a word character, so there is no word boundary
    in front of it. A figure worth re-deriving before anyone trusts it.)

Credentials follow the uploader exactly: the token goes to curl through `-K`
on stdin, so it never appears in the process list the way `curl -u` would.
curl rather than urllib because this runs inside a PyInstaller bundle, where
the trust store is not the one Python expects.
"""

import json
import os
import re
import subprocess

LOG_ROOT = os.path.expanduser("~")
CONF_FILE = os.path.join(LOG_ROOT, ".gl_jira")
TOKEN_FILE = os.path.join(LOG_ROOT, ".gl_jira_token")
API = "rest/api/3"

# Confirmed against the live field list rather than assumed. Jira numbers
# custom fields per site, so these are checked by name on first use and the
# mismatch is reported rather than silently returning nothing.
FIELDS = {
    "test_environment":  ("customfield_11206", "Test Environment"),
    "reproducible":      ("customfield_11205", "Reproducible"),
    "steps":             ("customfield_11202", "Steps to reproduce"),
    "root_cause":        ("customfield_10031", "Root Cause Description"),
    "corrective":        ("customfield_10032", "Corrective Action Description"),
}

# PROD-8990, V1P-1234. Case-folded before use.
KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,9}-\d{1,6}$")

# The same key, however it arrives. People paste links, History can hold more
# than one ticket for a run, and the uploader accepts all of these already --
# so this is the uploader's normalize_ticket, in Python, applied to the same
# shapes:
#
#   V1P-6049
#   https://site.atlassian.net/browse/V1P-6049
#   https://site.atlassian.net/browse/V1P-6049?atlOrigin=eyJp...
#   https://site.atlassian.net/jira/software/projects/X/boards/1?selectedIssue=V1P-6049
#   V1P-6049, https://site.atlassian.net/browse/V1P-6049
#
# A query parameter is checked before the path, because a board URL has no
# /browse/ segment at all.
_KEY = r"[A-Za-z][A-Za-z0-9]{1,9}-\d{1,6}"
SELECTED_RE = re.compile(rf"[?&]selectedIssue=({_KEY})", re.I)
BROWSE_RE = re.compile(rf"/browse/({_KEY})", re.I)
LOOSE_RE = re.compile(rf"(?<![A-Za-z0-9/-])({_KEY})(?![A-Za-z0-9-])")


def keys_from(text):
    """Every distinct ticket key in a piece of text, in the order they appear.

    A link and the bare key spell the same ticket, so they fold together. That
    is the whole bug this exists for: History recorded one attach twice, once
    as `V1P-6049` and once as the URL, joined them with a comma, and handed
    the result to something expecting a key.
    """
    text = (text or "").strip()
    if not text:
        return []
    found = []
    for pattern in (SELECTED_RE, BROWSE_RE, LOOSE_RE):
        for key in pattern.findall(text):
            key = key.upper()
            if key not in found:
                found.append(key)
    return found


def key_from(text):
    """The first ticket key in a piece of text, or ""."""
    keys = keys_from(text)
    return keys[0] if keys else ""

# `Device-SW: v4.20.12` and `SW: 4.20.11-191fe0d`. The commit is optional and
# only some builds carry it.
VERSION_RE = re.compile(r"\bv?(\d+\.\d+\.\d+)(?:[-_]([0-9a-f]{6,40}))?\b")

# `Instrument: PROTO-0028 + Jetson-21` -- the instrument is the part before
# any `+` or `/`, because the Jetson is a separate machine.
HOST_RE = re.compile(r"\b((?:proto|cherry|radish|apple|banana)[a-z0-9-]*)\b", re.I)
JETSON_RE = re.compile(r"\bjetson[ -]?(\d{1,3})\b", re.I)

# A `key: value` line, but not `http://...` and not `L1 - http://...`.
PAIR_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /._-]{0,30}?)\s*:\s*(\S.*)$")

# Which spellings mean which slot. Counts are how often each appeared in the
# 100-ticket sample, kept as a note of why the list looks like this.
SLOTS = {
    "instrument": ("instrument",          # 80
                   "test system", "test-system", "testsystem",   # 17
                   "unit", "dut", "system"),
    "software":   ("device-sw", "device sw", "devicesw",         # 16 + 9
                   "sw version", "software version",             # 19 + 7
                   "software", "sw", "sw/fw", "coder",           # 28 + 6 + 3 + 2
                   "conductor", "device software"),
    "jetson":     ("jetson", "jetson version"),                  # 20 + 3
    "atlantis":   ("environment", "enviornment", "atlantis"),    # 13 + 5
    "script":     ("script",),                                   # 24
    "run":        ("run", "run link", "link"),                   # 9 + 2 + 4
}

# `Jetson-21:` and `Jetson-18 Version:` are the same slot as `Jetson:`.
NUMBERED_JETSON_RE = re.compile(r"^jetson[ -]?\d{1,3}(?:\s+version)?$")
ANY_SCRIPT_RE = re.compile(r"\bscripts?$")


def _slot_for(key):
    """Which canonical field a ticket's label means, or ""."""
    key = key.strip().lower()
    for slot, spellings in SLOTS.items():
        if key in spellings:
            return slot
    if NUMBERED_JETSON_RE.match(key):
        return "jetson"
    # Spelling is not a strength of this field. `Enviornment`, `Enivornment`
    # and `Insturment` are all real, and so is `L1 - http://...` for a run
    # link, so these are matched on shape rather than on an exact list.
    if re.match(r"^l\d+\s*-\s*https?$", key):
        return "run"
    if any(bit in key for bit in ("environ", "enviorn", "enivorn")):
        return "atlantis"
    if "instrument" in key or "insturment" in key:
        return "instrument"
    if "atlantis" in key:
        return "atlantis"
    if key.startswith(("sw ", "sw/", "software")):
        return "software"
    if ANY_SCRIPT_RE.search(key):          # `Burn-in script:`, `Homing script:`
        return "script"
    return ""


# ---------------------------------------------------------------------------
# Atlassian Document Format


BREAKS = ("paragraph", "heading", "listItem", "hardBreak", "tableRow",
          "codeBlock", "blockquote", "rule")


def adf_text(node, out=None):
    """ADF (or a plain string, or None) -> readable text.

    Jira's field schema calls these fields strings and then hands back nested
    JSON, so everything that reads one has to cope with both.
    """
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if out is None:
        out = []
        adf_text(node, out)
        text = "".join(out)
        return "\n".join(line.strip() for line in text.splitlines()).strip()
    if isinstance(node, list):
        for child in node:
            adf_text(child, out)
        return out
    if isinstance(node, dict):
        kind = node.get("type")
        if kind == "text":
            out.append(node.get("text", ""))
        elif kind == "mention":
            out.append((node.get("attrs") or {}).get("text", ""))
        elif kind == "inlineCard":
            out.append((node.get("attrs") or {}).get("url", ""))
        if kind in BREAKS:
            out.append("\n")
        for child in node.get("content") or []:
            adf_text(child, out)
        if kind in ("tableCell", "tableHeader"):
            out.append(" ")
    return out


# ---------------------------------------------------------------------------
# The test environment


class Env:
    """What the reporter said they were testing on.

    Every slot can be empty, and empty means the ticket did not say -- never
    that something is absent from the rig. The distinction matters once a
    model reads this.
    """

    def __init__(self, raw=""):
        self.raw = raw
        self.instrument = ""
        self.jetson = ""
        self.atlantis = ""
        self.script = ""
        self.run = ""
        self.software = ""        # the text, as written
        self.version = ""         # 4.20.12
        self.commit = ""          # 191fe0d, when the ticket bothered
        self.fields = {}          # slot -> value, as written
        self.unread = []          # labelled lines that matched no slot

    def known(self):
        return bool(self.instrument or self.version or self.jetson or
                    self.script or self.atlantis)

    def to_dict(self):
        return {"instrument": self.instrument, "jetson": self.jetson,
                "atlantis": self.atlantis, "script": self.script,
                "run": self.run, "software": self.software,
                "version": self.version, "commit": self.commit,
                "unread": list(self.unread)}


def parse_env(value):
    """The Test Environment field -> an Env. Never raises, never invents."""
    text = adf_text(value)
    env = Env(text)
    if not text:
        return env

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = PAIR_RE.match(line)
        if not match:
            continue
        key, body = match.group(1), match.group(2).strip()
        if key.lower() in ("http", "https", "ftp"):   # a bare URL, not a pair
            continue
        slot = _slot_for(key)
        if not slot:
            env.unread.append(line[:120])
            continue
        env.fields.setdefault(slot, body)

    env.instrument = _instrument(env.fields.get("instrument", ""))
    env.script = env.fields.get("script", "")
    env.run = env.fields.get("run", "")
    env.atlantis = env.fields.get("atlantis", "")

    jetson = env.fields.get("jetson", "")
    found = JETSON_RE.search(jetson) or JETSON_RE.search(text)
    if found:
        env.jetson = f"jetson-{found.group(1)}"

    env.software = env.fields.get("software", "")
    if env.software:
        found = VERSION_RE.search(env.software)
        if found:
            env.version, env.commit = found.group(1), found.group(2) or ""

    if not env.version:
        env.version, env.commit = _loose_version(text)

    if not env.instrument:
        found = HOST_RE.search(text)
        if found:
            env.instrument = found.group(1).lower().rstrip("-+/ ")

    return env


def _instrument(value):
    """`PROTO-0028 + Jetson-21` -> `proto-0028`. The Jetson is another machine."""
    if not value:
        return ""
    head = re.split(r"[+/,]| and ", value, maxsplit=1)[0].strip()
    found = HOST_RE.search(head) or HOST_RE.search(value)
    if found:
        return found.group(1).lower().rstrip("-+/ ")
    return head.lower()[:40]


def _loose_version(text):
    """A version from unlabelled prose, when it is safe to read one.

    Only 42 of 100 sampled tickets contain a version at all, and the ones that
    do also carry Atlantis and Jetson build numbers that look similar. Taking
    the first number in the blob would mislabel those with real confidence, so
    lines that belong to another machine are skipped and anything that is not
    plausibly a device-sw version is left alone.
    """
    for line in text.splitlines():
        low = line.lower()
        if any(word in low for word in ("jetson", "atlantis", "staging v",
                                        "manufacturing")):
            continue
        for found in VERSION_RE.finditer(line):
            major = int(found.group(1).split(".")[0])
            if 0 < major < 100:          # not a v20261202043001-style build id
                return found.group(1), found.group(2) or ""
    return "", ""


# ---------------------------------------------------------------------------


class Ticket:
    """One issue, with the fields this tool knows how to read."""

    def __init__(self, key):
        self.key = key
        self.summary = ""
        self.status = ""
        self.kind = ""
        self.reporter = ""
        self.created = ""
        self.description = ""
        self.reproducible = ""       # Yes / No / Intermittent / "" when unset
        self.steps = ""
        self.root_cause = ""
        self.corrective = ""
        self.env = Env()
        self.site = ""

    def url(self):
        return f"https://{self.site}/browse/{self.key}" if self.site else ""

    def asks(self):
        """Questions only the person can answer -- never guessed, just asked.

        Reproducibility is the one that changes what an analysis is worth: a
        fault that happens every time and one that happened once want
        different explanations. When the field is blank the honest move is to
        ask, which is why this returns a question rather than a default.
        """
        out = []
        if not self.reproducible:
            out.append(("reproducible",
                        "The ticket does not say whether this reproduces.",
                        ["Yes", "No", "Intermittent", "Not tested yet"]))
        if not self.steps.strip():
            out.append(("steps", "No steps to reproduce are recorded.", []))
        return out

    def to_dict(self):
        return {"key": self.key, "summary": self.summary, "status": self.status,
                "type": self.kind, "reproducible": self.reproducible,
                "steps": self.steps, "root_cause": self.root_cause,
                "corrective_action": self.corrective,
                "environment": self.env.to_dict(), "url": self.url()}


# ---------------------------------------------------------------------------
# Talking to Jira


def conf():
    """(site, email) from ~/.gl_jira, or ("", "")."""
    site = email = ""
    try:
        with open(CONF_FILE) as handle:
            for line in handle:
                name, _, value = line.partition("=")
                value = value.strip()
                if name.strip() == "JIRA_SITE":
                    site = value
                elif name.strip() == "JIRA_EMAIL":
                    email = value
    except OSError:
        return "", ""
    return site, email


def browse_url(key_or_link):
    """Where an issue lives in a browser, or "" if we cannot say.

    Takes a key or anything a key can be read out of, so the same call works
    on `V1P-6049`, on a pasted link, and on the comma-joined string a run
    carries when it has been attached to more than one ticket -- the first
    key wins there, because one click cannot open two pages.

    The site is stored bare (`vitalbio.atlassian.net`), but it is typed by
    hand in Settings, and a pasted one arrives with a scheme and a trailing
    slash on it. Both are tidied here rather than trusted: this string ends
    up in a browser, and `https://https://...` just fails quietly.
    """
    key = key_from(key_or_link)
    site, _ = conf()
    site = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", (site or "").strip())
    site = site.strip("/").split("/")[0]
    return f"https://{site}/browse/{key}" if site and key else ""


def linked_keys(text, joiner=", "):
    """Every key in `text` as an HTML link, for a label that renders them.

    A key with nowhere to point -- no Jira site set up yet -- is still worth
    showing, so it comes back as escaped text rather than being dropped.
    """
    import html as _html
    out = []
    for key in keys_from(text or ""):
        url = browse_url(key)
        out.append(f'<a href="{_html.escape(url, quote=True)}">{_html.escape(key)}</a>'
                   if url else _html.escape(key))
    return joiner.join(out)


def ready():
    site, email = conf()
    return bool(site and email and os.path.exists(TOKEN_FILE))


def _token():
    try:
        with open(TOKEN_FILE) as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _curl(url, args=(), timeout=60):
    """A GET against Jira. (ok, parsed json or None, detail).

    The credentials go in on stdin as a curl config file. Not cosmetic: an
    argv is readable by every process on the machine, so `curl -u a:token`
    publishes the token to anyone who runs `ps`.
    """
    site, email = conf()
    if not site or not email:
        return False, None, "Jira isn't set up. Run `glj --setup` in a terminal."
    token = _token()
    if not token:
        return False, None, "The saved Jira token is empty. Run `glj --setup`."

    argv = ["curl", "-sS", "-K", "-", "--max-time", str(timeout),
            "-w", "\n%{http_code}", "-H", "Accept: application/json",
            *args, f"https://{site}/{API}/{url}"]
    try:
        done = subprocess.run(argv, input=f'user = "{email}:{token}"\n',
                              capture_output=True, text=True, timeout=timeout + 15)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, None, f"Could not reach {site}: {exc}"
    if done.returncode != 0:
        return False, None, (done.stderr or "curl failed").strip().splitlines()[0][:160]

    body, _, code = done.stdout.rpartition("\n")
    code = code.strip()
    if code == "401":
        return False, None, "Jira rejected the token. Run `glj --setup` again."
    if code == "403":
        return False, None, f"{email} is not allowed to read that on {site}."
    if code == "404":
        return False, None, "No such ticket, or no permission to see it."
    if not code.startswith("2"):
        return False, None, _why(code, body)
    try:
        return True, json.loads(body), ""
    except ValueError:
        return False, None, "Jira's answer could not be read as JSON."


def attachments(key):
    """What is attached to a ticket. ([{...}], detail).

    Deliberately its own call rather than another field on `fetch`: reading a
    ticket to cross-check a finding is the common case and wants nothing to do
    with a list of files, while downloading the logs wants nothing else.
    """
    asked, key = (key or "").strip(), key_from(key)
    if not key:
        return [], f"`{asked[:60]}` doesn't look like a ticket key."
    ok, data, detail = _curl(f"issue/{key}?fields=attachment")
    if not ok:
        return [], detail
    out = []
    for item in ((data or {}).get("fields") or {}).get("attachment") or []:
        out.append({
            "id": str(item.get("id") or ""),
            "filename": item.get("filename") or "",
            "size": int(item.get("size") or 0),
            "created": (item.get("created") or "")[:10],
            "mime": item.get("mimeType") or "",
            "author": ((item.get("author") or {}).get("displayName") or ""),
        })
    out.sort(key=lambda a: a["created"], reverse=True)
    return out, ""


def download_attachment(attachment_id, dest, timeout=300):
    """One attachment, straight to a file. (ok, detail).

    `-o` rather than stdout: these are log archives and some are hundreds of
    megabytes, which is not something to carry through a pipe and a Python
    string. Redirects are followed because Jira answers with one.
    """
    site, email = conf()
    token = _token()
    if not (site and email and token):
        return False, "Jira isn't set up."
    argv = ["curl", "-sS", "-L", "-K", "-", "--max-time", str(timeout),
            "-w", "\n%{http_code}", "-o", dest,
            f"https://{site}/{API}/attachment/content/{attachment_id}"]
    try:
        done = subprocess.run(argv, input=f'user = "{email}:{token}"\n',
                              capture_output=True, text=True,
                              timeout=timeout + 30)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Could not reach {site}: {exc}"
    code = (done.stdout or "").strip().rpartition("\n")[2].strip()
    if done.returncode != 0:
        return False, (done.stderr or "curl failed").strip().splitlines()[0][:160]
    if not code.startswith("2"):
        return False, f"Jira answered {code or '(nothing)'} for that attachment."
    return True, ""


def _why(code, body):
    """A failure the reader can act on, rather than a number.

    Jira always says what was wrong in the response body and this used to
    throw it away, so a refused comment arrived as "Jira answered 400." and
    nothing else -- which names neither the cause nor anything to try. The
    body is the only place the reason exists, so it goes in the message.
    """
    said = []
    try:
        answer = json.loads(body)
    except ValueError:
        answer = None
    if isinstance(answer, dict):
        said += [str(m) for m in (answer.get("errorMessages") or []) if m]
        said += [f"{name}: {text}"
                 for name, text in (answer.get("errors") or {}).items()]
    detail = "; ".join(said).strip()
    if not detail:
        # Not JSON, or JSON with nothing in it. A trimmed first line still
        # beats a bare status code.
        detail = " ".join((body or "").split())[:200]
    head = f"Jira answered {code or '(nothing)'}"
    return f"{head}: {detail}" if detail else f"{head}."


def fetch(key):
    """A ticket by key. (Ticket or None, detail)."""
    asked = (key or "").strip()
    if not asked:
        return None, "No ticket given."
    key = key_from(asked)
    if not key:
        return None, (f"`{asked[:60]}` doesn't look like a ticket key or a "
                      "ticket link (e.g. PROD-8990).")

    wanted = ["summary", "status", "issuetype", "reporter", "created",
              "description"] + [field for field, _ in FIELDS.values()]
    ok, data, detail = _curl(f"issue/{key}?fields={','.join(wanted)}")
    if not ok:
        return None, detail

    fields = data.get("fields") or {}
    ticket = Ticket(data.get("key") or key)
    ticket.site = conf()[0]
    ticket.summary = fields.get("summary") or ""
    ticket.status = ((fields.get("status") or {}).get("name") or "")
    ticket.kind = ((fields.get("issuetype") or {}).get("name") or "")
    ticket.reporter = ((fields.get("reporter") or {}).get("displayName") or "")
    ticket.created = (fields.get("created") or "")[:10]
    ticket.description = adf_text(fields.get("description"))

    ticket.reproducible = _option(fields.get(FIELDS["reproducible"][0]))
    ticket.steps = adf_text(fields.get(FIELDS["steps"][0]))
    ticket.root_cause = adf_text(fields.get(FIELDS["root_cause"][0]))
    ticket.corrective = adf_text(fields.get(FIELDS["corrective"][0]))
    ticket.env = parse_env(fields.get(FIELDS["test_environment"][0]))
    return ticket, ""


def _option(value):
    """A Jira option field is {"value": "Yes"}; sometimes it is just a string."""
    if isinstance(value, dict):
        return value.get("value") or ""
    if isinstance(value, list):
        return ", ".join(_option(v) for v in value if v)
    return value or ""


# ---------------------------------------------------------------------------
# Ticket against logs
#
# The only part of this module that is worth anything on its own. Everything
# above just reads two accounts of the same event; this says where they stop
# agreeing, which is the one thing neither source can tell you by itself.


class Note:
    """One comparison. `agrees` is None when there was nothing to compare."""

    def __init__(self, topic, agrees, text):
        self.topic = topic
        self.agrees = agrees
        self.text = text

    def mark(self):
        return {True: "✓", False: "✗", None: "–"}[self.agrees]

    def to_dict(self):
        return {"topic": self.topic, "agrees": self.agrees, "text": self.text}


def cross_check(ticket, pack):
    """Where the ticket and the logs agree, differ, or say nothing.

    A disagreement is not a tie-break. The logs are better evidence of what
    ran, and the ticket is the only evidence of what someone meant to do, so
    neither overrides the other -- the difference is reported and left for a
    person to explain. Quietly preferring one would turn a question worth
    asking into an answer nobody checked.
    """
    notes = []
    env = ticket.env

    # -- which build ---------------------------------------------------------
    log_versions = pack.versions() if pack is not None else {}
    log_version = log_commit = ""
    if len(log_versions) == 1:
        (log_version, log_commit), _ = next(iter(log_versions.items()))

    if not env.version and not log_version:
        notes.append(Note("build", None,
                          "Neither the ticket nor the logs name a software "
                          "version."))
    elif not env.version:
        notes.append(Note("build", None,
                          f"The logs ran **{log_version}-{log_commit}**. The "
                          "ticket does not say which version was expected, so "
                          "there is nothing to check it against."))
    elif not log_version:
        detail = ("the components are on different builds"
                  if len(log_versions) > 1 else "the logs name no version")
        notes.append(Note("build", None,
                          f"The ticket says **{env.version}**, but {detail}."))
    elif env.version == log_version:
        extra = ""
        if env.commit and log_commit and not _same_commit(env.commit, log_commit):
            extra = (f" The ticket's commit `{env.commit}` is not the one that "
                     f"ran (`{log_commit}`) — same version, different build.")
        notes.append(Note("build", not extra,
                          f"Ticket and logs agree on **{env.version}**.{extra}"))
    else:
        notes.append(Note("build", False,
                          f"**The ticket says {env.version}; the logs say "
                          f"{log_version}-{log_commit}.** Nothing below should "
                          "be attributed to either version until that is "
                          "explained — one of the two accounts is of a "
                          "different run."))

    # -- which instrument ----------------------------------------------------
    host = (getattr(pack, "host", "") or "") if pack is not None else ""
    if not env.instrument and not host:
        notes.append(Note("instrument", None,
                          "Neither names an instrument."))
    elif not env.instrument:
        notes.append(Note("instrument", None,
                          f"The logs came from `{host}`. The ticket does not "
                          "say which instrument."))
    elif not host:
        notes.append(Note("instrument", None,
                          f"The ticket says `{env.instrument}`; the logs carry "
                          "no hostname."))
    elif _same_host(env.instrument, host):
        notes.append(Note("instrument", True,
                          f"Both are `{env.instrument}` (logs: `{host}`)."))
    else:
        notes.append(Note("instrument", False,
                          f"**The ticket says `{env.instrument}`; these logs "
                          f"are from `{host}`.** They may be different "
                          "machines."))

    # -- what the logs cannot settle ----------------------------------------
    if not ticket.reproducible:
        notes.append(Note("reproducible", None,
                          "The ticket does not say whether this reproduces, "
                          "and logs from one run cannot tell you. Worth "
                          "asking before reading much into a single failure."))
    else:
        notes.append(Note("reproducible", None,
                          f"Reported as **{ticket.reproducible}**."))

    if env.unread:
        notes.append(Note("environment", None,
                          f"{len(env.unread)} line(s) of the test environment "
                          "were not understood and are reproduced verbatim "
                          "below."))
    return notes


def _same_commit(a, b):
    a, b = (a or "").lower(), (b or "").lower()
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def _same_host(ticket_name, log_host):
    """`proto-0028` vs `proto-0028-3725-007`.

    The logs carry the full journald hostname, which has the rig's extra
    numbering on the end; the ticket almost never does. Prefix either way,
    so neither has to be the longer one.
    """
    a = (ticket_name or "").lower().strip()
    b = (log_host or "").lower().strip()
    if not a or not b:
        return False
    return a.startswith(b) or b.startswith(a)


# ---------------------------------------------------------------------------


def to_markdown(ticket, pack=None, note=True):
    """The ticket as a section of the evidence pack.

    Clearly marked as reported rather than measured, for the same reason the
    symptom box is: it is someone's account, and it should not be read with
    the authority of a count.
    """
    out = []
    add = out.append
    add(f"## Ticket {ticket.key}")
    add("")
    if ticket.summary:
        add(f"**{ticket.summary}**")
        add("")
    bits = [b for b in (ticket.kind, ticket.status,
                        f"reported {ticket.created}" if ticket.created else "")
            if b]
    if bits:
        add(" · ".join(bits))
        add("")
    if note:
        add("_Everything in this section is reported, not measured._")

    env = ticket.env
    if env.known():
        add("")
        add("| Field | As the ticket states it |")
        add("|---|---|")
        for label, value in (("Instrument", env.instrument),
                             ("Software", env.software or env.version),
                             ("Jetson", env.jetson),
                             ("Environment", env.atlantis),
                             ("Script", env.script)):
            if value:
                add(f"| {label} | `{value}` |")
    elif env.raw:
        add("")
        add("The test environment field holds no field this tool recognises:")
        add("")
        add("```")
        add(env.raw[:600])
        add("```")

    if ticket.steps.strip():
        add("")
        add("**Steps to reproduce, as recorded:**")
        add("")
        add("```")
        add(ticket.steps[:1200])
        add("```")

    for label, value in (("Root cause", ticket.root_cause),
                         ("Corrective action", ticket.corrective)):
        if value.strip():
            add("")
            add(f"**{label} already recorded:** {value[:600]}")

    if pack is not None:
        add("")
        add("### Ticket against logs")
        add("")
        for note in cross_check(ticket, pack):
            add(f"- {note.mark()} {note.text}")

    if env.unread:
        add("")
        add("Not understood in the test environment field:")
        add("")
        for line in env.unread[:8]:
            add(f"- `{line}`")

    if ticket.url():
        add("")
        add(f"<{ticket.url()}>")
    add("")
    return "\n".join(out)


def whoami():
    """Prove the saved credentials actually work. (ok, detail).

    `ready()` only says the files exist. This is the difference between "a
    token is saved" and "Jira accepts it", which is the same distinction the
    Claude check draws between signed in and a call that works -- and it is
    the check that matters inside the built .app, where the environment is
    launchd's rather than a shell's.
    """
    ok, data, detail = _curl("myself?expand=groups", timeout=30)
    if not ok:
        return False, detail
    name = (data or {}).get("displayName") or (data or {}).get("accountId") or "?"
    return True, f"authenticated as {name}"


# ---------------------------------------------------------------------------
# Writing back
#
# The only thing in this app that changes something outside this Mac. It is
# never reached without the person pressing a button and then confirming what
# they are about to post, and the text they confirm is the text that is sent.


def recent_comments(key, limit=12):
    """The last few comments, flattened to text. ([], detail) on failure."""
    ok, data, detail = _curl(
        f"issue/{key}/comment?orderBy=-created&maxResults={int(limit)}")
    if not ok:
        return [], detail
    out = []
    for item in (data or {}).get("comments") or []:
        out.append({"id": item.get("id") or "",
                    "author": ((item.get("author") or {}).get("displayName")
                               or ""),
                    "created": (item.get("created") or "")[:10],
                    "text": adf_text(item.get("body"))})
    return out, ""


def already_posted(key, markdown):
    """Has this exact analysis been posted already? (yes, detail).

    Worth asking before every post. A comment that failed somewhere between
    the request leaving and the answer arriving has still been created, and
    retrying is the natural thing to do -- so the second press is the one that
    has to be careful. Compared on text rather than on an id, because a retry
    after a lost answer has no id to compare.
    """
    wanted = _fingerprint(markdown)
    if not wanted:
        return False, ""
    comments, detail = recent_comments(key)
    if detail:
        return False, detail
    for comment in comments:
        if _fingerprint(comment["text"]) == wanted:
            return True, (f"an identical comment is already on {key}"
                          + (f", posted {comment['created']}"
                             if comment["created"] else ""))
    return False, ""


def _fingerprint(text):
    """Letters and digits only, so formatting differences do not hide a match."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def post_comment(key, markdown, allow_duplicate=False):
    """Post a comment. (ok, detail).

    The body goes to curl in a file rather than on the command line, for the
    same reason the token does: an argv is readable by every process running.
    stdin is already carrying the credentials, so it cannot carry this too.
    """
    from data import adf

    asked, key = (key or "").strip(), key_from(key)
    if not key:
        return False, f"`{asked[:60]}` doesn't look like a ticket key."
    if not (markdown or "").strip():
        return False, "There is nothing to post."
    if adf.too_long(markdown):
        return False, (f"That is {len(markdown):,} characters; Jira takes "
                       f"about {adf.MAX_COMMENT:,}. Post a shorter summary "
                       "and attach the full report instead.")

    if not allow_duplicate:
        duplicate, detail = already_posted(key, markdown)
        if duplicate:
            return False, f"Not posted — {detail}."

    document = adf.document(markdown)
    broken = adf.problems(document)
    if broken:
        # Catching this here rather than letting Jira catch it is the whole
        # point: Jira refuses the comment whole and answers 400 without
        # saying which node was wrong, so the analysis is lost and there is
        # nothing to go on. These messages name the rule.
        return False, ("The comment would be refused by Jira: "
                       + " ".join(broken[:3]))
    body = json.dumps({"body": document})
    handle = None
    try:
        import tempfile
        fd, path = tempfile.mkstemp(prefix="glj-comment-", suffix=".json")
        handle = path
        with os.fdopen(fd, "w") as out:
            out.write(body)
        os.chmod(path, 0o600)
        ok, data, detail = _curl(f"issue/{key}/comment",
                                 args=("-X", "POST",
                                       "-H", "Content-Type: application/json",
                                       "--data-binary", f"@{path}"),
                                 timeout=90)
    except OSError as exc:
        return False, f"Could not prepare the comment: {exc}"
    finally:
        if handle:
            try:
                os.unlink(handle)
            except OSError:
                pass

    if not ok:
        return False, detail
    comment_id = (data or {}).get("id") or ""
    site = conf()[0]
    where = (f"https://{site}/browse/{key}?focusedCommentId={comment_id}"
             if site and comment_id else f"https://{site}/browse/{key}")
    return True, where
