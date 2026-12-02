#!/usr/bin/env bash
# Sets up the lab log tools (gl / glm / glj) and, on macOS, The Lore Keeper.
# Run from the folder that contains it:  bash install.sh
#   --with-app / --no-app   skip the question about building the window
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
MAIN="shivs_cool_log_script.sh"
MENU="shivs_log_menu.sh"
JIRA="shivs_jira_upload.sh"
MARK_OPEN="# >>> lab log tools >>>"
MARK_CLOSE="# <<< lab log tools <<<"

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s\n' "$*"; }
warn() { printf '   !! %s\n' "$*" >&2; }

# --- 0. which platform are we on -------------------------------------------
case "$(uname -s)" in
  Darwin)
    OS="macOS"
    RC="$HOME/.zshrc"
    FZF_HINT="brew install fzf"
    JQ_HINT="brew install jq"
    ;;
  MINGW*|MSYS*|CYGWIN*)
    OS="Windows (Git Bash)"
    RC="$HOME/.bashrc"
    FZF_HINT="winget install fzf      (or: scoop install fzf)"
    JQ_HINT="winget install jqlang.jq  (or: scoop install jq)"
    ;;
  *)
    OS="Linux"
    RC="$HOME/.bashrc"
    FZF_HINT="sudo apt install fzf     (or your distro's package manager)"
    JQ_HINT="sudo apt install jq      (or your distro's package manager)"
    ;;
esac

# GNU sed wants `-i`, BSD sed wants `-i ''`.
sed_inplace() {
  if sed --version >/dev/null 2>&1; then
    sed -i -e "$1" "$2"
  else
    sed -i '' -e "$1" "$2"
  fi
}

for f in "$MAIN" "$MENU" "$JIRA"; do
  [[ -f "$HERE/$f" ]] || { warn "missing $f -- copy the whole folder, not just install.sh"; exit 1; }
done

# --- 1. dependencies --------------------------------------------------------
step "Checking what's installed"
say "   platform: $OS"
say "   ssh:      $(command -v ssh || echo MISSING)"
say "   fzf:      $(command -v fzf || echo 'MISSING (needed for glm only)')"
say "   jq:       $(command -v jq || echo 'MISSING (needed for glj only)')"
if ! command -v ssh >/dev/null; then
  warn "No ssh found."
  [[ "$OS" == Windows* ]] && warn "Reinstall Git for Windows and keep the bundled OpenSSH."
  exit 1
fi
if ! command -v fzf >/dev/null; then
  warn "fzf is missing. Install it, then re-run this script:"
  warn "    $FZF_HINT"
  warn "(gl will still work without it; glm won't.)"
fi
if ! command -v jq >/dev/null; then
  warn "jq is missing. You only need it to attach logs to Jira with glj:"
  warn "    $JQ_HINT"
fi

# --- 2. lab username --------------------------------------------------------
step "Your account name on the lab devices"
say "   This is the part before the @ in: ssh YOURNAME@cherry"
say "   It is NOT your password -- nothing here ever asks for one."
# On an upgrade, default to whatever was set last time instead of re-asking blind.
DEFAULT_USER="${USER:-${USERNAME:-}}"
if [[ -f "$HOME/$MAIN" ]]; then
  PREV="$(sed -n 's/^SSH_USER="\([^"]*\)"$/\1/p' "$HOME/$MAIN" | head -1)"
  [[ -n "$PREV" ]] && DEFAULT_USER="$PREV"
fi
printf '   account name [%s]: ' "$DEFAULT_USER"
read -r LAB_USER
LAB_USER="${LAB_USER:-$DEFAULT_USER}"
if ! [[ "$LAB_USER" =~ ^[A-Za-z0-9._-]+$ ]]; then
  warn "'$LAB_USER' has characters I won't paste into a script. Stopping."
  exit 1
fi

# --- 3. install the scripts -------------------------------------------------
step "Installing scripts into $HOME"
for f in "$MAIN" "$MENU" "$JIRA"; do
  if [[ -e "$HOME/$f" ]]; then
    cp "$HOME/$f" "$HOME/$f.backup-$(date +%Y%m%d%H%M%S)"
    say "   backed up existing $f"
  fi
  cp "$HERE/$f" "$HOME/$f"
  chmod +x "$HOME/$f"
  say "   installed $f"
done

# Only the literal empty default is replaced, never an already-set value.
if grep -q '^SSH_USER=""' "$HOME/$MAIN"; then
  sed_inplace "s/^SSH_USER=\"\"/SSH_USER=\"$LAB_USER\"/" "$HOME/$MAIN"
  say "   set SSH_USER=\"$LAB_USER\""
fi

# --- 4. shell functions -----------------------------------------------------
step "Adding gl / glm to $RC"
touch "$RC"
# An existing block gets rewritten rather than skipped -- otherwise an upgrade
# that adds a new command (glj did) would never reach anyone already set up.
if grep -qF "$MARK_OPEN" "$RC" 2>/dev/null; then
  RC_TMP="$(mktemp)"
  awk -v o="$MARK_OPEN" -v c="$MARK_CLOSE" '
    $0 == o { skip = 1 }
    skip == 0 { print }
    $0 == c { skip = 0 }
  ' "$RC" > "$RC_TMP"
  mv "$RC_TMP" "$RC"
  say "   refreshing the existing block"
fi
  cat >> "$RC" <<EOF

$MARK_OPEN
# Always run from home so logs land in ~/LOGS_*
gl()  { (cd ~ && ./$MAIN "\$@"); }
glm() { (cd ~ && ./$MENU); }
glj() { (cd ~ && ./$JIRA "\$@"); }
$MARK_CLOSE
EOF
  say "   added gl, glm, glj"

# Git Bash reads ~/.bash_profile, which does not always pull in ~/.bashrc.
if [[ "$OS" == Windows* ]]; then
  BP="$HOME/.bash_profile"
  if [[ ! -f "$BP" ]] || ! grep -q '\.bashrc' "$BP"; then
    printf '\n[ -f ~/.bashrc ] && . ~/.bashrc\n' >> "$BP"
    say "   pointed ~/.bash_profile at ~/.bashrc"
  fi
fi

# --- 5. The Lore Keeper -------------------------------------------------
step "The Lore Keeper, the window version"
APP_WANTED=""
case "${1:-}" in
  --with-app) APP_WANTED=y ;;
  --no-app)   APP_WANTED=n ;;
esac
if [[ "$OS" != "macOS" ]]; then
  say "   Skipping -- the window is macOS-only for now."
  say "   gl, glm and glj work here exactly as before."
elif ! command -v python3 >/dev/null 2>&1; then
  say "   Skipping -- no python3 on this Mac."
  say "   Get it with:  xcode-select --install   then re-run this installer."
else
  if [[ -z "$APP_WANTED" ]]; then
    say "   A window for all of the above: device and time pickers, a history of"
    say "   every pull with the ticket it went to, and the device command list."
    say "   It runs these same scripts, so nothing you already know changes."
    printf '   build and install The Lore Keeper.app? [Y/n]: '
    read -r APP_WANTED || APP_WANTED=""
    APP_WANTED="${APP_WANTED:-y}"
  fi
  if [[ "$APP_WANTED" =~ ^[Yy]$ ]]; then
    say "   Building. The first run downloads PyQt5, so give it a couple of minutes."
    if bash "$HERE/scripts/build_mac.sh" --install; then
      say "   installed The Lore Keeper.app"
      APP_INSTALLED=1
    else
      # The window is a convenience; the commands are the tool. One failing is
      # not a reason to call the whole install a failure.
      warn "The build failed. gl, glm and glj are installed and working anyway."
    fi
  else
    say "   Skipped. Later:  bash scripts/build_mac.sh --install"
  fi
fi

# --- 6. connectivity --------------------------------------------------------
step "Testing passwordless access"
HOSTS="$(sed -n '/^HOSTS=(/,/^)/p' "$HOME/$MENU" | sed -n 's/^  \([A-Za-z0-9._-]*\)$/\1/p')"
NEEDS_KEY=""
# Ask the script for each device's real target. A QA instrument is reached by
# its full name, and testing the short one would leave the name actually used
# out of known_hosts -- which then fails from the app, where there is no
# terminal to answer ssh's "are you sure?" in.
for h in $HOSTS; do
  target="$("$HOME/$MAIN" --ssh-target "$h" 2>/dev/null || echo "$LAB_USER@$h")"
  if ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new \
         "$target" true 2>/dev/null; then
    say "   OK        $target"
  else
    say "   needs key $target"
    NEEDS_KEY="$NEEDS_KEY $target"
  fi
done

if [[ -n "$NEEDS_KEY" ]]; then
  step "One more step: install your SSH key"
  if [[ ! -f "$HOME/.ssh/id_ed25519" ]]; then
    say "   You have no SSH key yet. Create one with:"
    say "       ssh-keygen -t ed25519"
    say ""
  fi
  say "   Then run this once per device. Each will ask for your LAB password --"
  say "   type it straight into that prompt; it is not stored anywhere."
  for h in $NEEDS_KEY; do
    if command -v ssh-copy-id >/dev/null 2>&1; then
      say "       ssh-copy-id $h"
    else
      # Some Git for Windows builds ship without ssh-copy-id.
      say "       cat ~/.ssh/id_ed25519.pub | ssh $h \"mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys\""
    fi
  done
fi

step "Done"
say "   Open a new terminal (or: source $RC), then try:"
say "       glm              menu"
say "       gl cherry        live conductor logs"
say "       gl cherry ht 15  last 15 min of ht + conductor"
say ""
say "   To attach logs to a Jira ticket, set that up once with:"
say "       glj --setup"
if [[ "${APP_INSTALLED:-0}" == "1" ]]; then
  say ""
  say "   The Lore Keeper is in your Applications folder -- open it from Spotlight."
  say "   The first time it opens it reads the log folders you already have,"
  say "   so its History starts out full rather than empty."
fi
