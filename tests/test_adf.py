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


if __name__ == "__main__":
    unittest.main(verbosity=2)
