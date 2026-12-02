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

To attach logs to a Jira ticket, set that up once with `glj --setup`.

## Update

Already have it? Click **⬆ Update** in the sidebar. It downloads in the
background, asks before installing, and restarts on the page you were on. Your
`gl` / `glm` / `glj` commands are brought into line automatically.

From a terminal instead:
```
cd shivs-cool-log-script && git pull && bash install.sh
```

Full guide and troubleshooting: [README.md](https://github.com/VitalBio/shivs-cool-log-script/blob/main/README.md)
