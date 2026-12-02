"""Build the GitHub release body for a tag.

    python scripts/release_notes.py v3.1.0

What's new comes from the matching CHANGELOG.md section; how to install and
update comes from .github/release_install.md, which is the same for every
release. The shape follows Quest Log and The Armoury, so the three apps read
alike in Slack.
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
    tag = sys.argv[1] if len(sys.argv) > 1 else ""
    body = section(tag)
    print(f"## What's new in {tag}\n")
    print(body if body else f"_No CHANGELOG entry for {tag}._")
    print()
    print(install())
