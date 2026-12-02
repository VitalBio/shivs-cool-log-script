"""
The app's look: a slate-blue sidebar, warm off-white background, and white cards.
Colours are named here once; everything else refers to these names.
"""

from PyQt5.QtGui import QColor, QPalette

# ── colours ───────────────────────────────────────────────────────────────────
INK, SUBTLE, MUTED = "#1B1D21", "#5C6068", "#8B8F97"
BG, CARD, BORDER, DIVIDER = "#F7F5EF", "#FFFFFF", "#E5E3DD", "#EFEDE7"
ACCENT, ACCENT_DARK, ACCENT_SOFT = "#2F6DA8", "#245687", "#E2ECF7"
SIDEBAR, SIDEBAR_HOVER, SIDEBAR_ACTIVE = "#33557A", "#3D648D", "#4A77A4"
SIDEBAR_TEXT, SIDEBAR_MUTED = "#D3DEEA", "#9BB2C8"
GREEN, AMBER, RED, BLUE, TEAL = "#2E7D5B", "#9A6408", "#B03A2E", "#2F5E9E", "#55AE9C"

# status pills: kind → (background, text)
PILLS = {"ok":      ("#E2F1EA", "#2B6B4D"),
         "warn":    ("#FBEFD5", "#8A5A0B"),
         "bad":     ("#FBE3E1", "#A32D2D"),
         "info":    ("#E2ECF7", "#2A5E92"),
         "neutral": ("#EEECE7", "#5C6068")}

# The log panes. Dark, so a wall of journald text is easier on the eyes than the
# cards around it, with error and warning lines picked out. The two highlight
# colours are chosen to stay readable on that background rather than to match the
# red and amber used on the light cards, which wash out on it.
CONSOLE_BG, CONSOLE_FG = "#1B2430", "#D8E1EC"
CONSOLE_ERROR_FG, CONSOLE_ERROR_BG = "#FF8A80", "#40222A"
CONSOLE_WARN_FG, CONSOLE_WARN_BG = "#F0C04A", "#3A3017"

# One colour per driver, so the same service is always the same colour.
SERVICE_COLORS = {"conductor": ACCENT, "cc": TEAL, "ht": "#C08A3E",
                  "ia": "#8A6FB0", "ch": "#4FA3C7"}

STYLESHEET = f"""
    QWidget {{ font-size: 13px; color: {INK}; }}
    QMainWindow, QDialog, QWidget#content, QStackedWidget, QScrollArea, QWidget#page {{ background: {BG}; }}
    QLabel {{ background: transparent; }}
    QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}
    QFrame#sidebar {{ background: {SIDEBAR}; }}
    QFrame#sideCard {{ background: #3C6490; border-radius: 10px; }}
    QFrame#hline {{ background: {DIVIDER}; max-height: 1px; min-height: 1px; border: none; }}

    QLineEdit, QSpinBox, QDateTimeEdit {{
        background: #FFFFFF; border: 1px solid #DAD8D2; border-radius: 8px;
        padding: 7px 10px; selection-background-color: {ACCENT}; selection-color: #FFFFFF;
    }}
    QLineEdit:focus, QSpinBox:focus, QDateTimeEdit:focus {{ border: 1px solid {ACCENT}; }}
    QLineEdit#search {{ padding-left: 12px; border-radius: 10px; min-width: 240px; }}
    QComboBox {{ background: #FFFFFF; border: 1px solid #DAD8D2; border-radius: 8px; padding: 7px 10px; }}
    QComboBox:focus {{ border: 1px solid {ACCENT}; }}
    QComboBox QAbstractItemView {{
        background: #FFFFFF; border: 1px solid {BORDER}; selection-background-color: {ACCENT_SOFT};
        selection-color: {INK}; outline: none; padding: 4px;
    }}
    QCheckBox {{ spacing: 8px; }}

    QPushButton {{
        background: #FFFFFF; border: 1px solid #DAD8D2; border-radius: 8px; padding: 7px 14px;
    }}
    QPushButton:hover {{ background: {BG}; }}
    QPushButton:pressed {{ background: {BORDER}; }}
    QPushButton:disabled {{ color: #B4B2AC; }}
    QPushButton#primary {{
        background: {ACCENT}; color: #FFFFFF; border: 1px solid {ACCENT}; font-weight: 600;
    }}
    QPushButton#primary:hover {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; }}
    QPushButton#primary:disabled {{ background: #A9C2DA; border-color: #A9C2DA; color: #FFFFFF; }}
    QPushButton#danger {{ background: #FBE3E1; color: #A32D2D; border: 1px solid #F3C4BF; }}
    QPushButton#danger:hover {{ background: #F7D3CF; }}
    QPushButton#danger:disabled {{
        background: #F5F3EF; color: #BDB9B2; border: 1px solid {BORDER};
    }}
    QPushButton#link {{ background: transparent; border: none; color: {ACCENT}; padding: 2px 4px; }}
    QPushButton#link:hover {{ text-decoration: underline; }}
    QPushButton#chip {{ border-radius: 15px; padding: 6px 14px; }}
    QPushButton#chip:checked {{ background: {ACCENT}; color: #FFFFFF; border-color: {ACCENT}; font-weight: 600; }}
    QPushButton#nav {{
        text-align: left; color: {SIDEBAR_TEXT}; background: transparent; border: none;
        border-radius: 8px; padding: 9px 12px; font-size: 14px;
    }}
    QPushButton#nav:hover {{ background: {SIDEBAR_HOVER}; }}
    QPushButton#nav:checked {{ background: {SIDEBAR_ACTIVE}; color: #FFFFFF; font-weight: 600; }}
    QPushButton#update {{
        background: #2A78D6; color: #FFFFFF; border: none; font-weight: 600;
        padding: 6px 10px; border-radius: 7px; font-size: 12px;
    }}
    QPushButton#update:hover {{ background: #1F63B8; }}

    QTableWidget {{
        background: #FFFFFF; border: none; gridline-color: {DIVIDER};
        selection-background-color: {ACCENT_SOFT}; selection-color: {INK};
    }}
    QTableWidget::item {{ padding: 0 10px; border: none; border-bottom: 1px solid {DIVIDER}; }}
    QTableWidget::item:selected {{
        padding: 0 10px; border: none; border-bottom: 1px solid {DIVIDER};
        background: {ACCENT_SOFT}; color: {INK};
    }}
    QHeaderView::section {{
        background: #FFFFFF; color: {MUTED}; font-size: 11px; font-weight: 600;
        padding: 8px 10px; border: none; border-bottom: 1px solid {BORDER};
    }}
    QProgressBar {{
        background: {DIVIDER}; border: none; border-radius: 4px;
    }}
    QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}

    QPlainTextEdit#console {{
        background: {CONSOLE_BG}; color: {CONSOLE_FG}; border: 1px solid #16202B;
        border-radius: 10px; padding: 10px; selection-background-color: {ACCENT};
    }}

    QCalendarWidget QAbstractItemView:enabled {{
        background: #FFFFFF; selection-background-color: {ACCENT}; selection-color: #FFFFFF;
        outline: none; color: {INK};
    }}
    QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: #FFFFFF; }}
    QCalendarWidget QToolButton {{ color: {INK}; background: transparent; border: none; padding: 5px 8px; }}
    QCalendarWidget QToolButton:hover {{ background: {BG}; border-radius: 6px; }}
    QCalendarWidget QAbstractItemView:disabled {{ color: #C8C6C0; }}
    QCalendarWidget QSpinBox {{ padding: 2px 6px; }}

    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: #CFCDC7; border-radius: 3px; min-height: 30px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: #CFCDC7; border-radius: 3px; min-width: 30px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QToolTip {{ background: #FFFFFF; color: {INK}; border: 1px solid {BORDER}; padding: 6px; }}
"""


def palette():
    """A light palette, so dialogs stay readable when macOS is in dark mode."""
    pal = QPalette()
    for role, color in [(QPalette.Window, BG), (QPalette.WindowText, INK),
                        (QPalette.Base, "#FFFFFF"), (QPalette.AlternateBase, "#FAFAF8"),
                        (QPalette.Text, INK), (QPalette.Button, "#FFFFFF"),
                        (QPalette.ButtonText, INK), (QPalette.ToolTipBase, "#FFFFFF"),
                        (QPalette.ToolTipText, INK), (QPalette.Highlight, ACCENT),
                        (QPalette.HighlightedText, "#FFFFFF"), (QPalette.PlaceholderText, MUTED),
                        (QPalette.Link, ACCENT)]:
        pal.setColor(role, QColor(color))
    return pal
