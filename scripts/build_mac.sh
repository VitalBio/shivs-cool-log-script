#!/usr/bin/env bash
# Build "The Lore Keeper.app" into dist/.  Pass --install to also copy it to /Applications.
set -euo pipefail
cd "$(dirname "$0")/.."                 # the repo root

# The app carries the three shell scripts so it can offer to refresh the copies
# in your home folder. An app update that left those behind would be worse than
# no update at all: the window would be new and the thing it runs would be old.
#
# commands.json rides along for the same reason: it is the shared command list,
# so shipping it inside the app is what makes an edit reach everyone.

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt pyinstaller

[ -f assets/icon.icns ] || .venv/bin/python scripts/make_icon.py

.venv/bin/pyinstaller --noconfirm --clean --log-level WARN \
    --windowed \
    --name "The Lore Keeper" \
    --icon "$PWD/assets/icon.icns" \
    --osx-bundle-identifier com.vitalbio.lore-keeper \
    --add-data "$PWD/assets/icon.png:assets" \
    --add-data "$PWD/CHANGELOG.md:." \
    --add-data "$PWD/commands.json:." \
    --add-data "$PWD/shivs_cool_log_script.sh:scripts" \
    --add-data "$PWD/shivs_log_menu.sh:scripts" \
    --add-data "$PWD/shivs_jira_upload.sh:scripts" \
    --paths src \
    --specpath build \
    src/lore_keeper.py

# Stamp the version from src/app_info.py into the app (shown in Finder -> Get Info),
# then re-sign, since editing Info.plist invalidates the signature.
VERSION="$(sed -n 's/^APP_VERSION *= *"\([^"]*\)".*/\1/p' src/app_info.py)"
PLIST="dist/The Lore Keeper.app/Contents/Info.plist"
for key in CFBundleShortVersionString CFBundleVersion; do
    /usr/libexec/PlistBuddy -c "Set :$key $VERSION" "$PLIST" 2>/dev/null ||
        /usr/libexec/PlistBuddy -c "Add :$key string $VERSION" "$PLIST"
done
codesign --force --deep --sign - "dist/The Lore Keeper.app" 2>/dev/null || true

echo "✓ Built dist/The Lore Keeper.app (version $VERSION)"

if [ "${1:-}" = "--install" ]; then
    DEST="/Applications"
    [ -w "$DEST" ] || { DEST="$HOME/Applications"; mkdir -p "$DEST"; }
    pkill -f "The Lore Keeper.app/Contents/MacOS" 2>/dev/null || true
    rm -rf "$DEST/The Lore Keeper.app"
    cp -R "dist/The Lore Keeper.app" "$DEST/"
    xattr -dr com.apple.quarantine "$DEST/The Lore Keeper.app" 2>/dev/null || true
    echo "✓ Installed to $DEST — open it from Launchpad or Spotlight"
fi
