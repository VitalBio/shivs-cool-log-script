"""
Checks for markdown to Atlassian Document Format.

This is the last thing that runs before text leaves the machine and lands
somewhere other people read, so the bar is "nothing is lost and nothing is
invented" rather than "it looks about right". The round-trip test is the one
that matters: every character of a real analysis has to survive.

A pure function, so all of this runs without posting anything to anyone's
ticket.

Run:  python3 tests/test_adf.py
"""

import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import adf, ticket           # noqa: E402


def kinds(markdown):
    return [b["type"] for b in adf.blocks(markdown)]


def marks_of(node, found=None):
    found = [] if found is None else found
    if isinstance(node, dict):
        for mark in node.get("marks") or []:
            found.append(mark["type"])
        for child in node.get("content") or []:
            marks_of(child, found)
    elif isinstance(node, list):
        for child in node:
            marks_of(child, found)
    return found


class Blocks(unittest.TestCase):

    def test_headings_carry_their_level(self):
        blocks = adf.blocks("# One\n\n### Three")
        self.assertEqual([b["attrs"]["level"] for b in blocks], [1, 3])

    def test_bullets_become_one_list(self):
        self.assertEqual(kinds("- a\n- b\n- c"), ["bulletList"])
        self.assertEqual(len(adf.blocks("- a\n- b\n- c")[0]["content"]), 3)

    def test_a_wrapped_bullet_stays_one_item(self):
        blocks = adf.blocks("- the first part\n  and its continuation\n- second")
        items = blocks[0]["content"]
        self.assertEqual(len(items), 2)
        self.assertIn("continuation",
                      ticket.adf_text(items[0]))

    def test_numbered_lists(self):
        self.assertEqual(kinds("1. one\n2. two"), ["orderedList"])

    def test_code_fence_keeps_its_contents_exactly(self):
        body = 'error!(x = ?e, "run single subsystem request fault");'
        block = adf.blocks(f"```rust\n{body}\n```")[0]
        self.assertEqual(block["type"], "codeBlock")
        self.assertEqual(block["content"][0]["text"], body)
        self.assertEqual(block["attrs"]["language"], "rust")

    def test_a_table_becomes_a_code_block_rather_than_vanishing(self):
        """Ugly and complete beats pretty and missing."""
        table = "| a | b |\n|---|---|\n| 1 | 2 |"
        block = adf.blocks(table)[0]
        self.assertEqual(block["type"], "codeBlock")
        for cell in ("a", "b", "1", "2"):
            self.assertIn(cell, block["content"][0]["text"])

    def test_blockquote_and_rule(self):
        self.assertEqual(kinds("> quoted\n\n---\n\nafter"),
                         ["blockquote", "rule", "paragraph"])

    def test_blank_lines_do_not_make_empty_paragraphs(self):
        """ADF rejects a text node with no text."""
        for block in adf.blocks("a\n\n\n\nb"):
            for node in block.get("content") or []:
                self.assertTrue(node.get("text", "x"))

    def test_an_empty_document_is_still_valid(self):
        doc = adf.document("")
        self.assertEqual(doc["type"], "doc")
        self.assertTrue(doc["content"])


class Inline(unittest.TestCase):

    def test_bold_and_code(self):
        nodes = adf.inline("**Root cause** was `write after close`")
        self.assertIn("strong", marks_of(nodes))
        self.assertIn("code", marks_of(nodes))

    def test_code_contents_are_never_reformatted(self):
        """A log line holds asterisks and brackets. Reading those as markdown
        would quietly rewrite a string the analysis quoted verbatim."""
        raw = "foo **not bold** [not a link](x) _nope_"
        nodes = adf.inline(f"`{raw}`")
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0]["text"], raw)
        self.assertEqual([m["type"] for m in nodes[0]["marks"]], ["code"])

    def test_links_in_three_spellings(self):
        for text in ("[the run](http://jetson-21:8008/x)",
                     "<http://jetson-21:8008/x>",
                     "see http://jetson-21:8008/x now"):
            nodes = adf.inline(text)
            hrefs = [m["attrs"]["href"] for n in nodes
                     for m in n.get("marks") or [] if m["type"] == "link"]
            self.assertEqual(hrefs, ["http://jetson-21:8008/x"], text)

    def test_bold_wins_over_italic_markers(self):
        nodes = adf.inline("**bold**")
        self.assertEqual(nodes[0]["text"], "bold")
        self.assertIn("strong", marks_of(nodes))

    def test_italics_in_both_spellings(self):
        """These rendered as literal underscores and asterisks on screen,
        because the parser only knew about bold."""
        for text in ("_Written by Claude._", "*Written by Claude.*"):
            nodes = adf.inline(text)
            self.assertIn("em", marks_of(nodes), text)
            self.assertEqual(nodes[0]["text"], "Written by Claude.", text)

    def test_snake_case_is_not_two_words_with_emphasis_between(self):
        """`app.init_temp_control_failed` is a function name."""
        for text in ("app.init_temp_control_failed", "a_b and c_d"):
            nodes = adf.inline(text)
            self.assertNotIn("em", marks_of(nodes), text)
            self.assertEqual(nodes[0]["text"], text, text)

    def test_bold_is_not_read_as_two_italics(self):
        nodes = adf.inline("**Root cause**")
        self.assertIn("strong", marks_of(nodes))
        self.assertNotIn("em", marks_of(nodes))

    def test_stars_inside_a_code_span_stay_literal(self):
        nodes = adf.inline("`literal *stars* and _bars_`")
        self.assertEqual(nodes[0]["text"], "literal *stars* and _bars_")

    def test_plain_text_survives_untouched(self):
        self.assertEqual(adf.inline("just words")[0]["text"], "just words")


class NothingIsLost(unittest.TestCase):
    """The test this module exists for."""

    REAL = """\
**Root cause: Gantry M2 encoder error over limit (Not determined). The gantry \
lost position mid-move.**

- The first error is at `09:44:26`, `run single subsystem request fault` with \
`GantryError(GantryExecutionError(...))`. The 62 `channel queue overflow` are \
spread evenly, with no `problink fault` or `BufferError(Overflow)`.
- Logged at `host/conductor/src/subsystem/mod.rs:495`.
- **Unverified:** one run on one unit cannot separate a failing encoder from a \
blockage.

**Next steps**
- Pull the firmware log around `09:44:26`.
- See <https://vitalbio.atlassian.net/browse/PROD-8990>.

---
_Written by Claude. A reading of the evidence, not a measurement._"""

    def flat(self, text):
        return re.sub(r"[^a-z0-9]", "", text.lower())

    def test_every_character_survives_the_conversion(self):
        back = ticket.adf_text(adf.document(self.REAL))
        stripped = self.REAL.replace("**", "").replace("`", "")
        stripped = stripped.replace("<", "").replace(">", "")
        stripped = stripped.replace("_", "")
        self.assertEqual(self.flat(stripped), self.flat(back))

    def test_every_quoted_string_survives_verbatim(self):
        back = ticket.adf_text(adf.document(self.REAL))
        for quote in re.findall(r"`([^`\n]+)`", self.REAL):
            self.assertIn(quote, back)

    def test_the_result_is_json_serialisable(self):
        self.assertTrue(json.dumps(adf.document(self.REAL)))

    def test_the_shape_is_what_jira_expects(self):
        doc = adf.document(self.REAL)
        self.assertEqual(doc["type"], "doc")
        self.assertEqual(doc["version"], 1)
        self.assertIsInstance(doc["content"], list)
        self._walk(doc)

    def _walk(self, node):
        """Every text node has text; every list item holds blocks."""
        if isinstance(node, dict):
            if node.get("type") == "text":
                self.assertTrue(node["text"], "empty text node")
            if node.get("type") == "listItem":
                self.assertTrue(node["content"])
                for child in node["content"]:
                    self.assertIn(child["type"],
                                  ("paragraph", "bulletList", "orderedList"))
            for child in node.get("content") or []:
                self._walk(child)
        elif isinstance(node, list):
            for child in node:
                self._walk(child)


class Guards(unittest.TestCase):

    def test_an_oversized_body_is_refused_before_it_is_sent(self):
        self.assertTrue(adf.too_long("x" * (adf.MAX_COMMENT + 1)))
        self.assertFalse(adf.too_long("x" * 100))

    def test_rubbish_does_not_raise(self):
        for text in (None, "", "   ", "```\n", "- ", "#", "|", ">", "**"):
            self.assertTrue(adf.document(text)["content"], repr(text))


class JiraWillAccept(unittest.TestCase):
    """The rules Jira enforces, checked on this side.

    These exist because of a real failure: the first analysis ever posted came
    back as "Jira answered 400." and nothing else. The cause was a text node
    carrying `code` and `em` at once -- illegal in ADF -- produced by the
    provenance line that every posted comment ends with. So it was not an
    unlucky document; no post could ever have succeeded.
    """

    def marks_on(self, text):
        return [[m["type"] for m in n.get("marks") or []]
                for n in adf.inline(text)]

    def test_a_quote_inside_italics_does_not_carry_both_marks(self):
        """The exact shape of the line that broke it."""
        seen = self.marks_on("_Written by Claude from `proto-0028`._")
        self.assertIn(["code"], seen)
        for marks in seen:
            self.assertFalse("code" in marks and "em" in marks, marks)

    def test_a_quote_inside_bold_does_not_carry_both_marks(self):
        for marks in self.marks_on("**Root cause: `GantryError` on M2.**"):
            if "code" in marks:
                self.assertEqual(marks, ["code"])

    def test_the_code_mark_is_kept_and_the_emphasis_dropped(self):
        """Which way round matters. The code mark says these characters are
        quoted verbatim from a log; the italics are decoration."""
        nodes = adf.inline("_see `write after close` here_")
        quoted = [n for n in nodes if n["text"] == "write after close"]
        self.assertEqual(len(quoted), 1)
        self.assertEqual([m["type"] for m in quoted[0]["marks"]], ["code"])

    def test_a_linked_quote_keeps_both_marks(self):
        """`link` is not in the exclusion list on purpose: Jira allows a
        quoted link, and the backticks used to survive into the text."""
        nodes = adf.inline("[`the run`](http://jetson-21:8008/x)")
        self.assertEqual(nodes[0]["text"], "the run")
        self.assertEqual(sorted(m["type"] for m in nodes[0]["marks"]),
                         ["code", "link"])

    def test_a_url_inside_link_text_is_not_marked_twice(self):
        """Two link marks on one node is not a document Jira accepts."""
        for node in adf.inline("[see http://a.b/c here](http://x.y/z)"):
            links = [m for m in node.get("marks") or [] if m["type"] == "link"]
            self.assertLessEqual(len(links), 1, node)
        self.assertEqual(adf.problems(adf.document(
            "[see http://a.b/c here](http://x.y/z)")), [])

    # -- the checker itself --------------------------------------------------

    def test_a_real_comment_passes(self):
        self.assertEqual(adf.problems(adf.document(NothingIsLost.REAL)), [])

    def test_the_bug_that_caused_the_400_is_caught(self):
        """A hand-built document, so this keeps failing even if the parser
        stops producing it. The checker is the backstop, not the parser."""
        doc = {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [
                {"type": "text", "text": "x", "marks": [
                    {"type": "em"}, {"type": "code"}]}]}]}
        found = adf.problems(doc)
        self.assertTrue(found)
        self.assertIn("code mark", found[0])
        self.assertIn("em", found[0])

    def test_an_empty_text_node_is_caught(self):
        doc = {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": ""}]}]}
        self.assertTrue(adf.problems(doc))

    def test_a_heading_inside_a_blockquote_is_caught(self):
        doc = {"type": "doc", "version": 1, "content": [
            {"type": "blockquote", "content": [
                {"type": "heading", "attrs": {"level": 2},
                 "content": [{"type": "text", "text": "no"}]}]}]}
        self.assertTrue(adf.problems(doc))

    def test_a_list_item_that_does_not_start_with_a_paragraph_is_caught(self):
        doc = {"type": "doc", "version": 1, "content": [
            {"type": "bulletList", "content": [
                {"type": "listItem", "content": [
                    {"type": "codeBlock",
                     "content": [{"type": "text", "text": "x"}]}]}]}]}
        self.assertTrue(adf.problems(doc))

    def test_a_relative_link_is_caught(self):
        doc = {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [
                {"type": "text", "text": "x", "marks": [
                    {"type": "link", "attrs": {"href": "/browse/PROD-1"}}]}]}]}
        self.assertTrue(adf.problems(doc))

    def test_rubbish_is_reported_rather_than_raising(self):
        for doc in (None, {}, {"type": "doc"}, {"type": "paragraph"}):
            self.assertTrue(adf.problems(doc), repr(doc))


if __name__ == "__main__":
    unittest.main(verbosity=2)
