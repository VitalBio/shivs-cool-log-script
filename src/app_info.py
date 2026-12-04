"""
The app's name, version and where its releases live.

Bump APP_VERSION for each release, then push a matching tag (v3.3.3); the release
build checks that they match.
"""

APP_TITLE   = "The Lore Keeper"
APP_VERSION = "3.3.3"         # bump this for each release, then push a matching tag (v3.3.3)
REPO        = "VitalBio/shivs-cool-log-script"
INSTALL_CMD = f"curl -fsSL https://raw.githubusercontent.com/{REPO}/main/install.sh | bash"
