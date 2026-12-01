# Cutting a release

Releases exist so there's a version to point at when someone says "it broke."
Publishing one also posts to Slack through the GitHub app, so the notes are the
announcement — write them for the people who have to run the update.

## Versioning

One number, `vMAJOR.MINOR.PATCH`, in four places that must all agree:

| Where | |
|---|---|
| the git tag | `v3.0.0` — what the release and its Slack message carry |
| `src/app_info.py` | `APP_VERSION` — stamped into the app bundle |
| `# VERSION:` in all three `shivs_*.sh` | what the app compares against to offer a script refresh |

They used to drift apart, each script keeping its own number. They don't any
more: the app decides whether your `gl` is out of date by comparing its bundled
copy's `# VERSION:` against the one in your home folder, and that comparison is
only meaningful if a release means the same number everywhere.

Bump all four together, even for a script that didn't change in this release.

| Bump | When |
|---|---|
| patch | a fix, no change to how anything is used |
| minor | new option, new menu entry, new device type |
| major | something people have to re-learn or re-do by hand |

## Steps

1. Make sure `main` is clean and pushed, and that `APP_VERSION` and all three
   `# VERSION:` lines read the version you are about to tag:

   ```bash
   grep -h '^# VERSION:' shivs_*.sh; grep '^APP_VERSION' src/app_info.py
   ```

2. Write the notes. Lead with **how to update**, then what's new — the Slack
   message truncates, so the update command should be near the top.

   ```bash
   cd ~/shivs-cool-log-script
   $EDITOR /tmp/notes.md
   ```

3. Tag and publish:

   ```bash
   git tag -a v1.1.0 -m "v1.1.0"
   git push origin v1.1.0
   gh release create v1.1.0 --title "v1.1.0 — short summary" --notes-file /tmp/notes.md
   ```

   Or let `gh` make the tag for you and skip the two `git` lines.

4. Check the Slack channel actually got it.

## If you need to take one back

```bash
gh release delete v1.1.0 --yes
git push origin :refs/tags/v1.1.0
git tag -d v1.1.0
```

The Slack message stays up — it's already been posted. Publish a follow-up
release saying what happened rather than trying to make it look like it didn't.

## The app (since v3.0.0)

Pushing a `vX.Y.Z` tag runs `.github/workflows/release.yml`, which builds the
app on a macOS runner, attaches `Lore-Keeper-mac.zip` to the release, and uses the
matching CHANGELOG section as the notes. The job fails fast if the tag and
`APP_VERSION` disagree, so a mismatch can't ship.

**That zip is what every installed copy downloads.** A release published without
it leaves everyone on the version they already have, and the app will say the
release has no `Lore-Keeper-mac.zip` attached. If the workflow fails, re-run it
rather than publishing the release by hand.

Private-repo macOS runner minutes bill at 10×, so a release costs roughly 50
billable minutes. Worth knowing before tagging ten times in an afternoon.

Before tagging:

```bash
bash scripts/build_mac.sh --install   # it builds, and it runs
```
