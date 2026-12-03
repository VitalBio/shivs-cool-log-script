"""Build the GitHub release body for a tag.

    python scripts/release_notes.py v3.1.0
    python scripts/release_notes.py --check v3.1.0

What's new comes from the matching CHANGELOG.md section; how to install and
update comes from .github/release_install.md, which is the same for every
release. The shape follows Quest Log and The Armoury, so the three apps read
alike in Slack.

This body is what Slack posts, and it is read once, at tag time. Editing the
release on GitHub afterwards fixes the page and not the post -- that has
already gone out. So --check refuses a tag with no changelog entry, and the
workflow runs it before it builds anything: a release that would announce
itself as "No CHANGELOG entry" is a failed build instead.
"""

import os, re, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def section(tag):
    """The body under "## vX.Y.Z" in the changelog, up to the next heading."""
    with open(os.path.join(ROOT, "CHANGELOG.md")) as fh:
        text = fh.read()
    want = tag if tag.startswith("v") else "v" + tag
    match = re.search(rf"^## {re.escape(want)}\s*$(.*?)(?=^## |\Z)",
                      text, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else ""


def install():
    try:
        with open(os.path.join(ROOT, ".github", "release_install.md")) as fh:
            return fh.read().strip()
    except OSError:
        return ""


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--check"]
    check = "--check" in sys.argv
    tag = args[0] if args else ""
    body = section(tag)

    if check:
        if body:
            print(f"CHANGELOG.md has an entry for {tag}: "
                  f"{len(body.splitlines())} lines.")
            sys.exit(0)
        sys.stderr.write(
            f"::error::CHANGELOG.md has no '## {tag}' section. That section is "
            f"the release body and the Slack post, and it is read once when "
            f"the tag is pushed -- editing the release afterwards is too late. "
            f"Add it, commit it, then re-tag.\n")
        sys.exit(1)

    print(f"## What's new in {tag}\n")
    print(body if body else f"_No CHANGELOG entry for {tag}._")
    print()
    print(install())
