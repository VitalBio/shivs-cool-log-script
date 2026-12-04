---

## Install (Apple Silicon Mac, about 3 minutes)

This repo is private, so you need to be in the **VitalBio** org. If the clone
fails with *repository not found*, that is what's missing — ask rather than
retrying, because the error is misleading.

1. Open **Terminal**: press **⌘ Space**, type `Terminal`, and press **Return**.
2. Install the two things it needs:
   ```
   brew install fzf jq
   ```
3. Clone it and run the installer:
   ```
   git clone https://github.com/VitalBio/shivs-cool-log-script.git
   cd shivs-cool-log-script
   bash install.sh
   ```
4. It asks for your **lab account name** — the part before the @ in
   `ssh you@cherry`. It is not a password; nothing here ever asks for one.
   Then it asks whether to build **The Lore Keeper**. Say yes: the first build
   takes a couple of minutes, after that it is quick.
5. When it finishes, open a **new** Terminal window so `gl`, `glm` and `glj`
   work, and find **The Lore Keeper** with **⌘ Space**.

## Turning on Analyze, and Jira (once each)

Fetching needs none of this. **Settings → Analysis** is the checklist — a dot
per item, what is wrong with it, and a **Copy command** button for the fix.

**Claude Code**, which is what reads a run and tells you what went wrong.
Press **Install it** on that row, then **Sign in** — each opens Terminal with
the command already running, and the window re-checks itself when you come
back. The commands, if you'd rather read them first:

```
curl -fsSL https://claude.ai/install.sh | bash
claude auth login
```

Signing in is Claude's own browser flow; the app never sees the login. Then
press **Ask it something** — stored credentials can say *signed in* while a
real call fails, and only an actual call tells those apart.

**device-sw**, optional, which turns `conductor::subsystem:495` into a file and
a line number. Clone it anywhere, tick *I have device-sw cloned on this Mac*,
and point Settings at the folder. It is only ever read — never checked out,
never written to.

```
git clone git@github.com:VitalBio/device-sw.git ~/device-sw
```

**Jira**, which attaches logs to a ticket and lets an analysis read one and
post back. Create an API token at
[id.atlassian.com](https://id.atlassian.com/manage-profile/security/api-tokens),
then press **Set up Jira…** on the Jira row in Settings and give it your site,
your email and the token.

The token isn't shown as you type, is saved readable only by you, and never
goes on a command line. Nothing is saved unless Jira accepts it. If you'd
rather do it in a terminal, `glj --setup` is the same thing.

## Update

Already have it? Click **⬆ Update** in the sidebar. It downloads in the
background, asks before installing, and restarts on the page you were on. Your
`gl` / `glm` / `glj` commands are brought into line automatically.

From a terminal instead:
```
cd shivs-cool-log-script && git pull && bash install.sh
```

Full guide and troubleshooting: [README.md](https://github.com/VitalBio/shivs-cool-log-script/blob/main/README.md)
