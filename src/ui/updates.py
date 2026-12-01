"""
Checking whether a newer release exists.

The repo is private, so the plain GitHub releases URL can't answer without
credentials. The GitHub CLI already has the user's, which makes `gh` the one
thing on a lab Mac that can check without this app asking for a token of its own.
When `gh` isn't there, the app says so instead of pretending it is up to date.
"""

import json, shutil, subprocess

from app_info import APP_VERSION, REPO
from ui.common import version_tuple


def gh_available():
    return bool(shutil.which("gh"))


def latest_release():
    """(tag, notes, error). Any of the three may be empty."""
    if not gh_available():
        return "", "", "The GitHub CLI isn't installed, so this Mac can't check a private repo."
    try:
        out = subprocess.run(
            ["gh", "release", "view", "--repo", REPO, "--json", "tagName,body"],
            capture_output=True, text=True, timeout=25)
    except (OSError, subprocess.SubprocessError) as exc:
        return "", "", f"Couldn't run gh: {exc}"
    if out.returncode != 0:
        msg = (out.stderr or "").strip().splitlines()
        hint = msg[-1] if msg else f"gh exited with {out.returncode}"
        if "auth" in hint.lower() or "HTTP 404" in hint:
            hint += "   (try: gh auth login)"
        return "", "", hint
    try:
        data = json.loads(out.stdout)
    except ValueError:
        return "", "", "gh returned something unexpected."
    return data.get("tagName", ""), data.get("body", ""), ""


def is_newer(tag):
    """Is the published release ahead of what is running here?"""
    return bool(tag) and version_tuple(tag) > version_tuple(APP_VERSION)


def version_newer(a, b):
    """Is version a ahead of version b? True for a dev build ahead of the last tag."""
    return version_tuple(a) > version_tuple(b)
