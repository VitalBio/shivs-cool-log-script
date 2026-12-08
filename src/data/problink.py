"""
Opening a problink session on a device, in a terminal that is yours.

This is the one thing the app sets up and then gets out of the way of. Every
other command here runs to completion and prints what it said; problink is a
prompt you sit at, and a prompt needs a terminal with a keyboard attached to
it. So the app does the part that is the same every time -- find the host,
become root, find the binary whose name nobody can remember, connect the port
and run init -- and hands you the session.

The six steps, and what each costs to automate:

  ssh -t          a terminal on the far end, so sudo can ask and problink can
                  draw a prompt.
  sudo -i         a root login shell. If the device wants a password, you are
                  sitting right there to type it; nothing here ever handles it.
  cd              /etc/problink-repl. Not for the binary -- for the relative
                  `scripts/...` path that exec uses, which is a symlink there.
  problink-*      the binary is on PATH, not in that directory. These devices
                  are NixOS, so it lives in /run/current-system/sw/bin and its
                  name carries a version and a commit hash -- today
                  problink-repl-4.20.13-b6584ad. The script scans PATH and
                  refuses unless exactly one matches, rather than picking.
  conn serial     typed into problink, not the shell, and only once it is
                  listening.
  exec .../init   likewise.
  the pty's size  script takes it from its own stdin, which here is a pipe, so
                  without this the terminal is 0x0 and problink's line editor
                  divides by the width.

The last two are the awkward ones: they go to problink's own prompt, and
problink will not read them off a pipe. Handed one it gets as far as loading
its descriptors and then dies:

    [no connection] Errored during run: Io(Os { code: 25,
      kind: Uncategorized, message: "Inappropriate ioctl for device" })

ENOTTY. It wants a terminal, and sets one up before it reads anything. So the
session runs under `script`, which gives it a real pty and copies our pipe
into it. Neither `problink repl` nor `problink run <path>` takes commands up
front, so there is no cleaner door.

That leaves a race: input written before problink starts reading is eaten by
the pty, and 366 descriptors take a moment to load. Rather than guess at a
delay, the feeder watches `script`'s own typescript for the ready banner and
sends the lines when it appears -- a tenth of a second on a warm device,
however long it takes on a cold one. If the banner never comes it sends
anyway after thirty seconds, because a prompt you have to paste two lines
into beats one that hangs.

If `script` is missing, the session still opens; the two lines are yours to
paste. They are printed at the top of the window either way.

The remote script travels base64-encoded. Not to hide it -- the window prints
the readable version before it runs -- but because it would otherwise cross
the local shell, ssh, and a root shell, each of which would want its own
layer of quoting, and the version that survives all three is unreadable and
one edit away from being wrong.
"""

import base64
import shlex

from data import scripts

REPL_DIR = "/etc/problink-repl"
BAUD = "2000000"

# What the binary is called before the version and commit hash. Loose enough to
# survive a rename from problink-repl-* back to problink-*, tight enough not to
# match something else that happens to start with the word.
BINARY_GLOB = "problink*"

# What problink prints when it is listening. Waiting for this is what keeps
# the two lines from being written into a pty nobody is reading yet.
READY = "file descriptors loaded"

# How long to wait for it before sending regardless, in 0.2s steps.
READY_TRIES = 150

# (name, has an init script we understand). CH has one, but it needs more than
# a single exec, so it connects and stops there rather than pretending.
SUBSYSTEMS = (
    ("CC", True),
    ("HT", True),
    ("IA", True),
    ("CH", False),
)


def names():
    return [name for name, _ in SUBSYSTEMS]


def known(subsystem):
    return (subsystem or "").upper() in names()


def has_init(subsystem):
    for name, init in SUBSYSTEMS:
        if name == (subsystem or "").upper():
            return init
    return False


def device(subsystem):
    """The serial port. Upper case, as the device names it."""
    return f"/dev/tty{subsystem.upper()}"


def init_script(subsystem):
    """The init path. Lower case, as the repo names it."""
    return f"scripts/{subsystem.lower()}_firmware/init"


def repl_lines(subsystem):
    """What gets typed at problink's prompt, in order."""
    if not known(subsystem):
        raise ValueError(f"no such subsystem: {subsystem!r}")
    lines = [f"conn serial {device(subsystem)} {BAUD}"]
    if has_init(subsystem):
        lines.append(f"exec {init_script(subsystem)}")
    return lines


def remote_script(subsystem):
    """What runs as root on the device."""
    fed = " ".join(shlex.quote(line) for line in repl_lines(subsystem))
    note = ("" if has_init(subsystem) else
            f'echo "problink: {subsystem.upper()} connects here; its init is not '
            f'automated yet -- run it yourself." >&2\n')
    return f"""\
cd {REPL_DIR} 2>/dev/null || {{
  echo "problink: there is no {REPL_DIR} on this device." >&2
  exit 1
}}

# The binary is on PATH, not in this directory -- the cd above is for the
# relative scripts/ path that exec uses. Its name carries a version and a
# commit hash, so it is never the same twice; find it rather than ask you to.
found=""
IFS=:
for dir in $PATH; do
  for candidate in "$dir"/{BINARY_GLOB}; do
    [ -x "$candidate" ] || continue
    name="$(basename "$candidate")"
    case " $found " in *" $name "*) continue ;; esac
    found="$found $name"
  done
done
unset IFS

# Exactly one, or stop: picking between two builds would be guessing which one
# you meant, and the wrong one talks to the instrument just as happily.
set -- $found
if [ "$#" -ne 1 ]; then
  echo "problink: expected one {BINARY_GLOB} on PATH, found:${{found:- nothing}}" >&2
  exit 1
fi

echo "problink: using $1"
{note}
if ! command -v script >/dev/null 2>&1; then
  echo "problink: no 'script' on this device, so the lines below are yours to" >&2
  echo "          paste once the prompt appears." >&2
  exec "$1" repl
fi

# problink will not read from a pipe -- it sets up a terminal before it reads
# anything, and a pipe earns it ENOTTY. script gives it a real pty and copies
# our end into it.
log="$(mktemp)"
trap 'rm -f "$log"' EXIT INT TERM

# script(1) copies the window size from its own stdin, and ours is a pipe, so
# the pty comes up 0x0. problink's line editor divides by the width:
#
#   panicked at linefeed-0.6.0/src/writer.rs:887:28:
#   attempt to divide by zero
#
# and then panics again in the destructor cleaning up from that, which aborts.
# It survives a short prompt and dies on the one `conn` gives it. So take the
# size off the real terminal and put it on the pty.
rows=40
cols=120
if size="$(stty size < /dev/tty 2>/dev/null)"; then
  measured_rows="${{size%% *}}"
  measured_cols="${{size##* }}"
  if [ "$measured_rows" -gt 0 ] 2>/dev/null; then rows="$measured_rows"; fi
  if [ "$measured_cols" -gt 0 ] 2>/dev/null; then cols="$measured_cols"; fi
fi

{{
  # Anything written before problink is listening is swallowed by the pty, so
  # wait for it to say so. script's typescript is the only view of that from
  # out here; -f makes it flush as it goes.
  tries=0
  until grep -q '{READY}' "$log" 2>/dev/null; do
    tries=$((tries + 1))
    [ "$tries" -gt {READY_TRIES} ] && break
    sleep 0.2
  done
  printf '%s\\n' {fed}
  cat                       # and the session is yours
}} | script -q -f -c "stty rows $rows cols $cols; exec '$1' repl" "$log"
"""


def command(host, subsystem):
    """The one line Terminal is handed."""
    if not host:
        raise ValueError("no host")
    blob = base64.b64encode(remote_script(subsystem).encode()).decode()
    # base64 is [A-Za-z0-9+/=] and needs no quoting of its own, which is the
    # whole point of using it here.
    remote = (f'p="$(mktemp)"; printf %s {blob} | base64 -d > "$p"; '
              f'sudo -i bash "$p"; rm -f "$p"')
    return ("ssh -t -o StrictHostKeyChecking=accept-new "
            f"{scripts.ssh_target(host)} {shlex.quote(remote)}")


def shown(host, subsystem):
    """The readable version, for the line the window prints before it runs."""
    return (f"ssh -t {scripts.ssh_target(host)}   "
            f"# then: sudo -i; cd {REPL_DIR}; ./problink-*")


def note(host, subsystem):
    """The header of the Terminal window."""
    lines = repl_lines(subsystem)
    out = [f"Starting problink on {subsystem.upper()} at {host}.",
           "",
           "  If problink doesn't pick these up by itself, paste them:"]
    out += [f"      {line}" for line in lines]
    if not has_init(subsystem):
        out += ["", f"  {subsystem.upper()}'s init isn't automated yet — "
                    f"run it yourself once you're connected."]
    return "\n  ".join(out)
