"""
The Lore Keeper — pull journald logs off lab devices, keep track of what was pulled, and
attach any of it to a Jira ticket.

The window is a front end for the shell scripts that already do the work, so
`gl`, `glm` and `glj` in a terminal keep behaving exactly as they did.

Run from source (from the repo root):
    pip install -r requirements.txt
    python src/lore_keeper.py

Build a double-clickable app:
    ./scripts/build_mac.sh
"""

import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # so "ui" and "data" import

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt

from app_info import APP_TITLE, APP_VERSION
from ui import theme
from ui.main_window import MainWindow


def main():
    # A headless check of this exact build, for when someone's updates fail:
    #   "/Applications/The Lore Keeper.app/Contents/MacOS/The Lore Keeper" --check-github
    if "--check-github" in sys.argv:
        from ui import updates
        sys.exit(updates.self_check())

    # The same idea for what Analysis needs. Worth having as a flag rather than
    # a page: PATH is what differs between running from source and running the
    # built .app, and it is exactly what finding `claude` depends on.
    if "--check-analysis" in sys.argv:
        from data import analysis_setup
        sys.exit(analysis_setup.self_check())

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")             # consistent look on every Mac
    app.setPalette(theme.palette())
    app.setStyleSheet(theme.STYLESHEET)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
