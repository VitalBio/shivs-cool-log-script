"""
The bridge to the shell scripts.

The scripts stay the engine: this module finds them, asks them what hosts, device
types and services exist, and builds the exact `gl` command line a fetch needs.
Nothing here re-implements their logic, so the app and the terminal can never
disagree about what a device type means.
"""

import datetime, os, re, shlex, shutil, subprocess, sys, time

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


# Every question here is a subprocess, and the device list is the slow one: the
# menu stats every log folder to put the most recently used first, which is ~170ms.
# Switching to a page that asks three of these was a visible stutter, so the
# answers are remembered. They only change when a script file does, so the cache
# is keyed on their mtimes; the device list gets a time limit on top, because it
# also depends on the log folders rather than only on the script.
_CACHE = {}


def _script_stamp():
    out = []
    for path in (fetch_script(), menu_script()):
        try:
            out.append(os.path.getmtime(path))
        except OSError:
            out.append(0)
    return tuple(out)


def _memo(key, compute, ttl=0):
    stamp, now = _script_stamp(), time.monotonic()
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == stamp and (not ttl or now - hit[1] < ttl):
        return hit[2]
    value = compute()
    _CACHE[key] = (stamp, now, value)
    return value


def invalidate():
    """Forget the remembered answers — after a fetch, or a new device, or an
    update that replaced the scripts themselves."""
    _CACHE.clear()


def warm():
    """Ask everything once, off the UI thread, so the first page switch is quick."""
    hosts()
    for device_type in device_types():
        short_services(device_type)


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
    return _memo("types", lambda: _ask(fetch_script(), "--list-types").split())

def services_for(device_type):
    return _memo(("services", device_type),
                 lambda: _ask(fetch_script(), "--list-services", device_type).split())

def default_type_for(host):
    return _memo(("default", host),
                 lambda: _ask(fetch_script(), "--default-type", host))

def ssh_target(host):
    """"user@host" or bare "host" — the same answer the fetch script uses."""
    return _memo(("ssh", host),
                 lambda: _ask(fetch_script(), "--ssh-target", host, default=host) or host)


def ssh_name_for(host):
    """The full network name for a device, or "" when it is reached by the name
    you type. A QA instrument answers to its short name plus a mainboard number."""
    return _memo(("ssh-name", host),
                 lambda: _ask(fetch_script(), "--ssh-name", host))

def home_mode():
    """Is work-from-home on? Read from the script, which owns the flag file.

    Short ttl because `gl home on` in a terminal is just as valid a way to
    change it as the checkbox, and the window shouldn't go on claiming
    otherwise.
    """
    return _memo("home", lambda: _ask(fetch_script(), "--home") == "on", ttl=5)


def set_home_mode(on):
    """Turn it on or off through the script, so `gl` in a terminal agrees."""
    _ask(fetch_script(), "home", "on" if on else "off")
    invalidate()


def hosts():
    """Every device worth offering, most recently pulled first.

    The menu is the source of truth, since its list is the one `glm` shows. A
    copy of the menu too old to answer `--list-hosts` sends us to the files
    instead: the devices added by hand, plus any that already have a log folder.
    """
    return _memo("hosts", _hosts_now, ttl=60)


def _hosts_now():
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
    invalidate()


def short_services(device_type):
    """"cc-driver-integrated.service …" → "cc, conductor", for the subtitle under a picker."""
    return _memo(("short", device_type), lambda: _short_services_now(device_type))


def _short_services_now(device_type):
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


# ── keeping the shell scripts current ────────────────────────────────────────
#
# The app is only a window; the scripts in your home folder are what actually
# runs. An app update that left those behind would be the worst of both worlds,
# so the .app carries a copy of all three and offers to put them in place.

_VERSION_LINE = re.compile(r"^# VERSION:\s*([0-9]+(?:\.[0-9]+)*)", re.MULTILINE)


def bundled(name):
    """The copy of a script carried inside the .app, or in the repo when run from source."""
    roots = [os.path.join(getattr(sys, "_MEIPASS", ""), "scripts"),
             os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                           "..", ".."))]
    for root in roots:
        path = os.path.join(root, name)
        if root and os.path.exists(path):
            return path
    return ""


def version_of(path):
    """The `# VERSION: x.y.z` line as a tuple, or () when there isn't one."""
    try:
        with open(path) as fh:
            head = fh.read(2048)
    except OSError:
        return ()
    match = _VERSION_LINE.search(head)
    return tuple(int(n) for n in match.group(1).split(".")) if match else ()


# Lines that are *meant* to differ between the copy in the app and the copy in
# someone's home folder, and so say nothing about whether the script changed:
#
#   # VERSION:   one number covers the app and all three scripts, so a release
#               that only touched the app still moves theirs
#   SSH_USER=   the installer writes the lab account name in. An installed copy
#               therefore differs here for ever, which once made every script
#               look permanently out of date.
_NOT_A_DIFFERENCE = ("# VERSION:", "SSH_USER=")


def _body(path):
    """The script with the personalised lines taken out, for comparing two copies."""
    try:
        with open(path) as fh:
            return "".join(ln for ln in fh
                           if not ln.startswith(_NOT_A_DIFFERENCE))
    except OSError:
        return ""


def stale():
    """[(name, installed version, bundled version)] for scripts worth replacing.

    An installed script with no version line at all counts as stale: every
    version that has one is newer than one that doesn't.
    """
    out = []
    for name in (FETCH_NAME, MENU_NAME, JIRA_NAME):
        src = bundled(name)
        if not src:
            continue
        dst = os.path.join(LOG_ROOT, name)
        theirs, ours = version_of(dst), version_of(src)
        if not ours or ours <= theirs:
            continue
        if _body(src) == _body(dst):
            continue            # same script, newer number: nothing to do
        out.append((name, ".".join(map(str, theirs)) or "none", ".".join(map(str, ours))))
    return out


def _ssh_user_in(path):
    try:
        with open(path) as fh:
            for line in fh:
                if line.startswith("SSH_USER="):
                    return line.split("=", 1)[1].strip().strip('"')
                if line.startswith("SSH_USER=\"${LOG_SSH_USER"):
                    break
    except OSError:
        pass
    return ""


def refresh_from_bundle():
    """Replace the home-folder scripts with the ones in the app. Keeps your lab
    account name, and leaves a timestamped backup of whatever was there.

    Returns (updated names, error message).
    """
    stamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    updated = []
    for name, _, _ in stale():
        src, dst = bundled(name), os.path.join(LOG_ROOT, name)
        if not src:
            continue
        keep_user = _ssh_user_in(dst) if name == FETCH_NAME else ""
        try:
            if os.path.exists(dst):
                shutil.copy2(dst, f"{dst}.backup-{stamp}")
            shutil.copy2(src, dst)
            os.chmod(dst, 0o755)
            if keep_user:
                _set_ssh_user(dst, keep_user)
        except OSError as exc:
            return updated, f"Couldn't replace {name}: {exc}"
        updated.append(name)
    if updated:
        invalidate()           # the scripts themselves changed under us
    return updated, ""


def sync_version_lines():
    """Make the `# VERSION:` line in each installed script match the app's copy.

    A release moves one number across the app and all three scripts, so a script
    the release didn't touch still gets a new number. Replacing the whole file
    for that would be noise; leaving it alone means the numbers drift apart and
    "is my gl the one this app expects?" stops being answerable by looking.

    So just the line is rewritten. It is a comment, nothing executes differently,
    and there is nothing worth backing up.
    """
    changed = []
    for name in (FETCH_NAME, MENU_NAME, JIRA_NAME):
        src = bundled(name)
        dst = os.path.join(LOG_ROOT, name)
        if not src or not os.path.exists(dst):
            continue
        ours = version_of(src)
        if not ours or ours == version_of(dst):
            continue
        if _body(src) != _body(dst):
            continue            # a real difference; refresh_from_bundle handles it
        try:
            with open(src) as fh:
                wanted = next((ln for ln in fh if ln.startswith("# VERSION:")), "")
            if not wanted:
                continue
            with open(dst) as fh:
                lines = fh.readlines()
            for i, line in enumerate(lines):
                if line.startswith("# VERSION:"):
                    lines[i] = wanted
                    break
            else:
                continue
            with open(dst, "w") as fh:
                fh.writelines(lines)
        except OSError:
            continue
        changed.append(name)
    return changed


def versions():
    """[(name, installed version, bundled version)] for every script, for Settings."""
    out = []
    for name in (FETCH_NAME, MENU_NAME, JIRA_NAME):
        dst = os.path.join(LOG_ROOT, name)
        theirs = ".".join(map(str, version_of(dst))) if os.path.exists(dst) else ""
        ours = ".".join(map(str, version_of(bundled(name)))) if bundled(name) else ""
        out.append((name, theirs, ours))
    return out


def _set_ssh_user(path, user):
    """Put the lab account name back into a freshly copied script.

    Only the empty default is replaced, exactly as the installer does it, so a
    script that already names someone is left alone.
    """
    try:
        with open(path) as fh:
            text = fh.read()
        if 'SSH_USER=""' in text:
            with open(path, "w") as fh:
                fh.write(text.replace('SSH_USER=""', f'SSH_USER="{user}"', 1))
    except OSError:
        pass
