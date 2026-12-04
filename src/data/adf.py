r"""
Markdown to Atlassian Document Format.

Jira's v3 API will not take markdown. A comment body is a document tree, and
the usual shortcut -- drop the whole text into one paragraph with hard breaks
-- turns a findings list into a wall of grey. The findings are bullets with
bold leads and quoted log strings in them, and all three of those carry
meaning: the bullet says where one claim ends, the bold says which part is the
conclusion, and the code mark says "this is quoted verbatim, not my wording".
Flattening them loses exactly the distinctions the analysis was careful to
make, so this converts them properly.

The subset handled is the subset the analysis actually produces: headings,
bullets, paragraphs, code blocks, blockquotes, rules, and inline bold, code
and links. Anything else is kept as text rather than dropped -- a table
becomes a code block, which is ugly and complete, instead of pretty and
missing. Losing content silently is the one outcome worth ruling out.

Nothing here talks to Jira. It is a pure function, so it can be tested
exhaustively without posting anything to anyone's ticket.
"""

import re

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
BULLET_RE = re.compile(r"^\s*[-*]\s+(.*)$")
ORDERED_RE = re.compile(r"^\s*(\d{1,3})[.)]\s+(.*)$")
QUOTE_RE = re.compile(r"^>\s?(.*)$")
FENCE_RE = re.compile(r"^\s*```(\w*)\s*$")
RULE_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
TABLE_RE = re.compile(r"^\s*\|.*\|\s*$")

# Inline, in the order they are tried. Bold before italic so `**x**` is not
# read as two italics.
BOLD_RE = re.compile(r"\*\*(.+?)\*\*", re.S)
# Italic, both spellings. Neither may swallow a bold marker, and the
# underscore form must not fire inside snake_case -- `init_temp_control` is a
# function name, not two words with something emphasised between them.
EM_STAR_RE = re.compile(r"(?<!\*)\*(?!\*)([^*\n]+?)\*(?!\*)")
EM_BAR_RE = re.compile(r"(?<![A-Za-z0-9_])_([^_\n]+?)_(?![A-Za-z0-9_])")
CODE_RE = re.compile(r"`([^`\n]+)`")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
BARE_LINK_RE = re.compile(r"<(https?://[^>\s]+)>")
URL_RE = re.compile(r"(?<![(<\w])(https?://[^\s)<>\]]+)")

MAX_COMMENT = 32000          # Jira rejects very large bodies

# Marks the `code` mark may not share a text node with. This is Jira's rule,
# not a preference: a node carrying both `code` and `em` is refused by the
# comment API with a bare HTTP 400, and the whole comment goes with it.
#
# It is reachable from ordinary markdown. `_text with `a quote` inside_` nests
# a code span inside an emphasis span, which is exactly what the provenance
# line on every posted analysis looks like -- so this was not an edge case,
# it was every post. `link` is absent from the list deliberately: a linked
# code span is allowed, and is how a quoted URL should render.
CODE_EXCLUDES = ("em", "strong", "strike", "subsup", "textColor", "underline")


def document(markdown):
    """A full ADF doc, ready to be a comment body."""
    content = blocks(markdown)
    if not content:
        content = [_para([_text(" ")])]
    return {"type": "doc", "version": 1, "content": content}


def blocks(markdown):
    """Markdown -> a list of ADF block nodes."""
    lines = (markdown or "").replace("\r\n", "\n").split("\n")
    out = []
    index = 0
    while index < len(lines):
        line = lines[index]

        fence = FENCE_RE.match(line)
        if fence:
            body, index = _gather_fence(lines, index)
            if body.strip():
                out.append(_code_block(body, fence.group(1)))
            continue

        if TABLE_RE.match(line):
            body, index = _gather_while(lines, index, TABLE_RE.match)
            # No table node here on purpose: a Jira table built from markdown
            # pipes is fiddly to get right and easy to get subtly wrong. A
            # code block keeps every cell and every column, legibly.
            out.append(_code_block(body, ""))
            continue

        if RULE_RE.match(line):
            out.append({"type": "rule"})
            index += 1
            continue

        heading = HEADING_RE.match(line)
        if heading:
            spans = inline(heading.group(2))
            if spans:
                out.append({"type": "heading",
                            "attrs": {"level": min(6, len(heading.group(1)))},
                            "content": spans})
            index += 1
            continue

        if QUOTE_RE.match(line) and line.lstrip().startswith(">"):
            body, index = _gather_while(lines, index,
                                        lambda s: s.lstrip().startswith(">"))
            inner = "\n".join(QUOTE_RE.match(s.lstrip()).group(1)
                              for s in body.split("\n"))
            nested = blocks(inner) or [_para([_text(" ")])]
            out.append({"type": "blockquote", "content": nested})
            continue

        if BULLET_RE.match(line):
            items, index = _gather_list(lines, index, BULLET_RE, group=1)
            out.append({"type": "bulletList", "content": items})
            continue

        if ORDERED_RE.match(line):
            items, index = _gather_list(lines, index, ORDERED_RE, group=2)
            out.append({"type": "orderedList", "attrs": {"order": 1},
                        "content": items})
            continue

        if not line.strip():
            index += 1
            continue

        body, index = _gather_paragraph(lines, index)
        spans = inline(body)
        if spans:
            out.append(_para(spans))
    return out


# ---------------------------------------------------------------------------


def _gather_fence(lines, index):
    index += 1
    body = []
    while index < len(lines) and not FENCE_RE.match(lines[index]):
        body.append(lines[index])
        index += 1
    return "\n".join(body), min(index + 1, len(lines))


def _gather_while(lines, index, keep):
    body = []
    while index < len(lines) and keep(lines[index]):
        body.append(lines[index])
        index += 1
    return "\n".join(body), index


def _gather_paragraph(lines, index):
    """Up to the next blank line or the next thing that is not a paragraph."""
    body = []
    while index < len(lines):
        line = lines[index]
        if (not line.strip() or HEADING_RE.match(line) or BULLET_RE.match(line)
                or ORDERED_RE.match(line) or FENCE_RE.match(line)
                or RULE_RE.match(line) or TABLE_RE.match(line)
                or line.lstrip().startswith(">")):
            break
        body.append(line.strip())
        index += 1
    return " ".join(body), index


def _gather_list(lines, index, pattern, group):
    """List items, including lines wrapped underneath one."""
    items = []
    while index < len(lines):
        match = pattern.match(lines[index])
        if not match:
            break
        text = [match.group(group)]
        index += 1
        # A continuation line is indented and is not itself a new item.
        while (index < len(lines) and lines[index].strip()
               and not pattern.match(lines[index])
               and not BULLET_RE.match(lines[index])
               and not ORDERED_RE.match(lines[index])
               and not HEADING_RE.match(lines[index])
               and lines[index].startswith((" ", "\t"))):
            text.append(lines[index].strip())
            index += 1
        spans = inline(" ".join(text)) or [_text(" ")]
        items.append({"type": "listItem", "content": [_para(spans)]})
    return items, index


def _para(spans):
    return {"type": "paragraph", "content": spans}


def _text(text, marks=None):
    node = {"type": "text", "text": text}
    if marks:
        node["marks"] = marks
    return node


def _code_block(body, language):
    node = {"type": "codeBlock", "content": [_text(body)] if body else []}
    if language:
        node["attrs"] = {"language": language}
    return node


# ---------------------------------------------------------------------------


def inline(text):
    """Inline markdown -> ADF text nodes with marks.

    Code is taken first and never looked inside. A log line can hold asterisks
    and brackets, and reading those as formatting would quietly rewrite a
    string the analysis went to the trouble of quoting verbatim.
    """
    if not text:
        return []
    return _scan(text, [])


def _scan(text, marks):
    out = []
    while text:
        best = None
        for pattern, kind in ((CODE_RE, "code"), (BOLD_RE, "strong"),
                              (EM_STAR_RE, "em"), (EM_BAR_RE, "em"),
                              (LINK_RE, "link"), (BARE_LINK_RE, "bare"),
                              (URL_RE, "url")):
            found = pattern.search(text)
            if found and (best is None or found.start() < best[0].start()):
                best = (found, kind)
        if best is None:
            out.append(_text(text, marks or None))
            break

        found, kind = best
        if found.start():
            out.append(_text(text[:found.start()], marks or None))

        if kind == "code":
            # No recursion: the point of a code mark is that its contents are
            # literal.
            out.append(_text(found.group(1), _code_marks(marks)))
        elif kind in ("strong", "em"):
            out.extend(_scan(found.group(1), (marks or []) + [{"type": kind}]))
        elif kind == "link":
            # Recursed, so `[`the run`](url)` is a quoted link rather than a
            # link whose text happens to contain two backticks. A code mark
            # may legally sit under a link; it may not sit under emphasis,
            # which is what _code_marks is for.
            out.extend(_scan(found.group(1), _linked(marks, found.group(2))))
        else:
            url = found.group(1)
            out.append(_text(url, _linked(marks, url)))
        text = text[found.end():]
    return [node for node in out if node["text"]]


def _linked(marks, href):
    """Add a link mark, unless this text is already inside one.

    A URL written inside the text of a link would otherwise mark it twice,
    and a text node with two link marks is not a document Jira accepts.
    """
    marks = list(marks or [])
    if any(m.get("type") == "link" for m in marks):
        return marks
    return marks + [_link(href)]


def _code_marks(marks):
    """`code`, plus whatever it is allowed to keep company with.

    Dropping the outer emphasis rather than dropping the code mark is the
    right way round: the code mark is the one carrying meaning -- it says the
    characters are quoted verbatim from a log -- while the italics around a
    whole sentence are decoration that the reader loses nothing by.
    """
    kept = [m for m in (marks or []) if m.get("type") not in CODE_EXCLUDES]
    return kept + [{"type": "code"}]


def _link(href):
    return {"type": "link", "attrs": {"href": href}}


# ---------------------------------------------------------------------------


def plain(node):
    """ADF back to text. Only used to show what will be posted."""
    from data import ticket
    return ticket.adf_text(node)


def too_long(markdown):
    return len(markdown or "") > MAX_COMMENT


# ---------------------------------------------------------------------------
# Checking a document before it is sent
#
# Jira answers an invalid comment body with a bare `400` and no explanation
# worth reading, which is a miserable thing to debug from the outside: the
# comment is refused whole, so one bad text node loses the entire analysis and
# the message names neither the node nor the rule. The first real post this
# app ever made failed exactly that way.
#
# So the rules Jira enforces are written down here and checked on this side,
# where a violation can name the node and the rule that it breaks. This is not
# the full ADF schema -- it is the handful of constraints a document built
# from markdown can actually run into.

BLOCKQUOTE_ALLOWS = ("paragraph", "bulletList", "orderedList", "codeBlock")
LIST_ITEM_ALLOWS = ("paragraph", "bulletList", "orderedList", "codeBlock")


def problems(doc):
    """Every rule this document breaks, as readable sentences."""
    found = []
    if not isinstance(doc, dict) or doc.get("type") != "doc":
        return ["The document is not an ADF doc node."]
    if doc.get("version") != 1:
        found.append("The doc node is missing `version: 1`.")
    if not doc.get("content"):
        found.append("The doc node has no content.")
    for node in doc.get("content") or []:
        _check(node, found)
    return found


def _check(node, found, inside=""):
    if not isinstance(node, dict):
        found.append(f"A {inside or 'doc'} holds something that is not a node.")
        return
    kind = node.get("type")

    if kind == "text":
        text = node.get("text")
        if not text:
            found.append("A text node has no text; Jira rejects an empty one.")
        marks = [m.get("type") for m in node.get("marks") or []]
        clash = [m for m in marks if m in CODE_EXCLUDES]
        if "code" in marks and clash:
            found.append(
                f"`{(text or '')[:40]}` carries the code mark together with "
                f"{', '.join(clash)}, which Jira refuses.")
        for mark in node.get("marks") or []:
            if mark.get("type") == "link":
                href = (mark.get("attrs") or {}).get("href") or ""
                if not href.startswith(("http://", "https://")):
                    found.append(f"A link mark has a href Jira will not take: "
                                 f"`{href[:60]}`.")
        return

    if kind == "heading":
        level = (node.get("attrs") or {}).get("level")
        if not isinstance(level, int) or not 1 <= level <= 6:
            found.append(f"A heading has level {level!r}; Jira allows 1 to 6.")

    if kind == "blockquote":
        for child in node.get("content") or []:
            if isinstance(child, dict) and child.get("type") not in BLOCKQUOTE_ALLOWS:
                found.append(f"A blockquote holds a {child.get('type')}, which "
                             "Jira does not allow inside one.")

    if kind == "listItem":
        children = node.get("content") or []
        if not children:
            found.append("A list item is empty.")
        elif isinstance(children[0], dict) and children[0].get("type") != "paragraph":
            found.append(f"A list item starts with a {children[0].get('type')}; "
                         "Jira wants a paragraph first.")
        for child in children:
            if isinstance(child, dict) and child.get("type") not in LIST_ITEM_ALLOWS:
                found.append(f"A list item holds a {child.get('type')}, which "
                             "Jira does not allow inside one.")

    for child in node.get("content") or []:
        _check(child, found, kind)
