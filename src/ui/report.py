r"""
The report, set as the app would set it rather than as a text file.

Markdown is how this travels: it is what Claude writes, what Copy and Save
hand over, and what becomes a Jira comment. It is not how it should be read.
On screen it was a monospace dump -- every line the same weight, the same
size, headings indistinguishable from log strings -- so the one sentence worth
reading looked exactly like the 62nd repetition of a warning.

So the markdown is parsed once, by adf.blocks, and rendered twice: to ADF for
the ticket and to styled HTML here. One parser, so what you read on screen and
what lands on the ticket cannot drift apart.

Typography does the work the monospace was preventing:

  the finding      18px, the only large thing on the page
  body             13px sans at 150% leading, which is what makes a long
                   bullet readable rather than a block
  log strings      Menlo, tinted, inline -- monospace earns its place where
                   the characters matter and nowhere else
  caveats          11px, muted, after the thing they qualify

Qt's rich text understands a subset of CSS. Everything here sticks to the part
it actually honours -- font, colour, background, margins, and classes on block
elements -- rather than the part a browser would.
"""

import html as _html

from data import adf
from ui.theme import (ACCENT, ACCENT_SOFT, BORDER, DIVIDER, INK, MUTED, RED,
                      SUBTLE)

def _system_sans():
    """The family the rest of the app is already drawn in.

    `-apple-system` is a CSS keyword, not a family: Qt cannot match it, warns
    that it is populating aliases, and falls back to something else. Asking
    the font database gets the real name, which on this Mac is the system UI
    font rather than anything that can be hard-coded.
    """
    try:
        from PyQt5.QtGui import QFontDatabase
        from PyQt5.QtWidgets import QApplication
        if QApplication.instance() is None:
            return "Helvetica Neue"
        family = QFontDatabase.systemFont(QFontDatabase.GeneralFont).family()
        if family:
            return family
    except Exception:
        pass
    return "Helvetica Neue"


MONO = "Menlo"
_resolved = {}


def sans():
    """The app's own family, worked out once, after Qt is up.

    Lazy on purpose. Asking the font database at import time depends on a
    QApplication already existing, and whether it does is a question of which
    module imported which first -- the kind of thing that works until someone
    reorders two imports.
    """
    if "sans" not in _resolved:
        _resolved["sans"] = _system_sans()
    return _resolved["sans"]

CODE_BG = "#F1EFE9"

_STYLE = """
  body {{ font-family: {sans}; font-size: 13px; color: {INK};
          line-height: 150%; }}
  p {{ margin: 0 0 10px 0; line-height: 150%; }}

  p.lede {{ font-size: 16px; color: {INK}; font-weight: 600;
            line-height: 134%; margin: 2px 0 6px 0; }}
  p.lede-rest {{ font-size: 13px; color: {SUBTLE}; line-height: 152%;
                 margin: 0 0 18px 0; }}
  p.h1 {{ font-size: 11px; font-weight: 600; color: {MUTED};
          margin: 2px 0 10px 0; }}
  p.h2 {{ font-size: 11px; font-weight: 600; color: {MUTED};
          margin: 26px 0 10px 0; }}
  p.note {{ font-size: 11px; color: {MUTED}; margin: 14px 0 0 0;
            line-height: 145%; }}
  p.alert {{ font-size: 12px; color: {RED}; margin: 12px 0 6px 0; }}

  li {{ margin: 0 0 9px 0; line-height: 152%; }}

  code {{ font-family: {mono}; font-size: 11px; color: {SUBTLE};
          background-color: {CODE_BG}; }}
  pre {{ font-family: {mono}; font-size: 11px; color: {SUBTLE};
         background-color: {CODE_BG}; }}
  a {{ color: {ACCENT}; }}
  blockquote {{ color: {SUBTLE}; font-size: 12px; }}
  hr {{ color: {DIVIDER}; }}

  td, th {{ font-size: 11px; padding: 3px 7px; }}
  th {{ color: {MUTED}; font-weight: 600; }}
"""


def style():
    """The stylesheet, with the families filled in."""
    if "style" not in _resolved:
        _resolved["style"] = _STYLE.format(sans=sans(), mono=MONO, INK=INK,
                                           MUTED=MUTED, SUBTLE=SUBTLE,
                                           RED=RED, ACCENT=ACCENT,
                                           CODE_BG=CODE_BG, DIVIDER=DIVIDER)
    return _resolved["style"]


def document(markdown):
    """Markdown -> HTML for a QTextBrowser."""
    return "<body>" + "".join(_block(b) for b in adf.blocks(markdown)) + "</body>"


# ---------------------------------------------------------------------------


def _block(node, depth=0):
    kind = node.get("type")

    if kind == "paragraph":
        spans = node.get("content") or []
        style = _paragraph_class(spans)
        if style == "lede":
            return _lede(spans)
        return f"<p class=\"{style}\">{_inline(spans)}</p>"

    if kind == "heading":
        # Two sizes, not six. A report with six heading levels is a document;
        # this is one finding and the handful of facts behind it.
        level = (node.get("attrs") or {}).get("level", 1)
        return (f'<p class="{"h1" if level <= 2 else "h2"}">'
                f'{_inline(node.get("content") or [])}</p>')

    if kind in ("bulletList", "orderedList"):
        tag = "ul" if kind == "bulletList" else "ol"
        items = "".join(f"<li>{_items(i)}</li>"
                        for i in node.get("content") or [])
        return f"<{tag}>{items}</{tag}>"

    if kind == "codeBlock":
        text = "".join(c.get("text", "") for c in node.get("content") or [])
        return f"<pre>{_html.escape(text)}</pre>"

    if kind == "blockquote":
        inner = "".join(_block(c, depth + 1) for c in node.get("content") or [])
        return (f'<table width="100%" cellpadding="8" cellspacing="0"><tr>'
                f'<td bgcolor="{ACCENT_SOFT}">{inner}</td></tr></table>')

    if kind == "rule":
        # Nothing. Qt gives a table row a minimum height from the font, so the
        # hairline came out a thick grey band, and <hr> is worse. The headings
        # and their margins already separate the sections, which is what the
        # rule was there to do -- it stays in the markdown, where a divider
        # costs nothing and export may want it.
        return ""

    return ""


# `Root cause: X (HW). Then a sentence or three explaining it.` The first
# sentence is the finding and deserves the size; the rest is already an
# explanation and reads better at body size than shouted.
SENTENCE_END = (". ", "? ", "! ")


def _lede(spans):
    text = "".join(s.get("text", "") for s in spans)
    cut = _first_sentence_end(text)
    if cut <= 0 or len(text) - cut < 40:
        return f'<p class="lede">{_inline(spans)}</p>'
    head, tail = text[:cut].strip(), text[cut:].strip()
    return (f'<p class="lede">{_html.escape(head)}</p>'
            f'<p class="lede-rest">{_html.escape(tail)}</p>')


def _first_sentence_end(text):
    """Where the headline stops. A version number is not a full stop."""
    for index in range(len(text) - 1):
        if text[index] != "." or text[index + 1] not in " \n":
            continue
        if index and text[index - 1].isdigit() and _digit_before(text, index):
            continue                      # 4.20.12, not the end of a sentence
        return index + 1
    return -1


def _digit_before(text, index):
    back = index - 1
    while back >= 0 and (text[back].isdigit() or text[back] == "."):
        back -= 1
    return back < index - 1 and (back < 0 or not text[back].isalpha())


def _items(item):
    return "".join(_block(c) for c in item.get("content") or [])


def _paragraph_class(spans):
    """A paragraph that is entirely bold is the finding, not a sentence."""
    real = [s for s in spans if s.get("text", "").strip()]
    if real and all(any(m.get("type") == "strong" for m in s.get("marks") or [])
                    for s in real):
        text = "".join(s.get("text", "") for s in real)
        if len(text) > 24:
            return "lede"
    text = "".join(s.get("text", "") for s in spans)
    if text.startswith("Written by Claude") or text.startswith("Every one of"):
        return "note"
    return ""


def _inline(spans):
    out = []
    for span in spans:
        text = _html.escape(span.get("text", ""))
        if not text:
            continue
        marks = [m.get("type") for m in span.get("marks") or []]
        href = next((m["attrs"]["href"] for m in span.get("marks") or []
                     if m.get("type") == "link"), "")
        if "code" in marks:
            # Nothing else is applied over a code span: the point of it is
            # that the characters are exactly what the log said.
            out.append(f"<code>{text}</code>")
            continue
        if "strong" in marks:
            text = f"<b>{text}</b>"
        if "em" in marks:
            text = f"<i>{text}</i>"
        if href:
            text = f'<a href="{_html.escape(href)}">{text}</a>'
        out.append(text)
    return "".join(out)
