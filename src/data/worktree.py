r"""
The build the logs name, checked out where you can read it.

`source.py` already answers "which code raised this line" without touching
anything: `git show <commit>:<path>` reads straight out of the object
database, so a finding cites the exact build without the clone ever moving.
That is the right design for the analysis and it stays.

What it does not give you is somewhere to *browse*. Having read a finding
about `host/conductor/src/subsystem/mod.rs:495` at build 4.20.12, the next
thing anyone wants is that file open in their editor, with its neighbours,
at that build -- and the obvious way to get it, `git checkout`, is the one
thing this tool must not do. The clone is the person's, `develop` is usually
what they have open, and moving their HEAD under them to satisfy a report is
not a trade worth making. It is also the kind of thing you only notice went
wrong later.

So: `git worktree`. A second folder, checked out at the build, sharing the
one object database. Their checkout, their branch and anything uncommitted
stay exactly as they were. What it does write is `.git/worktrees/<name>` in
the clone -- bookkeeping, not a change to any file they have open -- and that
is the honest limit of "nothing is touched".

Tags look like this in device-sw:

    gen-4/v4.20.12          -> e3c0ce274c
    gen-4/v4.21.2           -> a384f5ab8b
    nightly/develop-2026-12-02

so the version in a log line -- `4.20.12-e3c0ce2` -- is a tag lookup and not
a guess. The short hash is carried too, and the two are checked against each
other: when a tag named for the version points somewhere else, the commit the
logs name wins, because that is the code that actually ran. A tag is a label
someone moved; the hash in the log is evidence.
"""

import os
import re
import shutil
import subprocess

from data import config

# Where the extra checkouts live. Deliberately not beside the clone: that
# folder is the person's, and filling it with directories they did not make
# is how a tool wears out its welcome.
ROOT = os.path.join(config.DATA_DIR, "device-sw")

# How many to keep before the oldest is reaped. Each is a full checkout --
# about 110 MB in device-sw -- so this is a disk budget, not a preference.
KEEP = 3

# `gen-4/v4.20.12`, `v4.20.12`, `4.20.12`. The version has to sit at the end
# and on a boundary, so `v4.20.1` never matches the tag for `4.20.12`.
def _tag_re(version):
    return re.compile(r"(?:^|/)v?" + re.escape(version) + r"$")


def _git(repo, *args, timeout=60):
    try:
        done = subprocess.run(["git", "-C", repo, *args], capture_output=True,
                              text=True, timeout=timeout)
        return done.returncode, done.stdout, done.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def tags_for(repo, version):
    """Every tag naming this version, newest first."""
    if not version or not os.path.isdir(repo):
        return []
    code, out, _ = _git(repo, "tag", "--sort=-creatordate")
    if code != 0:
        return []
    pattern = _tag_re(version)
    return [tag for tag in out.split() if pattern.search(tag)]


def commit_of(repo, ref):
    code, out, _ = _git(repo, "rev-parse", f"{ref}^{{commit}}")
    return out.strip() if code == 0 else ""


def pick(repo, version, commit=""):
    """What to check out for this build. (ref, note).

    The note is for the person, and says which of the two sources was used
    and whether they agreed -- a tag that disagrees with the hash in the log
    is worth knowing about rather than quietly resolving.
    """
    tags = tags_for(repo, version)
    if commit:
        for tag in tags:
            if commit_of(repo, tag).startswith(commit):
                return tag, f"tag {tag}, which is the commit the logs name"
        if tags:
            return commit, (f"commit {commit} from the logs — {tags[0]} is "
                            f"named for {version} but points elsewhere")
        return commit, f"commit {commit} from the logs; no tag names {version}"
    if tags:
        return tags[0], f"tag {tags[0]}"
    return "", f"nothing in the clone names {version}"


def _folder(ref):
    """A readable folder name that is still a single path component."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", ref).strip("-") or "build"
    return os.path.join(ROOT, safe[:60])


def existing():
    """[(path, ref)] for the checkouts this app has made."""
    out = []
    for name in sorted(os.listdir(ROOT)) if os.path.isdir(ROOT) else []:
        path = os.path.join(ROOT, name)
        if not os.path.isdir(path):
            continue
        code, head, _ = _git(path, "rev-parse", "--short", "HEAD")
        out.append((path, head.strip() if code == 0 else "?"))
    return out


def ensure(repo, version, commit="", on_note=None):
    """A folder holding this build, made if it is not there. (path, detail).

    Idempotent: asked twice for the same build, the second call is a stat.
    """
    def say(text):
        if on_note:
            on_note(text)

    if not os.path.isdir(os.path.join(repo, ".git")):
        return "", f"{repo} is not a git clone."

    ref, note = pick(repo, version, commit)
    if not ref:
        return "", (f"{note}. Fetching may help if the build is newer than "
                    "the last time this clone was updated.")

    path = _folder(ref)
    if os.path.isdir(os.path.join(path, ".git")) or os.path.isfile(
            os.path.join(path, ".git")):
        return path, f"already here, at {note}"

    say(f"Checking out {note}…")
    _git(repo, "worktree", "prune")
    os.makedirs(ROOT, exist_ok=True)
    # --detach: no branch is created, so nothing here can be pushed by
    # accident and the clone's branch list is left alone.
    code, _, err = _git(repo, "worktree", "add", "--detach", "--quiet",
                        path, ref, timeout=600)
    if code != 0:
        first = (err or "").strip().splitlines()
        return "", (f"Could not check out {ref}: "
                    f"{first[0][:160] if first else 'git gave no reason'}")
    _reap(repo, keep=KEEP)
    return path, f"checked out at {note}"


def remove(repo, path):
    """Take one checkout away, and the clone's note of it. (ok, detail)."""
    if not path or not os.path.isdir(path):
        return False, "no folder there"
    if os.path.realpath(path) == os.path.realpath(repo):
        # Belt and braces. Nothing calls this with the clone, and if anything
        # ever does it must not delete the person's own checkout.
        return False, "that is the clone itself, not a checkout this app made"
    if not os.path.realpath(path).startswith(os.path.realpath(ROOT) + os.sep):
        return False, "that folder is not one of ours"
    code, _, err = _git(repo, "worktree", "remove", "--force", path)
    if code != 0:
        shutil.rmtree(path, ignore_errors=True)
        _git(repo, "worktree", "prune")
    return (not os.path.isdir(path)), (err or "").strip()[:160]


def _reap(repo, keep):
    """Keep the newest few. Each is a full checkout, so this is disk."""
    folders = [(os.path.getmtime(p), p) for p, _ in existing()]
    for _, path in sorted(folders, reverse=True)[keep:]:
        remove(repo, path)
