"""Print the CHANGELOG section for a tag, for the GitHub release body.

    python scripts/release_notes.py v3.0.0
"""

import os, re, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
INSTALL = """
---

## Updating

Open The Lore Keeper and click **⬆ Update** in the sidebar, or wait — it checks on
launch and every hour, downloads in the background, and asks before installing.

Not on it yet, or updating the terminal commands too:

```bash
cd shivs-cool-log-script && git pull && bash install.sh
```
"""


def section(tag):
    with open(os.path.join(ROOT, "CHANGELOG.md")) as fh:
        text = fh.read()
    want = tag if tag.startswith("v") else "v" + tag
    # Everything under "## vX.Y.Z" up to the next "## " heading.
    match = re.search(rf"^## {re.escape(want)}\s*$(.*?)(?=^## |\Z)",
                      text, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else ""


if __name__ == "__main__":
    tag = sys.argv[1] if len(sys.argv) > 1 else ""
    body = section(tag)
    if not body:
        print(f"_No CHANGELOG entry for {tag}._")
    else:
        print(body)
    print(INSTALL)
