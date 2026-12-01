"""
Keeping the app up to date, the way Test Tracker and Qave Inventory do it:
check on launch and hourly, download the new version in the background, then ask.
Nothing installs without someone clicking "Update now".

The one thing that differs here is getting at the download. Those repos are
public, so a plain HTTPS GET is enough. This one is private, so a release asset
needs a token. Three places are tried, in the order most likely to already be
set up on a lab Mac:

  1. GH_TOKEN / GITHUB_TOKEN in the environment
  2. the GitHub CLI, if it's installed and signed in
  3. git's own credential helper -- whatever answered when they cloned the repo

Someone who can clone this repo can read its releases, so (3) covers everyone
who followed the setup instructions, with no new tool to install.
"""

import json, os, plistlib, shutil, subprocess, sys, urllib.error, urllib.request
from urllib.parse import urlsplit

from PyQt5.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QLabel, QTextBrowser, QVBoxLayout)

from app_info import APP_TITLE, APP_VERSION, REPO
from data import config
from ui.common import small, version_tuple
from ui.theme import MUTED

ZIP_NAME = "Lore-Keeper-mac.zip"
UPDATES_DIR = os.path.join(config.DATA_DIR, "updates")
API = "https://api.github.com"
LATER_HOURS = 4            # how long "Ask me later" holds the pop-up off

_token_cache = []          # [] = not looked yet, [None] = looked and found nothing


# ── talking to GitHub ─────────────────────────────────────────────────────────

def _run(argv, **kw):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=20,
                              stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.SubprocessError):
        return None


def _token_from_git():
    """Ask git's credential helper for the github.com password it already stores.

    This is the token they typed when cloning. `git credential fill` reads the
    request on stdin and prints the answer; nothing is written anywhere.
    """
    try:
        out = subprocess.run(["git", "credential", "fill"],
                             input="protocol=https\nhost=github.com\n\n",
                             capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    if out.returncode != 0:
        return ""
    for line in out.stdout.splitlines():
        if line.startswith("password="):
            return line[len("password="):].strip()
    return ""


def github_token():
    """A token that can read this private repo, or "" if there isn't one."""
    if _token_cache:
        return _token_cache[0] or ""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token and shutil.which("gh"):
        out = _run(["gh", "auth", "token"])
        if out is not None and out.returncode == 0:
            token = out.stdout.strip()
    if not token:
        token = _token_from_git()
    _token_cache.append(token or None)
    return token


def _request(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url)
    req.add_header("Accept", accept)
    req.add_header("User-Agent", "lore-keeper-updater")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    token = github_token()
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    return req


class _StripAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """Drop the Authorization header when a redirect leaves github.com.

    A release asset redirects to signed object storage, which rejects a request
    that carries a second set of credentials. Forwarding the header there turns
    a working download into a 400.
    """

    GITHUB_HOSTS = ("api.github.com", "github.com")

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urlsplit(newurl).hostname not in self.GITHUB_HOSTS:
            for name in list(new.headers):
                if name.lower() == "authorization":
                    del new.headers[name]
        return new


_opener = urllib.request.build_opener(_StripAuthOnRedirect)


def _api_json(path):
    with _opener.open(_request(API + path), timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def latest_release():
    """(tag, notes, zip_asset_url, error). Any of the first three may be empty."""
    try:
        rel = _api_json(f"/repos/{REPO}/releases/latest")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return "", "", "", ("Can't read this repo's releases. Sign in with  gh auth login  "
                                "in a terminal, or set GH_TOKEN.")
        if exc.code == 404:
            return "", "", "", "No published release yet."
        return "", "", "", f"GitHub said {exc.code}."
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return "", "", "", f"Couldn't reach GitHub: {exc}"

    tag = rel.get("tag_name", "")
    notes = rel.get("body", "") or ""
    asset = next((a for a in rel.get("assets", []) if a.get("name") == ZIP_NAME), None)
    return tag, notes, (asset or {}).get("url", ""), ""


def is_newer(tag):
    """Is the published release ahead of what is running here?"""
    return bool(tag) and version_tuple(tag) > version_tuple(APP_VERSION)


def version_newer(a, b):
    """Is version a ahead of version b? True for a dev build ahead of the last tag."""
    return version_tuple(a) > version_tuple(b)


# ── the running app ───────────────────────────────────────────────────────────

def app_bundle():
    """The running The Lore Keeper.app, or None when run from source (or not on a Mac)."""
    if not (getattr(sys, "frozen", False) and sys.platform == "darwin"):
        return None
    p = os.path.abspath(sys.executable)
    while p != "/" and not p.endswith(".app"):
        p = os.path.dirname(p)
    return p if p.endswith(".app") else None


def can_update_itself():
    """Can this copy replace itself — is the folder it sits in writable?"""
    b = app_bundle()
    return bool(b) and os.access(os.path.dirname(b), os.W_OK)


def bundle_version(app):
    """The version in an .app's Info.plist, as a tuple (or None)."""
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as fh:
            return version_tuple(plistlib.load(fh).get("CFBundleShortVersionString"))
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


# ── downloading ───────────────────────────────────────────────────────────────

def download_update(tag, asset_url, folder=None):
    """Fetch release `tag` and unpack it. Returns the unpacked .app once its
    Info.plist says it really is that version. Meant to run in the background."""
    folder = folder or UPDATES_DIR
    want = version_tuple(tag)
    dest = os.path.join(folder, tag.lstrip("v"))
    app = os.path.join(dest, f"{APP_TITLE}.app")
    if bundle_version(app) == want:
        return app                                   # already downloaded
    if not asset_url:
        raise RuntimeError(f"{tag} has no {ZIP_NAME} attached to it.")

    shutil.rmtree(folder, ignore_errors=True)        # an older download, never installed
    os.makedirs(dest)
    zp = os.path.join(dest, "app.zip")
    req = _request(asset_url, accept="application/octet-stream")
    with _opener.open(req, timeout=60) as resp, open(zp + ".part", "wb") as fh:
        shutil.copyfileobj(resp, fh, 1 << 20)
    os.replace(zp + ".part", zp)

    subprocess.run(["/usr/bin/ditto", "-x", "-k", zp, dest], check=True, capture_output=True)
    os.remove(zp)
    got = bundle_version(app)
    if got != want:
        shutil.rmtree(folder, ignore_errors=True)
        raise RuntimeError(f"the download says it is {got}, not {tag}.")
    subprocess.run(["/usr/bin/xattr", "-dr", "com.apple.quarantine", app], capture_output=True)
    return app


# ── swapping it in ────────────────────────────────────────────────────────────

def swap_script(old, new, pid, relaunch, folder=None):
    """A shell script that waits for this app (pid) to close, puts `new` in place
    of `old`, and reopens it. The new copy is moved next to the old one first, so
    the switch itself is two renames and there is no moment with no app there."""
    from shlex import quote
    folder = folder or UPDATES_DIR
    return f"""
old={quote(old)}; new={quote(new)}
# Wait for it to go. `kill -0` alone isn't enough: a process whose parent
# hasn't reaped it is a zombie, still answering yes, and we'd sit here for the
# full minute before swapping. An empty or Z state means it is really finished.
for i in $(seq 1 120); do
    state="$(ps -o state= -p {pid} 2>/dev/null || true)"
    case "$state" in ""|Z*) break ;; esac
    sleep 0.5
done
kill -9 {pid} 2>/dev/null && sleep 1
rm -rf "$old.new" "$old.old"
mv "$new" "$old.new" || exit 1
if mv "$old" "$old.old"; then
    if mv "$old.new" "$old"; then rm -rf "$old.old"; else mv "$old.old" "$old"; fi
fi
rm -rf "$old.new" {quote(folder)}
{'open -g "$old"' if relaunch == "background" else 'open "$old"' if relaunch else ''}
"""


def apply_update(new_app, relaunch=True):
    """Start the swap; the caller then quits the app."""
    subprocess.Popen(["/bin/bash", "-c",
                      swap_script(app_bundle(), new_app, os.getpid(), relaunch)],
                     start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def tidy_after_update():
    """Remove what an interrupted swap may have left next to the app."""
    b = app_bundle()
    if b and os.path.isdir(b):
        for extra in (b + ".new", b + ".old"):
            shutil.rmtree(extra, ignore_errors=True)


# ── the pop-up ────────────────────────────────────────────────────────────────

class UpdateOfferDialog(QDialog):
    """A new version is downloaded and ready: Update now, or Ask me later."""

    def __init__(self, win, tag, notes=""):
        super().__init__(win)
        self.setWindowTitle("Update available")
        self.resize(560, 460)
        root = QVBoxLayout(self)
        root.setSpacing(10)

        title = QLabel(f"{APP_TITLE} {tag} is available")
        title.setStyleSheet("font-size:18px; font-weight:700;")
        root.addWidget(title)
        sub = small(f"You have v{APP_VERSION}. Updating takes a few seconds: the app "
                    f"restarts on the page you were on. Your logs and history are "
                    f"untouched.", MUTED, 12)
        sub.setWordWrap(True)
        root.addWidget(sub)

        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(True)
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setStyleSheet("QTextBrowser { background: transparent; font-size:13px; }")
        self.view.setMarkdown(notes or
                              f"[See what's new in {tag} on GitHub]"
                              f"(https://github.com/{REPO}/releases/tag/{tag})")
        root.addWidget(self.view, 1)

        buttons = QDialogButtonBox()
        later = buttons.addButton("Ask me later", QDialogButtonBox.RejectRole)
        now = buttons.addButton("Update now", QDialogButtonBox.AcceptRole)
        now.setObjectName("primary")
        now.setDefault(True)
        later.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
