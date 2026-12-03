"""
The handful of things the app remembers about itself — whether to offer updates,
and where you were when one restarted it.

Lives beside the other Mac apps' settings rather than in the home folder, so it
doesn't add another dotfile next to the ones the shell scripts own.
"""

import json, os, sys

APP_FOLDER = "LoreKeeper"


def _data_dir():
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif os.name == "nt":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    return os.path.join(base, APP_FOLDER)


DATA_DIR = _data_dir()
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")

DEFAULTS = {
    "auto_update": True,     # check, download, then ask. Never installs on its own.
    "archive_cap_gb": 5,     # compress archived runs once OLD_LOGS passes this
    "auto_compact": True,
    # Analysis. Off until someone says they have the repo: a wrong path is
    # worse than no path, because it looks like it is citing something.
    "device_sw_enabled": False,
    "device_sw_path": "",
}


def load():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_FILE) as fh:
            found = json.load(fh)
        if isinstance(found, dict):
            cfg.update(found)
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = CONFIG_FILE + ".part"
        with open(tmp, "w") as fh:
            json.dump(cfg, fh, indent=2)
        os.replace(tmp, CONFIG_FILE)
    except OSError:
        pass
