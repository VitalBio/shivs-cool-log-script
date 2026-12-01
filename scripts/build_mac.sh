#!/usr/bin/env bash
# Build "Lab Logs.app" into dist/.  Pass --install to also copy it to /Applications.
set -euo pipefail
cd "$(dirname "$0")/.."                 # the repo root

# The app carries the three shell scripts so it can offer to refresh the copies
# in your home folder. An app update that left those behind would be worse than
# no update at all: the window would be new and the thing it runs would be old.

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt pyinstaller

[ -f assets/icon.icns ] || .venv/bin/python scripts/make_icon.py

.venv/bin/pyinstaller --noconfirm --clean --log-level WARN \
    --windowed \
    --name "Lab Logs" \
    --icon "$PWD/assets/icon.icns" \
    --osx-bundle-identifier com.vitalbio.lab-logs \
    --add-data "$PWD/assets/icon.png:assets" \
    --add-data "$PWD/CHANGELOG.md:." \
    --add-data "$PWD/shivs_cool_log_script.sh:scripts" \
    --add-data "$PWD/shivs_log_menu.sh:scripts" \
    --add-data "$PWD/shivs_jira_upload.sh:scripts" \
    --paths src \
    --specpath build \
    src/lab_logs.py

# Stamp the version from src/app_info.py into the app (shown in Finder -> Get Info),
# then re-sign, since editing Info.plist invalidates the signature.
VERSION="$(sed -n 's/^APP_VERSION *= *"\([^"]*\)".*/\1/p' src/app_info.py)"
PLIST="dist/Lab Logs.app/Contents/Info.plist"
for key in CFBundleShortVersionString CFBundleVersion; do
    /usr/libexec/PlistBuddy -c "Set :$key $VERSION" "$PLIST" 2>/dev/null ||
        /usr/libexec/PlistBuddy -c "Add :$key string $VERSION" "$PLIST"
done
codesign --force --deep --sign - "dist/Lab Logs.app" 2>/dev/null || true

echo "✓ Built dist/Lab Logs.app (version $VERSION)"

if [ "${1:-}" = "--install" ]; then
    DEST="/Applications"
    [ -w "$DEST" ] || { DEST="$HOME/Applications"; mkdir -p "$DEST"; }
    pkill -f "Lab Logs.app/Contents/MacOS" 2>/dev/null || true
    rm -rf "$DEST/Lab Logs.app"
    cp -R "dist/Lab Logs.app" "$DEST/"
    xattr -dr com.apple.quarantine "$DEST/Lab Logs.app" 2>/dev/null || true
    echo "✓ Installed to $DEST — open it from Launchpad or Spotlight"
fi
