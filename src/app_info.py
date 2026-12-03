"""
The app's name, version and where its releases live.

Bump APP_VERSION for each release, then push a matching tag (v3.2.1); the release
build checks that they match.
"""

APP_TITLE   = "The Lore Keeper"
APP_VERSION = "3.2.1"         # bump this for each release, then push a matching tag (v3.2.1)
REPO        = "VitalBio/shivs-cool-log-script"
INSTALL_CMD = f"curl -fsSL https://raw.githubusercontent.com/{REPO}/main/install.sh | bash"
