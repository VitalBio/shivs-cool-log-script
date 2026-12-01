"""
The bridge to the shell scripts.

The scripts stay the engine: this module finds them, asks them what hosts, device
types and services exist, and builds the exact `gl` command line a fetch needs.
Nothing here re-implements their logic, so the app and the terminal can never
disagree about what a device type means.
"""

import os, re, shlex, subprocess

LOG_ROOT = os.path.expanduser("~")
ARCHIVE_DIR = "OLD_LOGS"

FETCH_NAME = "shivs_cool_log_script.sh"
MENU_NAME  = "shivs_log_menu.sh"
JIRA_NAME  = "shivs_jira_upload.sh"

HOSTS_FILE  = os.path.join(LOG_ROOT, ".gl_hosts")
JIRA_CONF   = os.path.join(LOG_ROOT, ".gl_jira")


def _find(name):
    """The installed copy in ~ wins; the repo copy is the fallback when run from source."""
    home = os.path.join(LOG_ROOT, name)
    if os.access(home, os.X_OK):
        return home
    repo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", name)
    repo = os.path.normpath(repo)
    return repo if os.access(repo, os.X_OK) else ""


def fetch_script(): return _find(FETCH_NAME)
def menu_script():  return _find(MENU_NAME)
def jira_script():  return _find(JIRA_NAME)


def missing():
    """Names of the scripts this app needs but can't find, for the setup warning."""
    return [n for n, p in ((FETCH_NAME, fetch_script()), (MENU_NAME, menu_script())) if not p]


def jira_ready():
    """True once `glj --setup` has been run, so the Jira bits can stay hidden until then."""
    return bool(jira_script()) and os.path.exists(JIRA_CONF)


def _ask(script, *args, default="", timeout=10):
    """Run one of the scripts' --list-*/--default-* queries and return its output.

    An older copy of a script won't recognise a newer query and will fall through
    to its normal behaviour, so these run with a short leash and no terminal: the
    answer is a fallback, not a hang.
    """
    if not script:
        return default
    try:
        out = subprocess.run([script, *args], cwd=LOG_ROOT, capture_output=True,
                             text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return default
    return out.stdout.strip() if out.returncode == 0 else default


# ── what the scripts know ─────────────────────────────────────────────────────

def device_types():
    return _ask(fetch_script(), "--list-types").split()

def services_for(device_type):
    return _ask(fetch_script(), "--list-services", device_type).split()

def default_type_for(host):
    return _ask(fetch_script(), "--default-type", host)

def ssh_target(host):
    """"user@host" or bare "host" — the same answer the fetch script uses."""
    return _ask(fetch_script(), "--ssh-target", host, default=host) or host

def hosts():
    """Every device worth offering, most recently pulled first.

    The menu is the source of truth, since its list is the one `glm` shows. A
    copy of the menu too old to answer `--list-hosts` sends us to the files
    instead: the devices added by hand, plus any that already have a log folder.
    """
    listed = _ask(menu_script(), "--list-hosts", timeout=5).split()
    if listed:
        return listed
    found = set()
    try:
        with open(HOSTS_FILE) as fh:
            found |= {ln.strip() for ln in fh if ln.strip()}
    except OSError:
        pass
    found |= _hosts_with_logs()
    return sorted(found)


# A device folder is named after the host. Anything else that ended up in a
# LOGS_* folder -- a stray date, a name with a quote in it from a fat-fingered
# run -- is not a device, so it doesn't belong in the picker.
_HOSTNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _looks_like_host(name):
    return bool(_HOSTNAME.match(name)) and any(c.isalpha() for c in name)


def _hosts_with_logs():
    """Device names taken from the log folders already on this Mac."""
    out = set()
    for base in (LOG_ROOT, os.path.join(LOG_ROOT, ARCHIVE_DIR)):
        try:
            days = [d for d in os.listdir(base) if d.startswith("LOGS_")]
        except OSError:
            continue
        for day in days:
            try:
                out |= {h for h in os.listdir(os.path.join(base, day))
                        if _looks_like_host(h)}
            except OSError:
                pass
    return out

def remember_host(host):
    """Add a hand-typed host to ~/.gl_hosts, the same file the menu reads."""
    if host in hosts():
        return
    with open(HOSTS_FILE, "a") as fh:
        fh.write(host + "\n")


def short_services(device_type):
    """"cc-driver-integrated.service …" → "cc, conductor", for the subtitle under a picker."""
    out = []
    for s in services_for(device_type):
        for suffix in (".service", "-integrated", "-driver"):
            if s.endswith(suffix):
                s = s[: -len(suffix)]
        out.append(s)
    return ", ".join(out)


# ── building a fetch ──────────────────────────────────────────────────────────

def fetch_command(host, device_type, minutes=None, since=None, until=None, nickname=""):
    """The argv for one fetch, and the `gl …` line to show the user so they can learn it."""
    script = fetch_script()
    argv = [script]
    pretty = ["gl"]
    if nickname:
        argv += ["-n", nickname]
        pretty += ["-n", shlex.quote(nickname)]
    argv += [host, device_type]
    pretty += [host, device_type]
    if since and until:
        argv += [since, until]
        pretty += [shlex.quote(since), shlex.quote(until)]
    elif minutes is not None:
        argv += [str(minutes)]
        pretty += [str(minutes)]
    return argv, " ".join(pretty)


def follow_command(host):
    """`gl <host>` — stream conductor's journal, saving nothing."""
    return [fetch_script(), host], f"gl {host}"
