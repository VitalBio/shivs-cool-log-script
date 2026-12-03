"""
Turning a log line back into the code that wrote it.

Every line these devices log carries where it came from:

    [WARN ] <vital_host_shared::unix::problink_over_fd:302> channel queue overflow

That is a crate, a module path and a line number, and the line also carries the
build -- `4.20.12-e3c0ce2` -- whose short hash is a commit in device-sw. So
"which code raised this" is a lookup, not a search. It matters that it is a
lookup: grepping for the message text finds four identical `warn!` calls in
four crates, and picking one of them is a guess dressed up as evidence.

Nothing here writes to the clone. No checkout, no branch change, no reset --
`git show <commit>:<path>` reads straight out of the object database, so
whatever the person has open stays exactly as they left it. A fetch happens
only when the commit is genuinely absent, and only when asked for.

The crate-to-folder map has to come from the manifests. It cannot be guessed:

    cc-driver            -> host/cc
    ch-driver            -> host/ch
    fixture-driver       -> host/fixture
    vital-host-shared    -> host/shared

and Rust writes crate names with underscores in module paths, so the name in
the log is not even the name in the manifest.
"""

import os
import re
import subprocess
import time

# `conductor::http::internet::probes:77` -> module path and line.
WHERE_RE = re.compile(r"^(?P<module>[A-Za-z_][A-Za-z0-9_:]*?)(?::(?P<line>\d+))?$")

# One `git grep` reads every manifest at a commit in a single process. The
# duplicate hits are [[bin]] sections repeating the package name, so the first
# hit in each file -- the one under [package] -- is the one to keep.
NAME_RE = re.compile(r'^(?P<commit>[^:]+):(?P<path>[^:]+):(?P<line>\d+):name = "(?P<name>[^"]+)"')

# `git grep -n <commit>` prints `<commit>:<path>:<line>:<text>`.
GREP_RE = re.compile(r"^[^:]+:([^:]+):(\d+):")

CACHE_TTL = 300.0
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
    _cache.clear()


def _git(repo, *args, timeout=30):
    try:
        done = subprocess.run(["git", "-C", repo, *args], capture_output=True,
                              text=True, timeout=timeout)
        return done.returncode, done.stdout, done.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)


# ---------------------------------------------------------------------------


class Location:
    """Where a log line came from, and the code that is there."""

    def __init__(self, module, line_no, path="", lines=(), first_line=0,
                 crate="", missing=""):
        self.module = module
        self.line_no = line_no
        self.path = path              # repo-relative, e.g. host/shared/src/...
        self.lines = list(lines)      # the snippet, in order
        self.first_line = first_line  # what self.lines[0] is numbered
        self.crate = crate
        self.missing = missing        # why there is nothing, when there isn't
        self.inline_of = ""           # module written inline in this file
        self.is_target = False        # a tracing target, not a module at all

    def found(self):
        """A file, and no reason why it isn't the right one.

        Both halves matter. A line number past the end of the file means the
        build in the logs is not the build in the clone, and `path` is still
        set so the message can name the file -- but citing it would print
        `csv.rs:99999`, a reference to a line that does not exist. That is the
        guess-dressed-as-evidence this module exists to avoid, so a Location
        carrying a reason is never a find.
        """
        return bool(self.path) and not self.missing

    def cite(self):
        """`host/shared/src/unix/problink_over_fd.rs:302` -- what goes in a finding."""
        if not self.found():
            return ""
        return f"{self.path}:{self.line_no}" if self.line_no else self.path

    def text(self):
        """The line itself, stripped."""
        if not self.lines or not self.line_no:
            return ""
        index = self.line_no - self.first_line
        if 0 <= index < len(self.lines):
            return self.lines[index].strip()
        return ""

    def to_dict(self):
        return {"module": self.module, "line": self.line_no, "crate": self.crate,
                "path": self.path, "cite": self.cite(), "source": self.text(),
                "inline_of": self.inline_of, "is_target": self.is_target,
                "missing": self.missing}


# ---------------------------------------------------------------------------


def have_commit(repo, commit):
    """Is this build in the clone? Cached, because everything else assumes it.

    Worth its own check rather than letting the failure fall through. Without
    it, `git grep` at an unknown commit simply fails, the crate map comes back
    empty, and every single lookup is then told that `conductor` is not a crate
    in device-sw -- a confident, wrong answer blaming the crate for a missing
    build. A tool that cites source has to be most careful exactly where it
    cannot.
    """
    def look():
        code, out, _ = _git(repo, "cat-file", "-t", commit, timeout=15)
        return code == 0 and out.strip() == "commit"
    return _memo(f"commit:{repo}:{commit}", look)


def crate_map(repo, commit):
    """{package name: folder} at a commit, read from every Cargo.toml."""
    def build():
        code, out, _ = _git(repo, "grep", "-n", "^name = ", commit, "--", "*Cargo.toml")
        if code != 0:
            return {}
        found = {}
        seen_file = set()
        for raw in out.splitlines():
            m = NAME_RE.match(raw)
            if not m:
                continue
            path = m.group("path")
            if path in seen_file:        # [[bin]] repeating the package name
                continue
            seen_file.add(path)
            folder = os.path.dirname(path)
            found[m.group("name")] = folder
        return found
    return _memo(f"crates:{repo}:{commit}", build)


def _crate_folder(repo, commit, ident):
    """A crate as Rust spells it in a module path -> its folder, or ""."""
    crates = crate_map(repo, commit)
    for name in (ident, ident.replace("_", "-")):
        if name in crates:
            return crates[name]
    return ""


def _candidates(folder, parts):
    """Where a module's file could be, most likely first.

    Rust allows `foo.rs` and `foo/mod.rs` for the same module, and a crate root
    is lib.rs or main.rs. A `#[path]` attribute can put it anywhere at all,
    which is why a miss here falls back to searching for the basename.
    """
    src = f"{folder}/src"
    if not parts:
        return [f"{src}/lib.rs", f"{src}/main.rs"]
    joined = "/".join(parts)
    return [f"{src}/{joined}.rs", f"{src}/{joined}/mod.rs"]


def _read(repo, commit, path):
    code, out, _ = _git(repo, "show", f"{commit}:{path}")
    return out if code == 0 else None


def _find_by_name(repo, commit, folder, basename):
    """Last resort: one file of that name under the crate."""
    code, out, _ = _git(repo, "ls-tree", "-r", "--name-only", commit, "--", folder)
    if code != 0:
        return ""
    hits = [p for p in out.splitlines() if os.path.basename(p) == f"{basename}.rs"]
    return hits[0] if len(hits) == 1 else ""


def resolve(repo, commit, where, context=4):
    """`module::path:line` at a commit -> a Location.

    A Location that found nothing says why, in words meant for a person: an
    unresolved citation should read as "this is a third-party crate", never as
    a blank space the reader has to interpret.
    """
    match = WHERE_RE.match((where or "").strip())
    if not match:
        return Location(where or "", 0, missing="not a module path")
    module = match.group("module")
    line_no = int(match.group("line") or 0)
    parts = module.split("::")
    ident, rest = parts[0], parts[1:]

    if not os.path.isdir(repo):
        return Location(module, line_no, crate=ident,
                        missing="no device-sw clone to read")

    if not have_commit(repo, commit):
        return Location(module, line_no, crate=ident,
                        missing=f"build {commit[:9]} isn't in the device-sw "
                                "clone, so nothing here can be cited — fetch "
                                "it and try again")

    if not crate_map(repo, commit):
        # Belt and braces for the same failure arriving another way: an empty
        # map must never be read as "none of these are device-sw crates".
        return Location(module, line_no, crate=ident,
                        missing=f"could not read the Cargo manifests at "
                                f"{commit[:9]}, so no crate can be located")

    folder = _crate_folder(repo, commit, ident)
    if not folder:
        # Not every "module" in a log is a module. tracing lets a call name its
        # own target -- `warn!(target: GUI_LOG_TARGET, ...)` where that is the
        # literal "conductor::gui" -- and the result looks exactly like a module
        # path while belonging to no crate. Worth finding, because it changes
        # what the line means: conductor::gui is the GUI's own console output
        # forwarded through the conductor, not conductor code failing.
        target = _as_target(repo, commit, module, line_no)
        if target is not None:
            return target
        return Location(module, line_no, crate=ident,
                        missing=f"`{ident}` is not a crate in device-sw — "
                                "a third-party dependency, so there is no "
                                "source here to cite")

    body = path = None
    inline_of = ""
    for candidate in _candidates(folder, rest):
        body = _read(repo, commit, candidate)
        if body is not None:
            path = candidate
            break

    # A module written inline -- `mod probes { ... }` inside internet.rs -- has
    # no file of its own, but line!() still counts in the file that holds it.
    # So walk up the path until a file appears.
    if body is None:
        for depth in range(len(rest) - 1, 0, -1):
            for candidate in _candidates(folder, rest[:depth]):
                body = _read(repo, commit, candidate)
                if body is not None:
                    path = candidate
                    inline_of = "::".join(rest[depth:])
                    break
            if body is not None:
                break

    if body is None and rest:
        guess = _find_by_name(repo, commit, folder, rest[-1])
        if guess:
            body = _read(repo, commit, guess)
            path = guess

    if body is None:
        # Nothing with that name. Before giving up: tracing lets a call name
        # its own target, and a target that looks like `conductor::gui` has a
        # real crate in front of it and no module behind it.
        target = _as_target(repo, commit, module, line_no, context=context)
        if target is not None:
            return target
        return Location(module, line_no, crate=ident,
                        missing=f"`{module}` is in {folder}, but no file for it "
                                f"at {commit[:9]}")

    lines = body.splitlines()
    if not line_no:
        return Location(module, 0, path, [], 0, ident)
    start = max(1, line_no - context)
    end = min(len(lines), line_no + context)
    if line_no > len(lines):
        return Location(module, line_no, path, [], 0, ident,
                        missing=f"{path} has {len(lines)} lines at {commit[:9]}, "
                                f"so line {line_no} is from a different build")
    found = Location(module, line_no, path, lines[start - 1:end], start, ident)
    found.inline_of = inline_of
    return found


def _as_target(repo, commit, module, line_no, context=4):
    """Is this a tracing target declared as a string literal somewhere?"""
    code, out, _ = _git(repo, "grep", "-n", f'"{module}"', commit, "--", "host/*.rs")
    if code != 0 or not out.strip():
        return None
    for raw in out.splitlines():
        m = GREP_RE.match(raw)
        if not m:
            continue
        path = m.group(1)
        body = _read(repo, commit, path)
        if body is None:
            continue
        lines = body.splitlines()
        if line_no and line_no <= len(lines):
            start = max(1, line_no - context)
            end = min(len(lines), line_no + context)
            found = Location(module, line_no, path, lines[start - 1:end], start, "")
            found.is_target = True
            return found
    return None


def resolve_many(repo, commit, wheres, context=4):
    """Several at once. The crate map is read once and reused."""
    seen = {}
    for where in wheres:
        if where and where not in seen:
            seen[where] = resolve(repo, commit, where, context=context)
    return seen


# ---------------------------------------------------------------------------


def commit_info(repo, commit):
    """(ok, one-line description). Says which tag a commit belongs to."""
    if not os.path.isdir(repo):
        return False, "no clone"
    code, out, _ = _git(repo, "log", "-1", "--format=%h %cs%d %s", commit)
    if code != 0:
        return False, f"{commit} is not in this clone"
    return True, out.strip()


# ---------------------------------------------------------------------------


def for_pack(pack, repo, context=4):
    """Resolve every source location an evidence pack refers to.

    Kept here rather than in triage.py on purpose: reading a run must work on
    a Mac that has never cloned device-sw, so the parser knows nothing about
    this module and nothing about git. The caller joins the two.

    Returns {where: Location}. An empty dict means there was nothing to
    resolve or no clone to resolve it against, and the pack renders exactly as
    it did before -- a citation is an addition to the evidence, never a
    precondition for it.
    """
    commit = pack.commit() if callable(getattr(pack, "commit", None)) else ""
    if not commit or not repo or not os.path.isdir(repo):
        return {}

    wanted = set()
    for hit in getattr(pack, "hits", {}).values():
        wanted |= {w for w in getattr(hit, "sources", {}) if w}
    events = [getattr(pack, "first_error", None)]
    events += list(getattr(pack, "later_errors", []) or [])
    events += list(getattr(pack, "loud_example", {}).values())
    for event in events:
        where = event.where() if event is not None else ""
        if where:
            wanted.add(where)

    return resolve_many(repo, commit, sorted(wanted), context=context)
