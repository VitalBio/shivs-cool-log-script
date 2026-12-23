# shivs-cool-log-script

## Updating

**If you have The Lore Keeper**, it does this for you: it checks on launch
and every hour, downloads a new version in the background, and asks before
installing. The ⬆ button in the sidebar installs a waiting one straight away.
It also keeps the `gl` / `glm` / `glj` in your home folder in step with itself,
without asking — they're released together, and a mismatch doesn't announce
itself, it just makes things quietly not work. A script that actually changed is
replaced (your lab account name carried across, the old copy kept alongside); one
that only has an older version number has that line brought up to date and
nothing else. Settings shows the version of each.

**From the terminal**, or to update both at once, run **both** commands.
`git pull` on its own updates this folder but not the scripts you actually run,
so you'd stay on the old version with no warning.

```bash
cd shivs-cool-log-script && git pull && bash install.sh
```

Re-running the installer is safe: it backs up your current scripts, doesn't
duplicate the entries in your shell config, and remembers your account name.

Note that it **replaces** your local copies, so if you customised `HOSTS`,
re-apply that afterwards or restore from the timestamped backup it leaves in
your home directory.

Setting up for the first time instead? Skip to [Setup](#setup).

### If you cloned before the move

The repo used to live at `shivthakar-vital/shivs-cool-log-script`. GitHub
redirects the old address, so an existing clone keeps working — but point it at
the real one anyway, since the redirect stops working if anything is ever
created at the old path:

```bash
git -C shivs-cool-log-script remote set-url origin https://github.com/VitalBio/shivs-cool-log-script.git
```

---

Pull `journalctl` logs off the lab devices without SSHing in by hand, and tail
them live. Three commands and, on macOS, a window.

```
gl cherry              # follow conductor logs live
gl cherry ht 15        # last 15 min of ht driver + conductor, saved to disk
glm                    # pick device / services / timeframe from a menu
glj PROD-1234          # attach the last pull to a Jira ticket
```

**The Lore Keeper** is the same thing in a window: device and time pickers, a history
of every pull you've ever made with the ticket it went to, a live tail, and a
short list of commands you can send to a device. It runs these same scripts, so
whichever you use, the other still works. See
[The Lore Keeper](#the-lore-keeper).

---

## Setup

The commands work on **macOS** and on **Windows** under Git Bash, and take
about two minutes either way. Steps 2 and 3 are identical on both; only step 1
differs. The Lore Keeper is macOS-only for now — on Windows the installer
skips it and everything else is the same.

### 1. Install the prerequisites

**macOS** — needs [Homebrew](https://brew.sh):

```bash
brew install fzf jq
```

`fzf` powers the `glm` menu; `jq` is used by `glj` to talk to Jira. Neither is
needed for plain `gl`.

**Claude Code** is needed only by The Lore Keeper's **Analyze** button, and can
wait until you want it — the app's Settings page walks you through it, and
[Analysis](#analysis) has the full steps:

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

**Windows** — needs [Git for Windows](https://git-scm.com/download/win), which
provides both Git Bash and `ssh`. Install it first, then open **Git Bash** (not
PowerShell, not CMD) and run everything below in that window:

```bash
winget install fzf
winget install jqlang.jq
```

If `winget` isn't available, `scoop install fzf jq` or `choco install fzf jq`
work too. Close and reopen Git Bash afterwards so both land on your `PATH`.

### 2. Clone and run the installer

This repo lives in the **VitalBio** org and is private, so you need to be a
member with read access. If the clone fails with *repository not found*, that
is what's missing — ask rather than retrying, the error is misleading.

```bash
git clone https://github.com/VitalBio/shivs-cool-log-script.git
cd shivs-cool-log-script
bash install.sh
```

On macOS the installer asks whether to build The Lore Keeper as well. The
first build downloads PyQt5 and takes a couple of minutes; after that it is
quick. Say no and you get exactly the commands and nothing else — pass
`--no-app` to skip the question, or `--with-app` to answer yes up front.

Over HTTPS, GitHub asks for your username and a **personal access token** — not
your account password, which it stopped accepting years ago. If you already
have an SSH key on your GitHub account, this avoids the whole business:

```bash
git clone git@github.com:VitalBio/shivs-cool-log-script.git
```

It asks one question — your account name on the lab devices, i.e. the
`yourname` in `ssh yourname@cherry`. It never asks for a password. Then it:

- detects whether you're on macOS or Windows and adapts
- copies the scripts to your home directory (backing up anything already there)
- sets `SSH_USER` so you don't have to type `yourname@` every time
- adds `gl`, `glm` and `glj` to your `~/.zshrc` (macOS) or `~/.bashrc` (Windows)
- tests each device and tells you which ones still need your SSH key

### 3. Reload your shell

**macOS:**

```bash
source ~/.zshrc
```

**Windows:**

```bash
source ~/.bashrc
```

That's it. `glm` should now open the menu.

### Notes for Windows

- **Always use Git Bash.** `gl` and `glm` are shell functions; they don't exist
  in PowerShell or CMD.
- **Logs land in your Git Bash home**, which is your normal Windows user folder
  — `C:\Users\yourname\LOGS_10_09_26\...`. You can open it in Explorer
  normally.
- **If every line errors with `$'\r': command not found`**, the scripts were
  checked out with Windows line endings. The repo pins them to LF via
  `.gitattributes`, so re-cloning fixes it.

---

## The Lore Keeper

macOS only. Open it from Spotlight after the installer has built it, or build it
yourself at any time:

```bash
bash scripts/build_mac.sh --install
```

It is a front end, not a replacement: every fetch it does is the same `gl`
command you would have typed, and it prints that command above the button so you
can see it. Nothing stops working in the terminal.

### Fetch

Pick a device and the services follow, because the window asks the script which
type that device normally uses — the same answer `glm` pre-selects. Then a time
range: a preset, a number of minutes, or two timestamps. A label and a Jira
ticket are optional; fill in the ticket and the run is attached as soon as it
lands.

A row of circles — one per driver, CC / HT / IA / CH / CDTR — shows the fetch
working through them. The name stays readable throughout: outlined while being
collected, filled when done, filled red with a cross if it didn't come back.
The row follows the Services dropdown, so it always matches what the fetch will
do. When it finishes you get the folder it saved to and **Open folder**,
which shows it in Finder. The script's own output is behind **Show output** —
folded away normally, opened automatically if the fetch fails.

### History

Every pull ever made, from the window and from the terminal both, with a
calendar down the left to get around them.

It opens on **today**, since most visits here are about a run from the last few
minutes. Pick another day, or **All dates**, and that choice stays until you
close the window.

The useful part is that each run remembers its window as **real timestamps**. A
"last 10 minutes" pull at 1:30pm is stored as 1:20pm–1:30pm, so **Re-download
this window** means those ten minutes whenever you press it — next week, next
month. Re-downloading a run whose folder you deleted works too: the folder is
gone, the window isn't.

Select a run to see what is in it, open it in Finder, or attach it to a ticket.

The first time the window opens it reads the `LOGS_*` and `OLD_LOGS` folders
already on your Mac and works out each old run's window from the timestamps
inside the log files, so History starts out full. (Settings → **Scan for older
runs** does it again if you copy folders in by hand.)

> **On clocks.** A "last N minutes" fetch stays relative on the wire — the
> device works out what "10 minutes ago" means, so its own clock is always the
> right one. The absolute window written to the history comes from *your Mac's*
> clock. If the two disagree, a re-download can be shifted by the difference.
> The window notices and says so on the run's detail panel, using the timestamps
> in the log files themselves.

### Analysis

Select a run and press **Analyze**. The window reads the whole fetch — every
service, every line — down to a few kilobytes of evidence, and asks Claude what
it means. What comes back is a finding, the handful of facts behind it, and an
explicit list of what these logs cannot settle.

The evidence is built here, not by Claude: the first error and everything that
cascaded from it, which component raised each one, the warnings that repeat and
how often, the build every component is on, the instrument serial. Press
**Show evidence** to read it yourself — it is the same text the analysis was
given, so any number in the report can be checked against it.

**Every quoted string is checked.** Claude quotes log lines, timestamps and
source lines; each one is matched back against the evidence character for
character, and so is every claim that something is *absent*. Anything that does
not match is flagged on the report itself. This is the one error you could not
catch by eye — a plausible error message that was never in the logs — so the
check runs every time, and a report with nothing flagged says so. It does not
say the reasoning is right. It says nothing was invented.

Then **Copy**, **Save**, or **Post to ticket**, which shows you exactly what
will be posted, asks before it goes, and will not post the same findings twice.

One analysis takes about 20 seconds and runs on your own Claude account — the
CLI reports roughly $0.15–0.20 of usage per run.

#### What it needs

Reading a run needs nothing but the logs. Each of these widens what can be said
about one, and the report names whichever were missing:

| | | |
|---|---|---|
| **Claude Code** | required | Without it you still get the evidence. You do not get a root cause. |
| **device-sw clone** | optional | Resolves `conductor::subsystem:495` to `host/conductor/src/subsystem/mod.rs:495`, read at the exact commit the logs name. |
| **Jira** | optional | Where the run is attached to a ticket, the instrument, build and environment written on the ticket are checked against what the logs show. |

#### Setting it up

**Settings → Analysis** is the checklist: a dot per prerequisite, what is wrong
with it, and a **Copy command** button for the fix. Work down it until all
three are green.

**1. Claude Code.** The Claude Code row has an **Install it** button, and
once it is installed, a **Sign in** button. Each opens Terminal with the
command already running — installing is a shell script and signing in opens a
browser, so both genuinely belong in a terminal, but neither needs you to copy
anything. Come back to the window and it re-checks by itself.

The commands, if you would rather read them first (**Copy** next to each
button puts them on the clipboard):

```bash
curl -fsSL https://claude.ai/install.sh | bash
claude auth login
```

The app never sees your Claude login: signing in is Claude's own browser flow
and the credentials stay with it.

Then press **Ask it something**. It sends one trivial question and reports what
came back. It is worth pressing: stored credentials can say *signed in* while a
real call fails on an expired session, and only an actual call tells the two
apart.

**2. device-sw**, if you want findings to cite source. Clone it anywhere:

```bash
git clone git@github.com:VitalBio/device-sw.git ~/device-sw
```

Then tick *I have device-sw cloned on this Mac* in Settings and choose the
folder. The clone is only ever **read** — never checked out, never written to —
so whatever branch you have open stays exactly where it is. A build that was
never pushed cannot be resolved, and the report says so rather than guessing.

**3. Jira**, once. Press **Set up…** on the Jira row in Settings: it asks for
your Jira site, your Jira email and an API token, checks them against Jira,
and only saves them if Jira accepts. The same credentials that attach logs to
a ticket are what let the analysis read one and post back to it.

Prefer a terminal, or setting up a Mac without opening the app? `glj --setup`
does exactly the same thing — full detail under
[One-time setup](#one-time-setup) below.

### Live

`gl <host>` in a pane: conductor's journal as it happens, with a Stop button
instead of Ctrl-C. Nothing is saved — use Fetch for that.

Long lines wrap by default, which journald lines generally are once the
timestamp, host and unit are in front of the message. The tick-box turns that
off if you'd rather scroll sideways, and the choice is remembered.

Lines carrying a level marker are picked out as they arrive, so a problem is
visible without reading every line:

| In the line | How it's drawn |
|---|---|
| `[ERROR]`, `[ERR]`, `[FATAL]`, `[CRITICAL]` | bold, red, red-tinted row |
| `[WARN]`, `[WARNING]` | amber, amber-tinted row |

Case doesn't matter and spacing inside the brackets is allowed. It is the
bracketed marker that counts — the word "error" in a message, or a path like
`/var/log/errors/`, is left alone. This applies to every log pane in the
window, not just this one: Fetch, re-downloads in History, and command output
are all drawn the same way.

The filter box narrows what arrives **from here on**. Lines already on screen
stay put, and lines hidden while the filter was set don't come back when you
clear it — the pane keeps a fixed amount of scrollback, so re-filtering it would
mean holding on to everything that was ever hidden.

**Open in Terminal** hands the same command to Terminal.app and stops the one in
here. Worth doing for anything you'll stare at for a while: you get scrollback
you keep, find, copy-paste that behaves, and a real Ctrl-C. It writes a small
`follow-<device>.command` into the app's own folder and opens that, one file per
device, rewritten each time.

### Keeping it up to date

Checks on launch and hourly, downloads in the background, then asks. **Ask me
later** holds the pop-up off for four hours. It never installs on its own, and
never interrupts a fetch, an upload or another dialog. Settings → **Keep this
app up to date** turns it off entirely; the ⬆ button still works.

Because the repo is private, the download needs a GitHub token. The app looks in
three places, in this order:

1. `GH_TOKEN` or `GITHUB_TOKEN` in your environment
2. the GitHub CLI (`gh auth token`), if you have it
3. git's credential helper — the token you used to clone this repo

You almost certainly have (3) already, so there's nothing to set up. If Settings
says it can't read the releases, `gh auth login` in a terminal is the fix.

### Commands

A short list of things you can run on a device, with the exact command shown and
a confirmation before anything happens. It ships with:

| | |
|---|---|
| Remove Unrecoverable Flag | `db psql -c "delete from conductor.recovery_state;"` |
| Restart Conductor | `sudo systemctl restart conductor-integrated.service` |
| Conductor status | `systemctl status conductor-integrated.service --no-pager` |

There is deliberately **no box to type a command into**. The only way to add one
is to edit a file, which keeps a new command a decision someone made on purpose,
somewhere it can be read back, rather than something a stray click can produce.

The list **ships inside the app**, so editing `commands.json` in this repo and
cutting a release is how a command reaches everyone — there is nothing to sync.
Editing from inside the app needs the admin passcode (`admin` for now), and what
it opens is `~/.gl_commands.json`: additions for that one Mac, layered on top of
the shared list. An entry there with the same `id` as a shared one replaces it
locally and nowhere else.

> The passcode is a guard rail, not a lock. It is a constant in the source, so
> anyone who can open the app bundle can read it. It is there to make editing
> deliberate, not to keep anyone out.

Anything marked `danger` gets a confirmation you can't click through by reflex:
a dialog naming the device, showing the exact line that will be sent, with a box
to tick before the button comes alive. Return cancels.

A command that was added or changed since you last opened the page carries a
**new** tag until you've looked at it. Nothing to click — it just means a button
that can change a lab device never turns up completely unannounced.

See [Configuration](#configuration).

---

## Usage

### Live tail

A hostname on its own follows `conductor-integrated.service` in real time.
Ctrl-C stops it. Nothing is written to disk.

```bash
gl cherry
```

### Fetch logs

```bash
gl <host> <type> [minutes]           # default 10 minutes
gl <host> <type> <since> <until>     # explicit range
```

```bash
gl cherry ht                              # last 10 minutes
gl cherry ht 45                           # last 45 minutes
gl cherry ht '09:30:00' '10:15:00'        # today, between those times
gl cherry ht '2026-09-20 14:00' 'now'     # across days
```

Times are `journalctl` strings, so `today`, `yesterday`, `-2h` and `now` all
work. Quote anything containing a space.

### Service types

| type   | services pulled                           |
|--------|-------------------------------------------|
| `cc`   | cc driver + conductor                     |
| `ht`   | ht driver + conductor                     |
| `ia`   | ia driver + conductor                     |
| `vkg`  | cc + ch drivers + conductor               |
| `inst` | cc, ht, ia, ch drivers + conductor        |
| `nuc`  | the `qa-cc-1c` variants                   |

### Nicknames

`-n` labels a pull so you can find it later. It lands on the folder and on
every file inside it.

```bash
gl -n coilfault cherry ht 30
```

```
LOGS_09_22_26/cherry/09-22-26T14-02-11_coilfault/
  cherry_ht_driver_log_09-22-26T14-02-11_coilfault.txt
  cherry_conductor_log_09-22-26T14-02-11_coilfault.txt
```

The flag can go anywhere on the line. Characters outside `A-Za-z0-9._-` become
underscores.

### The menu

```bash
glm
```

Walks you through device, then services, then timeframe, then an optional
nickname. Type to filter, arrows to move, **ESC** to step back. It prints the
equivalent `gl` command before running it, so you can learn the shorthand and
stop using the menu when you're ready.

The device list shows your recent pulls for each host, including nicknames.

Need a device that isn't listed? Pick `+ other host...` and type its name — it
gets remembered in `~/.gl_hosts` and appears in the picker from then on.

Devices that always use the same services have that type pre-selected, so you
can just press Enter — `cherry` and `proto-0028` come up on `inst`, `loki` on
`vkg`. Backspace to clear it and pick something else. This is a menu
convenience only; `gl` on the command line always wants the type spelled out.

---

## Attaching logs to Jira

`glj` uploads a log run to a Jira ticket.

Each log file goes up as its own attachment, so Jira previews them in the
browser and people can read them without downloading anything. If any single
file is over your instance's size limit, the whole run is sent as one `.tar.gz`
instead — journald text compresses about 30x, which is usually the difference
between "too big for Jira" and "fine". It tells you when it does this.

### One-time setup

Either way, you need a Jira API token first. Create one at
[id.atlassian.com](https://id.atlassian.com/manage-profile/security/api-tokens).

**In The Lore Keeper:** Settings → the Jira row → **Set up Jira…**. Three
fields, and the token is not shown as you type it.

**In a terminal**, which is the same thing and works on Windows too:

```bash
glj --setup
```

Both ask for your Jira site, your Jira email and the token, and both end by
connecting to Jira. **Nothing is saved unless Jira accepts it** — a mistyped
token leaves a working setup exactly as it was, rather than replacing it with
one that doesn't work.

The token is written to `~/.gl_jira_token`, readable only by you, and is never
passed on a command line where anyone running `ps` could see it — not by the
script, and not by the window, which hands it to the script on standard input.

`jq` is required. `brew install jq` on Mac, `winget install jqlang.jq` on Windows.

### Using it

```bash
glj PROD-1234                 # attach the most recent run
glj PROD-1234 LOGS_11_26_26/cherry/11-26-26T10-15-00
```

| flag | effect |
|---|---|
| `--separate` | always one attachment per log file; fails if any is too big |
| `--archive` | always a single `.tar.gz`, even when the files would fit |
| `--dry-run` | show what would be sent, upload nothing |
| `--yes` | skip the confirmation prompt |

The ticket can be a key or anything you copy out of the browser — these all work:

```
PROD-1234
prod-1234
https://your-site.atlassian.net/browse/PROD-1234
https://your-site.atlassian.net/browse/PROD-1234?atlOrigin=eyJpIjoi...
https://your-site.atlassian.net/jira/software/projects/PROD/boards/1?selectedIssue=PROD-1234
```

Before uploading, it shows the ticket's title so you can see you've got the
right one, and waits for you to confirm:

```
  Ticket:  PROD-1234  Cherry throws XY gantry timeout
  File:    cherry_11-26-26T10-15-00_gantry.tar.gz  (100.5 KB)
  To:      https://your-site.atlassian.net/browse/PROD-1234

  Attach it? [y/N]
```

Each file is sent as its own request. If one fails partway through, it says
which ones did land — they're on the ticket already — and exits non-zero.

`glm` also offers this at the end of a fetch, but only once `glj --setup` has
been run — if you don't use Jira you'll never see the prompt.

### If it won't upload

The size cap is read from your Jira instance rather than guessed, and checked
before anything is sent. Normally an oversized run just switches to an archive
on its own:

```
  Largest file is 180.4 MB, over the 100.0 MB limit -- packing instead.
  Packing 11-26-26T10-15-00 ... 412.7 MB -> 13.1 MB (32x smaller)
```

A full-day pull from a busy instrument can exceed the cap even compressed. If
that happens, re-fetch the window you actually need.

## Where logs go

Everything lands in your home directory, grouped by day, then device, then run:

```
~/LOGS_09_22_26/cherry/09-22-26T14-02-11_coilfault/*.txt
```

Folders from previous days get swept into `~/OLD_LOGS/` automatically on your
next pull. To archive today's folder early:

```bash
gl archive
```

### When the archive gets big

Journald text compresses about **34 times over**, so The Lore Keeper gzips old
runs rather than deleting them. Nothing is ever removed and nothing moves: a
compressed run is the same folder, with `.txt.gz` in place of `.txt`.

Once `~/OLD_LOGS` holds more than the limit in Settings (5 GB by default), the
oldest runs are compressed in the background until the plain-text part fits
under it. The most recent archived runs stay as plain text, since those are the
ones people open again. A 17 GB archive takes about 75 seconds and comes out
around 5.7 GB — 5 GB of readable text plus everything else, still all there.

A compressed run behaves exactly like any other: it shows in History with its
real size and the amount of log it holds, its timestamps still read, **Show in
Finder** still opens it, and **Re-download this window** doesn't touch the files
at all — it asks the device again. Attaching one to Jira unpacks a copy first,
so what lands on the ticket is previewable `.txt`, not a `.gz` nobody can read
in the browser.

The limit is on **plain text**, not on the total. Once the oldest runs are
gzipped the compressed part still takes a little room on top — here, 5.1 GB of
text plus 716 MB holding another 12 GB. So the total settles slightly above the
limit and stays there, which is the job done rather than a job outstanding.

The Fetch page's **Uncompressed logs** tile is the number the limit is about.
Settings → Archived logs has the whole picture: on disk, plain, compressed, and
how much has been saved.

Turn it off, or change the limit, there too. This is a feature of the window;
`gl` on its own archives but doesn't compress.

---

## Configuration

Both files have a clearly marked block near the top.

**`~/shivs_cool_log_script.sh`** — your lab account name. The installer sets
this; edit it if it changes.

```bash
SSH_USER="yourname"
```

You can override it per-run without editing anything:

```bash
LOG_SSH_USER=someoneelse gl cherry
```

**`~/shivs_log_menu.sh`** — which devices ship in the `glm` picker. This is the
shared list; add a device here and commit it so everyone gets it.

```bash
HOSTS=(
  cherry
  loki
  proto-0028
  tbox-006
)
```

**`~/shivs_cool_log_script.sh`** — devices that answer to a longer name than
the one you type. A QA instrument can also be reached by its short name plus
its mainboard number, which is its name on the lab network. Add one in
`ssh_name_for()` and commit it, like the service lists:

```bash
ssh_name_for() {
  case "${1#rpi-}" in
  proto-0028)  echo "proto-0028-3725-007" ;;
  cherry)      echo "cherry-3725-015" ;;
  *)           echo "" ;;
  esac
}
```

The long name is used **only when something actually answers on it**. The two
names are not interchangeable and not equally reliable: the short one follows a
device around, while the long one is a lab-network name whose DNS record can go
on resolving long after the device has moved to a different address. So the
script doesn't ask the resolver, it asks port 22 — resolving proves a record
exists, not that anyone is home. A device that's there answers in about 50ms,
so the check only costs anything in the case where using that name would have
failed anyway.

**Work from home** turns the check off and uses the name you type, every time:

```bash
gl home on        # the name you type is the name used
gl home off       # back to checking
gl home           # say which it is, and what is answering
GL_HOME=1 gl …    # for one command, without toggling
```

It's in Settings → *Where the devices are* as well, and the sidebar says
"home names" while it's on. The setting is a file (`~/.gl_home`), not a line in
the script, so upgrading doesn't quietly switch it off.

The short name stays what you type, what the picker offers and what History
records; only the ssh gets the long one. So a run is recorded under a name that
doesn't depend on where it was fetched from, and **re-downloads correctly from
anywhere**. The Fetch page shows which machine a fetch will land on.

**`~/.gl_hosts`** — your own additions. Pick `+ other host...` in the menu, type
a hostname, and it's appended here automatically, so it's in the list from then
on. One hostname per line; delete a line to forget it, delete the file to
forget them all. It isn't tracked by git, so upgrades leave it alone.

```
rpi-tbn28
qa-cc-1a
```

The picker shows both lists merged, most recently used first.

**`~/shivs_cool_log_script.sh`** — the type each device normally uses, which
is what the menu pre-selects. Devices not listed here just open the picker with
nothing filled in.

```bash
default_type_for() {
  case "${1#rpi-}" in
  cherry|proto-0028)  echo "inst" ;;
  loki)               echo "vkg" ;;
  *)                  echo "" ;;
  esac
}
```

Service types themselves live in `services_for()` in the same file, and the
menu asks the script for them at runtime — so adding a type there makes it show
up in the menu with no second edit.

**`commands.json`** (in this repo, and carried inside the app) — the shared
list, the one everyone gets. Add a command here and cut a release. The page
re-reads it every time you open it, so there is no restart after an edit.

```json
{
  "v": 1,
  "commands": [
    {
      "id": "remove-unrecoverable-flag",
      "label": "Remove Unrecoverable Flag",
      "description": "Clears conductor's recovery state.",
      "command": "db psql -c \"delete from conductor.recovery_state;\"",
      "danger": true,
      "hosts": []
    }
  ]
}
```

`danger: true` colours the button red and swaps the confirmation for the
tick-box dialog. `hosts` limits a command to the devices listed — leave it empty
for all of them. An entry without a `label` and a `command` is skipped, and the
page says how many it skipped rather than failing quietly.

**`~/.gl_commands.json`** — additions for this Mac only, on top of the shared
list. Usually absent. **Edit the list…** opens it once you give the passcode. A
copy of a shared entry that says exactly the same thing is ignored rather than
counted as an override, so a seeded file left by an older version doesn't pin
you to what shipped back then.

**`~/.gl_history.jsonl`** — one line per fetch, written by `gl` itself, so runs
made in a terminal show up in the window too. `glj` appends a line noting which
ticket a run went to. It is append-only and nothing but the window reads it;
delete it to start the history over, and Settings → **Scan for older runs**
rebuilds what it can from the folders still on disk.

---

## Troubleshooting

**`command not found: gl`** — your shell hasn't re-read its config.
`source ~/.zshrc` on macOS, `source ~/.bashrc` on Windows, or just open a new
terminal. On Windows, also check you're in **Git Bash** — these are shell
functions and don't exist in PowerShell or CMD.

**"not connected" / permission denied** — `SSH_USER` is probably empty or
wrong. Every prompt now echoes the full target, so check what it prints:

```
Fetching ht-driver-integrated.service from yourname@cherry -> ...
```

If there's no `yourname@`, set it in `~/shivs_cool_log_script.sh`.

**Asked for a password on every run** — your SSH key isn't on that device yet.
Run `ssh-copy-id yourname@<host>` once. If Git Bash says `ssh-copy-id: command
not found`, use this instead:

```bash
cat ~/.ssh/id_ed25519.pub | ssh yourname@<host> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

**`-- No entries --`** — the fetch worked; those services just logged nothing
in that window. Widen the timeframe.

**`glm` does nothing / command not found** — `fzf` isn't installed.
`brew install fzf` on macOS, `winget install fzf` on Windows, then reopen your
terminal.

**Every line errors with `$'\r': command not found`** (Windows) — the scripts
were checked out with CRLF line endings. `.gitattributes` pins them to LF, so
delete the folder and re-clone.

**Analyze says Claude Code isn't installed, but it is** — an app opened from
Finder gets a bare `PATH` (`/usr/bin:/bin:/usr/sbin:/sbin`), which is not where
the installer puts `claude`. The app looks in the usual places itself, so this
normally sorts itself out; if it doesn't, check `which claude` in a terminal
and say so — a path outside `~/.local/bin`, `/opt/homebrew/bin` or
`/usr/local/bin` needs adding to the list.

**Settings says signed in, but an analysis fails on "OAuth session expired"** —
stored credentials are not the same as a working call. Press **Ask it
something** to see the real error, then `claude auth login` in a terminal and
press **Check again**.

**Findings cite log lines instead of source files** — either device-sw is off
in Settings, or that build was never pushed to GitHub, in which case the report
says which commit it couldn't find. Nothing is wrong; there is just no source
to point at.

**The analysis flags a quotation it says isn't in the evidence** — that is the
check doing its job. Press **Show evidence** and search for the string. Treat
the flagged claim as unsupported, whatever the rest of the report says.
