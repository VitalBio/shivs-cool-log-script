# Changelog

<!-- A section here IS the release body and IS the Slack post: the workflow
     reads it at tag time (scripts/release_notes.py), so the entry has to be
     committed BEFORE the tag is pushed. Editing the release afterwards comes
     too late -- Slack has already posted whatever was there. -->

## v3.8.0

**Fetches were going to a machine that wasn't there.**

Some devices answer to two names: the short one you type, and a longer lab
name with the mainboard number on the end. The app picked between them by
asking whether the long name resolved — and `proto-0028-3725-007` resolved
perfectly, to a 10.x address the instrument had given up days ago. So every
service in the run failed, five red circles at a time, against a box nobody
was home at, while the device sat answering happily on `proto-0028`.

- **It now asks port 22 instead of the resolver.** Resolving proves a record
  exists, not that anyone is there. A device that's up answers in about 50ms,
  so the check costs nothing except in the case that used to fail outright.
- **Work from home is back**, in Settings → *Where the devices are*, and as
  `gl home on` / `off` in a terminal. It skips the check and uses the name you
  type — the one that works away from the lab, and the quicker one. The
  sidebar says "home names" while it's on, because changing which machine an
  ssh lands on isn't something to leave invisible.
- **The setting is a file**, `~/.gl_home`, not a line in the script, so
  updating the app doesn't quietly switch it back off. `GL_HOME=1` or `0`
  overrides it for a single command.

Nothing changed about what gets recorded: the short name is still what you
type, what the picker offers and what History stores, so a run still
re-downloads correctly from anywhere. The Fetch page still names the machine
it will actually land on.

## v3.7.0

**Keep what you just watched go past.**

The Live page followed the journal and saved none of it. If something
interesting went by, the way to keep it was to notice in time, work out when
it started, go to Fetch and type that window in by hand.

**Save session**, next to *Start*, does that for you. It's lit as soon as a
session begins and says how long it covers — *Save session (42 min)*. Press it
and the window you've been watching lands with your other runs, so History,
Analysis and the Jira upload treat it like any other fetch.

- **It saves what happened, not what you saw.** The pane keeps its last few
  thousand lines and drops the rest, and the filter box throws away the lines
  it hides. Writing the pane out would quietly lose both. Instead it re-reads
  the device's journal for those timings, so you get the whole window —
  filter or no filter, however long you left it running.
- **Every service, not just conductor.** The pane is one journal; the save
  covers what the device type covers. Whatever else was going on during those
  minutes is usually why you're looking.
- **Stopping ends the window.** Stop, go to lunch, save when you get back,
  and you get the session — not the session plus the lunch.
- **The follow keeps running** while it saves. You asked to keep what you're
  watching, not to stop watching it.

It's a fetch, so it takes as long as a fetch of that length takes, and it
needs the device reachable — if you've since walked out of the building, the
window is gone.

## v3.6.2

**Click a Jira key to open the ticket.**

A key shown in the app was text. The ticket was one hop away and the way to
get there was to read the key off the screen and type it into a browser.

- **The pill in the History table.** The pill itself is the link, not the
  whole cell — clicking the empty part of that column to select a row
  shouldn't launch a browser. The cursor turns into a hand over the pill.
- **The ticket on the detail card**, as a link that looks like one. If a run
  is attached to more than one ticket, all of them are listed; the pill
  opens the first.
- **The line after you post a comment**, which already carried the link to
  the comment it had just written — as text to retype.

Needs your Jira site set up in Settings; without it the keys are still shown,
just not linked.

## v3.6.1

**Rename a run in History.**

What you called a run was a guess made before you had read any of it, and it
is usually wrong by the time the run matters. **Rename…**, under *Show in
Finder*, changes the label and nothing else — the timestamp, the window, the
device, the folder and the files all stay exactly as they were.

- **It works on runs whose logs have been cleaned up.** The row is all that
  is left of one of those, which is when a good label is worth the most.
- **Labels keep to the same rule the fetch script uses** — letters, numbers,
  `.`, `-`, `_` — because re-downloading a run hands its label back to the
  script, which puts it in every log filename. `tip lost` becomes `tip_lost`.
  A name with nothing usable left in it is refused rather than quietly
  wiping the one you had.
- You stay on the run you renamed instead of being dropped back to nothing.

**The buttons on the detail card no longer get squashed** in a short window.

## v3.6.0

**Double-click a run in History to open it in Finder.**

The row did nothing before. Everything in the detail card was already a
button away, but double-clicking the run is the first thing anyone tries.

- It **opens** the folder, so you are looking at the log files. **Show in
  Finder** beside it still points *at* the run — the parent window with the
  folder selected — which is the one you want when the question is where the
  logs went rather than what is in them.
- A run whose folder has since been cleaned up says so instead of opening
  nothing.

## v3.5.1

**You can type in the Problink session now.**

It opened, it connected, it ran init — and then the prompt ignored you.
Characters appeared as you typed and were wiped a moment later, and nothing
reached Problink until you pressed Enter, so its history, its line editing
and its Ctrl-C were all dead.

- **Fixed.** Problink does its own line editing, which means it has to be the
  only thing drawing that line and it has to see every keystroke as you make
  it. The session was handing it a terminal set up for neither.
- **The window closes when you quit Problink.** It used to sit there doing
  nothing until you pressed a key, then print `cat: stdout: Broken pipe` on
  its way out.
- **Your terminal is handed back the way it was lent**, including when you
  close the window on a live session.

**CH runs its init like the other three.** It was connect-only on the belief
that `scripts/ch_firmware/init` needed more than one line. It doesn't, so CH
now goes all the way through — same two lines as CC, HT and IA.

**Fetch has a new icon.** The triangle read as a disclosure arrow and people
kept waiting for the nav item to drop open. It's a puppy.

## v3.5.0

**Stop and restart a service without leaving the app.**

Five services across the top of the Commands page — Conductor, CC, IA, HT,
CH — each with Restart above Stop. The same five a fetch reads from.

- **Restart also starts.** `systemctl restart` starts a service that is
  stopped, so there is always a way back from Stop. Without that, Stop is a
  trap: a dead service and nothing on the page to revive it.
- Every button names the device and shows the exact line before it sends
  anything, and asks you to tick a box first.
- All five appear on every device. A CC box has no HT driver, and systemd
  saying "Unit not found" in the console is clearer than a button that
  silently isn't there.

**Open a Problink session, already connected.**

Pick CC, HT, IA or CH and a terminal opens that is root on the device, in
`/etc/problink-repl`, running the right Problink build, with the serial port
connected and init run. The session is yours from there.

- **It finds the build for you.** The binary's name carries a version and a
  commit hash and is never the same twice. It is found on PATH, and if two
  are present it stops and says so rather than picking one.
- `conn serial` and `exec .../init` are typed in for you, once Problink is
  listening — not after a guessed delay. If it doesn't pick them up, both
  lines are printed at the top of the window to paste.
- CH connects and stops there. Its init needs more than one line, and the
  dialog says so rather than implying a finished job.

**The confirmation now says what the command actually does.**

It used to read "This changes data on the device. It cannot be undone." for
everything, which was written for a SQL delete. Stopping a service changes no
data and Restart puts it back. A warning that overstates gets read past,
taking the accurate ones with it.

**Gone from the shared command list**

- **Conductor status** — removed.
- **Restart Conductor** — the Conductor Restart button sends the identical
  line through the identical dialog.

## v3.4.0

**Posting an analysis to a ticket works. It never did before.**

Every attempt came back as *Jira answered 400.* and nothing else. The cause
was in the line this app puts at the end of every comment it posts: a quoted
value inside italics produced formatting Jira refuses outright, and Jira
refuses a comment whole, so the whole analysis went with it. It was not an
unlucky comment — no post could ever have succeeded.

- Jira's own explanation now reaches you. "Jira answered 400." is replaced by
  what Jira actually said was wrong.
- A comment that Jira would refuse is now caught here first, naming the rule
  it breaks, instead of being sent and losing the analysis.
- A quoted link — `[`the run`](…)` — no longer shows its backticks.

**Open the code a run was built from, without disturbing your clone.**

**Open the build** on the Analysis page takes the build in the logs —
`4.20.12-e3c0ce2` — finds the tag that names it, and checks it out in a
folder of its own, then shows you that folder in the Finder.

- Your own device-sw clone is not touched. Not its branch, not its HEAD, not
  anything you have uncommitted. It is a `git worktree`, so the checkout is a
  separate folder sharing the one object database.
- When a tag named for the version points somewhere other than the commit in
  the logs, the commit wins and the button says so. A tag is a label somebody
  moved; the hash in the log is evidence of what ran.
- A run whose components disagree about the build has no single answer, so
  the button stays off rather than guessing.
- The three most recent checkouts are kept; older ones are cleared away.

**Analyse a run you never fetched.**

**Get the logs from the ticket** downloads everything attached to the ticket
in the box above, unpacks it, and reads it — for when somebody else pulled
the logs, attached them and went home, and all you have is the key.

- Archives are opened the careful way. An entry that would write outside the
  folder is refused rather than tidied up, symlinks are never written, and an
  archive that would fill the disk is stopped. These are files a stranger
  uploaded, and this is the one place the app takes bytes from outside.
- One attachment that will not download no longer stops the rest, and what
  was skipped is named.
- Everything lands in `~/LOGS_FROM_JIRA/<TICKET>/`, shaped like any other run,
  so the evidence pack, the source lookup and **Save next to the logs** all
  behave exactly as they do for a run off a device.

## v3.3.4

**`glj` now refuses to attach your home folder.**

Pointed at a folder, `glj` packs everything inside it — not only the log files
it listed a moment earlier. Aimed at your home folder, that put
`~/.gl_jira_token` and `~/.ssh` into an attachment anyone on the ticket could
download, and one mistyped argument was all that stood in the way.

It now refuses a folder that is your home folder, the root of the disk, or any
folder holding your saved Jira credentials or SSH keys — and names the file it
found. The refusal lands before anything is read, packed or sent, so nothing
is written to a temporary folder either.

- Run folders attach exactly as before, and so does a single named file, even
  one in your home folder. One named file is only ever itself.
- A symlink pointing at your home folder is refused too, rather than counting
  as a different place.
- The app itself was never affected — it has only ever passed run folders.
  This is for the terminal, where the path is typed.

## v3.3.3

**Setting up Claude Code no longer means copying a command either.**

The **Claude Code** row in Settings → Analysis now has an **Install it**
button, and once it is installed, a **Sign in** button. Each opens Terminal
with the command already running. Come back to the window and it checks again
by itself — no copying, no switching apps by hand, no remembering to press
**Check again**.

- Installing runs a shell script and signing in opens a browser, so both
  genuinely belong in a terminal. What wasn't necessary was making you carry
  the command there.
- **Copy** sits next to each button for anyone who would rather read the line
  first, or run it on another Mac.
- The app never sees your Claude login. Signing in is Claude's own browser
  flow and the credentials stay with it.
- Cloning **device-sw** deliberately keeps its *Copy command* and no button:
  23,000 commits into a folder you should choose is not something to fire off
  on one click.

With this and 3.3.2, every prerequisite on that card can be dealt with from
the window.

## v3.3.2

**Setting up Jira no longer means opening a terminal.**

Settings → the **Jira** row → **Set up Jira…**. Three fields — your site, your
email, and an API token that isn't shown as you type it — with a link straight
to the page that creates the token. It was the one step that dropped you out
of the app, and the one most likely to be skipped: skip it and attaching to a
ticket, the ticket cross-check and posting an analysis back all stay quietly
off, with nothing obviously broken to notice.

- **Nothing is saved unless Jira accepts it.** A mistyped token now leaves a
  working setup exactly as it was, instead of replacing it and then telling
  you it failed. `glj --setup` in a terminal checks first too, now.
- A pasted `https://your-site.atlassian.net/` is read as the site, so you can
  copy it out of the address bar.
- Already set up? The row says so and the button reads **Change Jira details…**
  — your site and email come back filled in, and the token is asked for again
  rather than shown.
- `glj --setup` is unchanged otherwise, and still the way to do this on
  Windows or on a Mac without the app.

The token goes to the uploader on standard input and from there to `curl` the
same way, so it never appears in an argument list where any process on the
machine could read it. The uploader is still the only thing that writes the
credential files.

## v3.3.1

**Attaching to a ticket now shows the same row of circles a fetch does.**

Pick a run in History, press **Attach to Jira**, and the five drivers light up
one at a time — CC, CH, CDTR, HT, IA — exactly as they do on a fetch. The
question you are actually asking while you wait is which one it is sitting on,
and a scrolling wall of terminal text was a poor way to answer it.

- A run too large for Jira goes up as one compressed archive instead of five
  files. That is one circle, and it says **ALL**.
- **Re-download this window** draws the row too, for the same reason.
- The terminal box is gone from that panel. When something fails you get one
  red line saying what — the uploader's own words, naming the file and the
  reason — and the circle that failed goes red with a cross. Nothing is lost:
  a failure says more than it used to, and a success no longer says anything
  you don't need.
- The Fetch page is unchanged — its **Show output** button is still there, and
  still opens by itself when a fetch goes wrong.

## v3.3.0

**A run can now explain itself. Select a run, press Analyze, and read one
paragraph instead of 27,000 lines.**

The app reads the whole fetch down to a few kilobytes of evidence — the first
error and what cascaded from it, which component raised each one, the warnings
that repeat and how many times, the build every component is on — and then
asks Claude what it means. You get a finding, the handful of facts behind it,
and an explicit list of what the logs do *not* settle.

- **It says where in the code.** Each error carries its source file and line
  from the device-sw commit that build was made from, so
  `conductor::subsystem:495` reads as `host/conductor/src/subsystem/mod.rs:495`.
  If that build was never pushed, it says so rather than guessing.
- **It reads the ticket.** Where a run is attached to a Jira ticket, the
  instrument, the build and the environment on the ticket are checked against
  what the logs actually show, and disagreements are called out.
- **It checks its own homework.** Every log string Claude quotes is matched
  back against the evidence, character for character, and so is every "there
  is no X here". Anything that does not match is flagged on the report. This
  catches a plausible-looking error message that was never in the logs — the
  one failure mode you would not spot by eye. It does not say the reasoning is
  right; it says nothing was invented.
- **Post it to the ticket.** Copy, Save, or post the findings as a Jira
  comment. It shows you exactly what will be posted and asks first, and it
  will not post the same thing twice.
- Evidence is behind a button, not in your way. Open it when you want to check
  a number yourself.

One analysis takes about 20 seconds and runs on your own Claude account — the
CLI reports roughly $0.15–0.20 of usage per run.

**Also fixed**

- A ticket picked up from History could be recorded as `V1P-1234,
  https://…/browse/V1P-1234` and then rejected as not a ticket key. Any
  spelling — key, link, or board URL — is now read as the one ticket.

## v3.2.2

**A fetch where the device logged nothing reported as a clean run.**

journald writes `-- No entries --` when the window held nothing. That is a
sixteen-byte file, and both the app and the script decided "did this come back
empty?" by looking at the file size — so a perfectly healthy-looking folder
could contain nothing at all. On the Mac this was found on, 68 files across 32
runs were in that state, 22 of them runs where *every* service was silent.

- History and the fetch result now say **every file came back empty**, or name
  the services that were quiet, instead of reporting a successful fetch.
- `gl` in a terminal says the same. It still saves the folder and exits 0 —
  the device was reached and answered — but it no longer ends on *Done. Logs
  saved to …* when there is nothing in there.
- A run whose logs are all empty no longer claims a time span it hasn't got.

## v3.2.1

**Attaching an older run to Jira failed with "No such file or folder".**

A run folder is moved into `OLD_LOGS` when the day rolls over, but History was
still handing `glj` the path the run had on the day it was fetched —
`LOGS_12_02_26/proto-0028/...` — which no longer resolves from the log root.
Attaching worked for a run fetched today and failed for every older one.

History now passes the folder's real location, and `glj` itself looks in the
archive before giving up, so the same path typed in a terminal works too. The
error, if a path really is wrong, now says where it looked.

- Attaching a **compressed** run is tested against a real gzipped run for the
  first time, rather than a stand-in. It unpacks a copy, uploads readable
  `.txt` files, and the copy is the only thing cleaned up afterwards.

## v3.2.0

- **A fetch shows its drivers as steps instead of a wall of text.** A row of
  circles — CC, HT, IA, CH, CDTR — with the name readable the whole way
  through: outlined while it's being collected, filled when it's done, filled
  red with a cross if it didn't come back. Underneath, a line saying which one
  it's on. The row follows the Services dropdown, so it always shows what this
  fetch will actually do, and it's drawn before you press anything. When it
  finishes you get **Logs saved to …** and **Open folder**.
- A fetch where only some services failed says so — *2 of 5 didn't come back* —
  next to the folder it did save.
- **Device names read in capitals** — CHERRY, PROTO-0028 — in the pickers, in
  History and on the cards. Only on screen; ssh still gets the real name.
- The script's own output is still there behind **Show output**, folded away
  because a successful fetch says the same thing five times. A fetch that
  **fails opens it by itself**, because then it is the only thing worth reading.

## v3.1.2

**`gl cherry` failed with "Could not resolve hostname cherry-3725-015".**

v3.1.0 started reaching QA instruments by their full names on the understanding
that those names work everywhere. They don't. On the office network
`cherry-3725-015` doesn't resolve at all while `cherry` does; over the VPN it is
the other way round. `proto-0028-3725-007` happens to resolve in both, which is
why that one kept working and hid the problem.

The script now asks the resolver which name works from where you are and uses
that — no switch, nothing to remember, and it follows you between the office and
home without being told. Checking costs about 25ms, including when the answer is
no, so it is cheaper than being wrong. The Fetch page still shows which machine
a fetch will land on, and that line is now the name it really used.

## v3.1.1

Two fixes, both of which stopped things working rather than looking wrong.

- **Fetching from a QA instrument failed with "Host key verification failed".**
  Since v3.1.0 those devices are reached by their full names, and that name
  was in nobody's `known_hosts`. From a terminal ssh would ask whether to trust
  it; from the window there is no terminal to ask in, so it just failed — five
  empty files and a cheerful "Done". The app now accepts a device's key the
  first time it sees it, while still refusing if a **known** device's key has
  changed, which is the case worth stopping for. Re-running `install.sh` also
  checks the full names now, so the keys are in place before you need them.
- **A fetch where every service failed said it had worked.** It left a folder
  of empty files and recorded it in History. It now says what went wrong, saves
  nothing and records nothing. A fetch where only some services failed still
  keeps what it got, and says how many didn't.
- **"Check for updates" failed with a certificate error.** The app bundles its
  own copy of OpenSSL, which looks for trusted certificates at a path baked in
  on whichever machine built it — one that exists on nobody else's Mac. So the
  built app trusted nothing, while the same code run from source worked. It now
  goes through `curl`, which uses the system's own trust store.

Because that last one affects every version released so far, **this update can't
install itself** — the app it has to download from GitHub with is the broken one.
Run the install line once and it will be the last time:

```bash
cd shivs-cool-log-script && git pull && bash install.sh
```

## v3.1.0

- **Old logs are compressed instead of piling up.** Journald text gzips about
  34 times over, so the oldest archived runs are squeezed rather than letting
  `~/OLD_LOGS` grow without end. On the first Mac it ran on, 17 GB became
  5.8 GB in about a minute — with all 17 GB of logs still there. **Nothing is
  ever deleted**, and it happens in the background while you work.
- **A compressed run behaves like any other.** It still shows in History with
  its size, its timestamps still read, **Show in Finder** still opens it, and
  **Re-download this window** doesn't touch the files at all — it asks the
  device again. Attaching one to Jira unpacks a copy first, so what lands on
  the ticket is readable text and not a `.gz` nobody can open in the browser.
- Settings → **Archived logs** shows what has been saved, and lets you change
  how much plain text to keep (5 GB by default) or turn the whole thing off.
  The Fetch page's **Uncompressed logs** tile is the number that limit is about.
- **History opens on today** instead of on every run you have ever made. Pick
  another day, or **All dates**, and that choice stays until you close the
  window.
- **Open folder** appears after a fetch, so you no longer have to go and find
  where it saved.
- **QA instruments are reached by their full names.** `cherry` and
  `proto-0028` answer to their mainboard names — `cherry-3725-015` and
  `proto-0028-3725-007` — which work in the office and over the VPN alike. You
  still type and see the short name, and the Fetch page shows which machine it
  will land on. Because the short name is what History records, a run fetched
  anywhere re-downloads anywhere.
- The Fetch output **wraps long lines**, like Live already did.

## v3.0.2

Dropped the "changes data" tag next to a command's name on the Commands page.
The red Run button already says it, and saying it twice made the cards busier
without making anything clearer. The button keeps a tooltip for anyone who
wants it spelled out, and the confirmation dialog is unchanged.

The app no longer asks before bringing `gl` / `glm` / `glj` into line with
itself — it just does it. The window and the scripts are released together, and
a gap between them doesn't look like a gap: it looks like History quietly not
filling up. Asking put that choice in front of someone with no way to judge it.

Two things had to be right before doing it unasked:

- **The lab account name no longer counts as a difference.** The installer
  writes it into the fetch script, so an installed copy differs from the app's
  copy on that line for ever. Only the version line was being ignored, so every
  configured Mac looked permanently out of date — a prompt every launch before,
  and a rewrite plus a backup file every launch now. Both personalised lines are
  ignored when comparing.
- **A new version number alone doesn't rewrite a file.** One number covers the
  app and all three scripts, so a script a release didn't touch still gets a new
  number. Just that line is rewritten, in place, with no backup — it's a
  comment. The numbers stay in step, which is what makes the version shown in
  Settings worth reading.

Settings now lists each script's version next to its path, and says so when the
app carries a different one.

## v3.0.1

Error and warning lines stand out in the log panes.

- `[ERROR]`, `[ERR]`, `[FATAL]` and `[CRITICAL]` draw bold on a red row;
  `[WARN]` and `[WARNING]` on an amber one. Case doesn't matter and spacing
  inside the brackets is fine. Only the bracketed marker counts, so the word
  "error" in a message, or a path like `/var/log/errors/`, is left alone.
- Every pane in the window, not just Live: Fetch, re-downloads in History and
  command output share the one widget.
- The tint covers the wrapped continuation of a long line, not just as far as
  the text happens to reach.

Also: the app no longer offers to replace your `gl` / `glm` / `glj` when the
only thing that changed is the version number in them. One number covers the
app and all three scripts, so a release that only touched the app used to move
their numbers too and then ask everyone to replace a file with itself. It now
compares what's in the script, ignoring that line. **This release is the first
one that would have done it** — nothing in the scripts changed since v3.0.0.

## v3.0.0

**The Lore Keeper** — a window for the whole thing, on macOS. `gl`, `glm` and `glj` in a
terminal are unchanged; the window runs those same scripts, so the two can't
drift apart.

### New: The Lore Keeper

- **Fetch** — device, services and time range on one screen instead of four
  questions in a row. Picking a device fills in the services it normally uses,
  so the common case is two clicks. The `gl …` line it is about to run is printed
  above the button, which makes the window a way to learn the command.
- **History** — every pull ever made, with a calendar to get around them. Each
  row knows the window it covered as real timestamps, so **Re-download this
  window** three weeks later still means the ten minutes you were looking at
  then. Shows which Jira ticket a run was attached to.
- **Live** — `gl <host>` in a pane, with a Stop button instead of Ctrl-C. Long
  lines wrap (switchable, and remembered), the filter box narrows what arrives
  from here on, and **Open in Terminal** hands the same command to Terminal.app
  and stops the one in the window — for scrollback you keep, find, and a real
  Ctrl-C.
- **Commands** — a short list of things you can run on a device. The list ships
  inside the app (`commands.json`), so editing it in the repo and cutting a
  release changes it for everyone; there is nothing to sync. It comes with
  *Remove Unrecoverable Flag*
  (`db psql -c "delete from conductor.recovery_state;"`), *Restart Conductor*
  and *Conductor status*.

  Editing from inside the app needs the admin passcode (`admin` for now) and
  opens `~/.gl_commands.json` — additions for that Mac alone, layered on top.
  The passcode is a guard rail, not a lock: it is a constant in the source, so
  anyone who can open the bundle can read it.

  There is no free-text box. Anything marked `danger` gets a dialog naming the
  device and showing the exact line to be sent, with a box to tick before the
  button works; Return cancels.

  A command added or changed since that Mac last opened the page carries a
  **new** tag until it has been looked at. The list can change without anyone
  doing anything, and quietly gaining a destructive button is worth noticing
  even when gaining it silently is the point. The first run marks nothing —
  everything is new then, and a page of badges says less than none at all.
- **Settings** — where everything lives, what still needs setting up, and an
  update check.

The first time it opens it reads the `LOGS_*` folders already on your Mac and
builds a history from them, so History starts out full rather than empty. It
works out each old run's window from the timestamps inside the log files.

### The shell scripts

- `gl` now writes one line per fetch to `~/.gl_history.jsonl` — from the terminal
  too, so the window shows everything, not only what went through it. A
  "last 10 minutes" pull is recorded as the two timestamps it meant.
- `gl --ssh-target <host>` prints the `user@host` it would use.
- `glm --list-hosts` prints the device list, most recently pulled first.
- `glj` notes the ticket against the run it uploaded, which is where History
  gets the ticket column from.
- What goes over the wire is unchanged. A "last N minutes" fetch still sends
  `-S -Nmin` and lets journalctl work it out on the device, so a device clock
  that disagrees with your Mac can't shift the window.

### Updating itself

The same arrangement as Test Tracker and Qave Inventory: The Lore Keeper checks on
launch and every hour, downloads a new version in the background, and then asks.
**Ask me later** holds it off for four hours. It never installs on its own, and
never while a fetch, an upload or another dialog is open. The ⬆ button in the
sidebar installs it sooner; the toggle in Settings turns the whole thing off.

Releases are now built by GitHub Actions on a tag (`.github/workflows/release.yml`)
and the `Lore-Keeper-mac.zip` it attaches is what the app downloads. The workflow
refuses to build if the tag and `APP_VERSION` disagree.

Because this repo is private, that download needs a token. Three places are
tried, in the order most likely to already be set up on a lab Mac:

1. `GH_TOKEN` / `GITHUB_TOKEN` in the environment
2. the GitHub CLI, if it's installed and signed in
3. git's own credential helper — whatever answered when they cloned the repo

Anyone who can clone the repo can read its releases, so (3) covers everyone who
followed the setup instructions, with no new tool to install.

The app also carries a copy of the three shell scripts. When the ones in your
home folder are older than the app's, it offers to replace them, keeping your
lab account name and backing up what was there. Without that, an app update
would leave `gl` behind and History would quietly stop filling up.

### Installing

`bash install.sh` now offers to build and install the app as well. Say no, or
pass `--no-app`, and you get exactly what you had before.

```bash
cd shivs-cool-log-script && git pull && bash install.sh
```

---

## v2.1.0

Separate attachments instead of a single `.tar.gz` when every file fits under
the Jira instance's limit, so they can be read in the browser without
downloading and unpacking.

## v2.0.0

`glj` — attach a fetched run to a Jira ticket by key or pasted link.

## v1.0.0

First tagged release: `gl`, `glm`, and the installer.
