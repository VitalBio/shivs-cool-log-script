"""
Handing a command to Terminal, instead of handing it to the clipboard.

Two of the three things the Analysis card needs cannot happen in this window.
Installing Claude Code runs a shell script; signing in opens a browser and
completes an OAuth flow that belongs to Claude and not to us -- this app has
no business anywhere near those credentials. Both are genuinely a terminal's
job.

What was not genuinely necessary was making someone copy a command, find
Terminal, paste it, and come back. So the command is written to a small script
and Terminal is asked to open it.

`open -a Terminal <file>` rather than AppleScript on purpose. Telling Terminal
to `do script` through osascript is controlling another application, which
macOS stops to ask about the first time -- a permission dialog about
automation, raised by a button the person just pressed to do one obvious
thing, is a good way to make them cancel. Opening a file with an app is not
automation and asks nothing.

Nothing secret is ever written here. These are published install commands; the
one credential this app handles goes to a process on stdin and never near a
file. See ui/jira_setup.py.
"""

import os
import stat
import subprocess
import tempfile

SCRIPT = """\
#!/bin/bash
# Written by The Lore Keeper so you didn't have to paste this in.
# It is yours: nothing here is hidden, and you can close this window any time.
echo
echo "  {note}"
echo
echo "  $ {shown}"
echo
{command}
status=$?
echo
if [ $status -eq 0 ]; then
  echo "  {done_note}"
else
  echo "  That didn't finish ($status). The lines above say why."
fi
echo
"""


# What the window says when the command exits cleanly. The default is written
# for a setup step, where going back to the app is the next thing to do. A
# session you sat in for twenty minutes ends differently, so callers can say.
DONE = "Done. Go back to The Lore Keeper -- it will check again by itself."


def run(command, note, shown="", done_note=""):
    """Open Terminal with `command` already running. Returns (ok, detail)."""
    if not command.strip():
        return False, "No command to run."
    body = SCRIPT.format(command=command, note=note, shown=shown or command,
                         done_note=done_note or DONE)
    try:
        handle, path = tempfile.mkstemp(prefix="lorekeeper-setup-", suffix=".command")
        with os.fdopen(handle, "w") as script:
            script.write(body)
        # Executable, and readable only by its owner. A .command file is
        # something Terminal opens by double-click, which is what asking the
        # system to open it amounts to.
        os.chmod(path, stat.S_IRWXU)
    except OSError as problem:
        return False, str(problem)

    try:
        subprocess.run(["/usr/bin/open", "-a", "Terminal", path],
                       capture_output=True, text=True, timeout=20, check=True)
    except (OSError, subprocess.SubprocessError) as problem:
        said = getattr(problem, "stderr", "") or str(problem)
        return False, said.strip() or "Terminal wouldn't open."
    return True, path
