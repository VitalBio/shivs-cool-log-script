"""
Checks for how the report is set on screen.

Markdown is the export format; it is not what anybody should have to read in
the app. These pin the few decisions that stop it looking like a text file.

Run:  python3 tests/test_report.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ui import report           # noqa: E402


class Typography(unittest.TestCase):

    def test_the_finding_is_set_apart_from_the_body(self):
        html = report.document("**Root cause: the gantry lost position (HW). "
                               "It stopped the run.**\n\n- a detail")
        self.assertIn('class="lede"', html)

    def test_a_long_finding_splits_after_its_first_sentence(self):
        """The headline earns the size; the explanation after it reads better
        at body size than shouted in 16px for five lines."""
        html = report.document(
            "**Root cause: gantry M2 encoder over limit (HW). The measured "
            "position fell behind the commanded one, so the controller "
            "disabled the drive and the order failed.**")
        self.assertIn('class="lede"', html)
        self.assertIn('class="lede-rest"', html)
        self.assertIn("encoder over limit", html.split("lede-rest")[0])

    def test_a_version_number_is_not_the_end_of_a_sentence(self):
        html = report.document("**Root cause: wrong build on 4.20.12 (SW). "
                               "It shipped with the old limits.**")
        self.assertIn("4.20.12", html.split("lede-rest")[0])

    def test_a_short_finding_is_left_whole(self):
        html = report.document("**Root cause: disc sensor (HW).**")
        self.assertNotIn("lede-rest", html)

    def test_log_strings_are_the_only_monospace(self):
        html = report.document("The first error was `write after close`.")
        self.assertIn("<code>write after close</code>", html)
        self.assertNotIn("<code>The first error", html)

    def test_a_rule_draws_nothing(self):
        """Qt gives a table row a minimum height from the font, so the
        hairline came out as a thick grey band. The headings separate the
        sections; the rule stays in the markdown for export."""
        self.assertNotIn("bgcolor", report.document("a\n\n---\n\nb"))

    def test_headings_collapse_to_two_sizes(self):
        html = report.document("# One\n\n## Two\n\n### Three\n\n#### Four")
        self.assertEqual(html.count('class="h1"'), 2)
        self.assertEqual(html.count('class="h2"'), 2)

    def test_the_caveat_lines_are_set_small_and_muted(self):
        html = report.document("Written by Claude in 24s, costing $0.17.")
        self.assertIn('class="note"', html)


class Safety(unittest.TestCase):

    def test_angle_brackets_in_a_log_line_cannot_become_markup(self):
        html = report.document("Saw `<script>alert(1)</script>` in the log.")
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)

    def test_rubbish_does_not_raise(self):
        for text in (None, "", "   ", "```", "- ", "**", "#"):
            self.assertIn("<body>", report.document(text))

    def test_the_font_resolves_without_a_running_app(self):
        """Asking Qt for the system font before QApplication exists is a
        question of import order, which is not a thing to rely on."""
        self.assertTrue(report.sans())
        self.assertIn("font-family", report.style())


if __name__ == "__main__":
    unittest.main(verbosity=2)
