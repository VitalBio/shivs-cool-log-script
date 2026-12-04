"""
What the Analysis page needs, and whether it is here.

Reading a run needs nothing. Everything else is optional and widens what can
be said: Claude Code turns the evidence into a judgement, a device-sw clone
turns a plausible classification into a cited one, and a Jira token lets a
ticket be read and an answer posted. Each is checked separately and each
failure says what to do about it, because "analysis unavailable" with no
reason is the least useful thing this could print.

The one trap worth naming: a GUI app launched from Finder does not get the
PATH a terminal has. `claude` lives in ~/.local/bin on the machine this was
written for, which a login shell finds and launchd does not -- so looking it
up with `which` works perfectly in development and finds nothing at all in the
built .app. Everything here searches real locations rather than trusting PATH.
"""

import json
import os
import shutil
import subprocess
import time

from data import scripts

# Where Claude Code actually installs itself, most specific first. PATH is
# consulted too, but it is the fallback here rather than the first idea.
CLAUDE_PLACES = (
    "~/.local/bin/claude",
    "~/.claude/local/claude",
    "/opt/homebrew/bin/claude",
    "/usr/local/bin/claude",
    "/usr/bin/claude",
)

DEVICE_SW_DEFAULT = "~/device-sw"
DEVICE_SW_REMOTE = "device-sw"          # what the origin URL should contain

# `claude auth status` costs no tokens and returns in about a tenth of a
# second, so it can run on a page refresh. It is still cached: a page that
# refreshes on every tab switch should not spawn a process every time.
CACHE_TTL = 20.0
_cache = {}


def _memo(key, compute, ttl=CACHE_TTL):
    now = time.monotonic()
    hit = _cache.get(key)
    if hit is not None and now - hit[0] < ttl:
        return hit[1]
    value = compute()
    _cache[key] = (now, value)
    return value


def forget():
    """Drop the cache, for when the user presses Check."""
    _cache.clear()


# ---------------------------------------------------------------------------


class Check:
    """One prerequisite: whether it is here, and what to do if it is not."""

    def __init__(self, key, title, ok, detail, hint="", command="",
                 terminal="", note=""):
        self.key = key
        self.title = title
        self.ok = ok
        self.detail = detail
        self.hint = hint              # what the user should do
        self.command = command        # ...and the line to run, if there is one
        # A button that opens Terminal with `command` already running, and
        # what to call it. Only where firing the command off unattended is
        # the right thing: installing a small tool, signing in. Cloning
        # device-sw is 23,000 commits into a folder someone should choose, so
        # that one stays a command to copy.
        self.terminal = terminal      # button label, or "" for none
        self.note = note              # one line printed above it in Terminal

    def __repr__(self):
        return f"<Check {self.key} ok={self.ok} {self.detail!r}>"


# ---------------------------------------------------------------------------
# Claude Code


def claude_path():
    """The Claude Code binary, or "" -- searched by location, then PATH."""
    def find():
        for place in CLAUDE_PLACES:
            path = os.path.expanduser(place)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
        return shutil.which("claude") or ""
    return _memo("claude_path", find, ttl=60.0)


def _run(argv, timeout=15, stdin=None):
    """A short command, with its own environment sorted out.

    Two things a launched-from-Finder app cannot take for granted.

    PATH is launchd's, which holds none of the places a person installs things,
    so `which claude` finds nothing in the .app and everything in a terminal.

    USER is the one that actually caught us. Claude Code looks up its stored
    credentials by account name, and without USER in the environment
    `claude auth status` answers `loggedIn: false` -- not an error, just a
    confident no. The app would then have told someone perfectly signed in to
    go and sign in again. Finder does set USER, so this is belt and braces,
    but a check that lies in one environment will lie in another.
    """
    env = dict(os.environ)
    extra = [os.path.dirname(p) for p in
             (os.path.expanduser(x) for x in CLAUDE_PLACES) if os.path.dirname(p)]
    env["PATH"] = os.pathsep.join(
        dict.fromkeys(extra + env.get("PATH", "").split(os.pathsep) +
                      ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]))
    env.setdefault("HOME", os.path.expanduser("~"))
    if not env.get("USER"):
        try:
            import pwd
            env["USER"] = pwd.getpwuid(os.getuid()).pw_name
        except Exception:
            env["USER"] = os.path.basename(env["HOME"])
    try:
        done = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, env=env, input=stdin)
        return done.returncode, done.stdout, done.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)


def run_claude(argv, stdin=None, timeout=300):
    """A Claude Code call, with the environment sorted out and input on stdin.

    Public because the reasoning step needs the same PATH and USER handling
    that every other call here needs, and because a pack full of hostnames and
    ticket text has no business being in an argv that any process can read.
    """
    return _run(argv, timeout=timeout, stdin=stdin)


def claude_auth():
    """(logged_in, detail). Costs nothing: no model is called."""
    def ask():
        binary = claude_path()
        if not binary:
            return False, "not installed"
        code, out, err = _run([binary, "auth", "status"], timeout=20)
        if code != 0 and not out.strip():
            return False, (err or "could not be asked").strip().splitlines()[0][:120]
        try:
            info = json.loads(out)
        except ValueError:
            # Older builds print prose. Not worth guessing at: say so.
            return False, "could not read the answer from `claude auth status`"
        if not info.get("loggedIn"):
            return False, "not signed in"
        how = info.get("authMethod") or "signed in"
        plan = info.get("subscriptionType") or ""
        expires = (info.get("loginExpiresAt") or "")[:10]
        bits = [how] + ([plan] if plan else []) + ([f"until {expires}"] if expires else [])
        return True, ", ".join(bits)
    return _memo("claude_auth", ask)


def claude_probe():
    """Actually ask Claude something, and report what came back.

    `claude auth status` reads stored credentials; it does not prove the
    credentials can still be exchanged for a token from this process. There is
    at least one real case where status says signed in and a real call fails on
    "OAuth session expired and could not be refreshed" -- so a green tick based
    on status alone can promise something that does not work. This is the
    honest check, and it costs one trivial exchange.
    """
    binary = claude_path()
    if not binary:
        return False, "Claude Code isn't installed."
    code, out, err = _run(
        [binary, "-p", "Reply with exactly: READY", "--allowed-tools", "",
         "--output-format", "json"], timeout=120)
    text = (out or "").strip()
    try:
        info = json.loads(text)
    except ValueError:
        detail = (err or text or "no answer").strip().splitlines()
        return False, (detail[0][:160] if detail else "no answer")
    if info.get("is_error"):
        return False, str(info.get("result") or "it answered with an error")[:160]
    reply = str(info.get("result") or "").strip()
    if not reply:
        return False, "it answered with nothing"
    return True, f"Answered: {reply[:60]}"


def claude_check():
    binary = claude_path()
    if not binary:
        return Check(
            "claude", "Claude Code", False,
            "Not found on this Mac.",
            "Install it, then press Check. Reading a run works without it; "
            "turning that into a root cause does not.",
            "curl -fsSL https://claude.ai/install.sh | bash",
            terminal="Install it",
            note="Installing Claude Code. This is the official installer from "
                 "claude.ai.")
    ok, detail = claude_auth()
    if not ok:
        return Check("claude", "Claude Code", False, f"Found at {binary} — {detail}.",
                     "Sign in once — it opens your browser. This app never "
                     "sees the login.",
                     f"{binary} auth login",
                     terminal="Sign in",
                     note="Signing in to Claude. A browser will open; come "
                          "back here when it is done.")
    # Deliberately not called "ready": this is what the CLI says about its
    # stored credentials, which is not the same as a call working from here.
    return Check("claude", "Claude Code", True,
                 f"Signed in — {detail}.",
                 "Press Ask it something to prove a real call works; signed in "
                 "is not quite the same thing.", "")


# ---------------------------------------------------------------------------
# device-sw


def device_sw_path(cfg):
    return os.path.expanduser(cfg.get("device_sw_path") or DEVICE_SW_DEFAULT)


def device_sw_enabled(cfg):
    return bool(cfg.get("device_sw_enabled", False))


def _git(path, *args, timeout=20):
    return _run(["git", "-C", path, *args], timeout=timeout)


def device_sw_state(path):
    """(ok, detail) for a clone we mean to read, never to change."""
    def look():
        if not os.path.isdir(path):
            return False, "no folder there"
        if not os.path.isdir(os.path.join(path, ".git")):
            return False, "that folder is not a git clone"
        code, out, _ = _git(path, "remote", "get-url", "origin")
        remote = out.strip()
        if code != 0 or not remote:
            return False, "the clone has no origin remote"
        if DEVICE_SW_REMOTE not in remote:
            return False, f"origin is {remote}, which is not device-sw"
        code, out, _ = _git(path, "rev-list", "--count", "HEAD")
        commits = out.strip() if code == 0 else "?"
        code, out, _ = _git(path, "tag")
        tags = len(out.split()) if code == 0 else 0
        return True, f"{commits} commits, {tags} tags"
    return _memo(f"device_sw:{path}", look)


def device_sw_check(cfg):
    if not device_sw_enabled(cfg):
        return Check("device_sw", "device-sw", False,
                     "Off. Findings will cite log lines, not source.",
                     "Turn it on below if you have the repo cloned. It is only "
                     "ever read — never checked out, never written to.")
    path = device_sw_path(cfg)
    ok, detail = device_sw_state(path)
    if not ok:
        return Check("device_sw", "device-sw", False, f"{path} — {detail}.",
                     "Point it at a device-sw clone, or turn it off.",
                     f"git clone git@github.com:VitalBio/device-sw.git {path}")
    return Check("device_sw", "device-sw", True, f"{path} — {detail}.", "", "")


def has_commit(path, commit):
    """Is the build the logs name already in this clone?

    Reading source at an exact commit needs that commit present. It usually is,
    and a fetch is only worth the wait when it is not.
    """
    if not commit or not os.path.isdir(path):
        return False
    def look():
        code, out, _ = _git(path, "cat-file", "-t", commit, timeout=15)
        return code == 0 and out.strip() == "commit"
    return _memo(f"has:{path}:{commit}", look)


def fetch_commit(path, commit):
    """Fetch, then look again. Returns (got_it, what happened).

    The reason for the second half: a fetch that fails -- no network, no SSH
    key for a private repo, a remote that has gone -- and a fetch that works
    but simply does not have the commit both end with the commit absent. Those
    are different problems with different fixes, and a bare False tells the
    person neither. One real case on this machine: a build whose commit was
    never pushed, where every other explanation was wrong.

    Only the object database is written. No checkout, no branch change, so
    whatever the person has open stays as they left it.
    """
    if has_commit(path, commit):
        return True, "already here"
    code, _, err = _git(path, "fetch", "--all", "--tags", "--quiet", timeout=180)
    _cache.pop(f"device_sw:{path}", None)
    _cache.pop(f"has:{path}:{commit}", None)
    if code != 0:
        first = (err or "").strip().splitlines()
        return False, f"the fetch failed: {first[0][:120] if first else 'no reason given'}"
    if has_commit(path, commit):
        return True, "fetched"
    return False, ("fetched fine, and the remote does not have this commit — "
                   "it was probably built from code that was never pushed")


# ---------------------------------------------------------------------------
# Jira -- already set up by `glj --setup`, so this only reports


def jira_check():
    if scripts.jira_ready():
        return Check("jira", "Jira", True,
                     "Set up — a ticket can be read and an answer posted.", "", "")
    if scripts.jira_script():
        return Check("jira", "Jira", False, "Not set up on this Mac.",
                     "Press Set up — it asks for your site, your email and an "
                     "API token, and checks them against Jira before saving.",
                     "glj --setup")
    return Check("jira", "Jira", False, "The uploader isn't installed.",
                 "Re-run the installer to get it.", "")


def checks(cfg):
    """Every prerequisite, in the order they matter."""
    return [claude_check(), device_sw_check(cfg), jira_check()]


def summary(cfg):
    """One line for the page header: what analysis can do as things stand."""
    found = {c.key: c.ok for c in checks(cfg)}
    if not found["claude"]:
        return ("Reading a run works. Without Claude Code it stops at the "
                "evidence — nothing will judge it.")
    if found["device_sw"] and found["jira"]:
        return "Everything is here: logs, source and the ticket."
    missing = []
    if not found["device_sw"]:
        missing.append("no source to cite")
    if not found["jira"]:
        missing.append("no ticket to read or post to")
    return "Ready, with " + " and ".join(missing) + "."


# ---------------------------------------------------------------------------


def self_check(cfg=None):
    """`--check-analysis` on the built app.

    The point of this is the .app, not the source tree: PATH is the thing most
    likely to differ between them, and it is exactly what this depends on.
    """
    from data import config
    cfg = cfg if cfg is not None else config.load()
    print(f"claude binary : {claude_path() or 'not found'}")
    print(f"PATH as given : {os.environ.get('PATH', '')[:160]}")
    for check in checks(cfg):
        print(f"{check.title:<14}: {'ok  ' if check.ok else 'NO  '}{check.detail}")
        if check.hint:
            print(f"{'':14}  {check.hint}")
        if check.command:
            print(f"{'':14}  $ {check.command}")
    # Only in the diagnostic, never on a page refresh: this one costs a
    # round trip to Jira, and the point of it is the .app rather than the
    # source tree -- a bundle gets launchd's environment, not a shell's.
    from data import ticket
    if ticket.ready():
        ok, detail = ticket.whoami()
        print(f"{'Jira, live':<14}: {'ok  ' if ok else 'NO  '}{detail}")
    print(f"summary       : {summary(cfg)}")
    return 0
