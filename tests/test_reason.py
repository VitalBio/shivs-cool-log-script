"""
Checks for the reasoning step, and mostly for the check on its output.

No model is called here: every answer below is a fixture. The interesting
tests are the ones that pin bugs this check had, because each of them made it
*quieter* rather than noisier, and a verifier that silently stops firing is
worse than no verifier -- it reads as a clean bill of health.

Run:  python3 tests/test_reason.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import reason           # noqa: E402

EVIDENCE = """\
# Run 12-03-26T09-46-46

- Instrument: `proto-0028-3725-007`
- Parsed: 27,310 lines across 5 logs

## Build

All components on **4.20.12-e3c0ce2**.

## First error

`09:44:26` **conductor** at `conductor::subsystem:495` — `host/conductor/src/subsystem/mod.rs:495`

```
run single subsystem request fault { error=GantryError(GantryExecutionError) }
```

| +s | Component | Raised at | Message |
|---|---|---|---|
| 0.041 | conductor | `conductor::csv:413` — `host/conductor/src/csv.rs:413` | write after close |
| 0.407 | ch-driver | `vital_host_shared::diagnostics:90` | gantry.controller.disabling |

## Loudest warnings

| 62 | conductor | `vital_host_shared::unix::problink_over_fd:302` | channel queue overflow |
"""


class Fabrication(unittest.TestCase):
    """The error that matters: a quoted string that was never in the logs."""

    def test_an_invented_error_string_is_caught(self):
        problems = reason.verify("- The driver reported `I2cWriteError(Nack)`.",
                                 EVIDENCE)
        self.assertEqual(len(problems), 1)
        self.assertIn("not in the evidence", problems[0].kind)

    def test_a_real_quotation_passes(self):
        self.assertEqual(reason.verify("- First error `run single subsystem "
                                       "request fault`.", EVIDENCE), [])

    def test_a_fabricated_timestamp_is_caught(self):
        self.assertTrue(reason.verify("- It failed at `03:17:02`.", EVIDENCE))

    def test_a_citation_with_the_wrong_line_is_caught(self):
        """The path exists, the line does not. An earlier version fell back to
        matching the path alone, which waved `mod.rs:999` straight through --
        the exact fabrication this check is for."""
        self.assertTrue(reason.verify(
            "- Raised at `host/conductor/src/subsystem/mod.rs:999`.", EVIDENCE))

    def test_the_right_line_passes(self):
        self.assertEqual(reason.verify(
            "- Raised at `host/conductor/src/subsystem/mod.rs:495`.",
            EVIDENCE), [])


class Denial(unittest.TestCase):
    """Absence is a claim too, and it is claimed constantly."""

    def test_denying_something_absent_is_correct_and_silent(self):
        self.assertEqual(reason.verify(
            "- There is no `BufferError(Overflow)` in this run.", EVIDENCE), [])

    def test_denying_something_present_is_caught(self):
        """No reader would spot this by eye: it looks like diligence."""
        problems = reason.verify(
            "- There is no `channel queue overflow` in this window.", EVIDENCE)
        self.assertEqual(len(problems), 1)
        self.assertIn("claimed absent", problems[0].kind)

    def test_a_denial_covers_the_whole_list_it_introduces(self):
        self.assertEqual(reason.verify(
            "- The pack has no `problink fault`, `SubsystemUnrecoverableError` "
            "or `BufferError(Overflow)`.", EVIDENCE), [])

    def test_a_real_string_hidden_in_a_denial_list_is_still_caught(self):
        problems = reason.verify(
            "- The pack has no `problink fault`, `channel queue overflow` or "
            "`BufferError(Overflow)`.", EVIDENCE)
        self.assertEqual([p.quote for p in problems], ["channel queue overflow"])

    def test_a_negation_in_an_earlier_clause_does_not_reach_across(self):
        """`no unit serial and no comparison with other instruments, and
        `X` was empty` is not a denial of X. Treating it as one was a false
        alarm, and false alarms are how a check gets ignored."""
        self.assertEqual(reason.verify(
            "- There is no unit serial and no comparison with other "
            "instruments, and `channel queue overflow` ran throughout.",
            EVIDENCE), [])


class Tokenising(unittest.TestCase):

    def test_a_short_quote_does_not_derail_the_ones_after_it(self):
        """The bug: a {4,160} length condition inside the pattern meant a
        three-character quote failed to match, the scan resynchronised on its
        closing backtick as an opening one, and whole phrases of prose came
        back as quotations. Four false alarms in one real answer."""
        answer = ("- The same error came from `dwr` 0.350s later, and the "
                  "conductor logged `write after close` after that.")
        self.assertEqual(reason.verify(answer, EVIDENCE), [])

    def test_prose_between_two_quotes_is_never_treated_as_a_quote(self):
        answer = "- `write after close` then nonsense here then `proto-0028-3725-007`"
        self.assertEqual(reason.verify(answer, EVIDENCE), [])

    def test_an_elided_quote_is_checked_at_both_ends(self):
        answer = ("- Saw `run single subsystem request fault { error=GantryError"
                  " ... GantryExecutionError) }`.")
        self.assertEqual(reason.verify(answer, EVIDENCE), [])

    def test_an_elided_quote_with_an_invented_end_is_caught(self):
        answer = ("- Saw `run single subsystem request fault ... "
                  "and then I2cWriteError(Nack) was raised`.")
        self.assertTrue(reason.verify(answer, EVIDENCE))

    def test_class_names_are_not_treated_as_quotations(self):
        self.assertEqual(reason.verify("Root cause: something (`HW`).",
                                       EVIDENCE), [])


class TheCall(unittest.TestCase):
    """analyze() without a model, by standing in for the subprocess."""

    def setUp(self):
        from data import analysis_setup
        self.setup = analysis_setup
        self.real_run = analysis_setup.run_claude
        self.real_path = analysis_setup.claude_path
        analysis_setup.claude_path = lambda: "/fake/claude"

    def tearDown(self):
        self.setup.run_claude = self.real_run
        self.setup.claude_path = self.real_path

    def reply(self, payload, code=0, err=""):
        self.setup.run_claude = lambda *a, **k: (code, payload, err)

    def test_a_good_answer_is_parsed_and_checked(self):
        self.reply('{"result": "**Root cause: gantry (HW). stuck.**\\n\\n- '
                   'Saw `write after close`.", "total_cost_usd": 0.17}')
        verdict = reason.analyze(EVIDENCE)
        self.assertTrue(verdict.ok)
        self.assertEqual(verdict.classification, "HW")
        self.assertAlmostEqual(verdict.cost, 0.17)
        self.assertTrue(verdict.trustworthy())

    def test_a_fabricating_answer_is_not_trustworthy(self):
        self.reply('{"result": "- Saw `I2cWriteError(Nack)`.", '
                   '"total_cost_usd": 0.1}')
        verdict = reason.analyze(EVIDENCE)
        self.assertTrue(verdict.ok)
        self.assertFalse(verdict.trustworthy())
        self.assertIn("not in the evidence", reason.to_markdown(verdict))

    def test_not_determined_is_a_valid_classification(self):
        self.reply('{"result": "**Root cause: unclear (Not determined).**"}')
        self.assertEqual(reason.analyze(EVIDENCE).classification,
                         "Not determined")

    def test_a_class_named_further_down_is_not_the_classification(self):
        """The bug: scanning the whole answer found `(HW)` inside an
        Unverified bullet -- "can't separate a fault on M2 (HW) from motion
        settings (FW)" -- and reported HW for an answer whose own headline
        said Not determined. A class taken from a sentence about what could
        not be decided is worse than none."""
        import json as _json
        self.reply(_json.dumps({"result":
            "**Root cause: Not determined. It leans hardware.**\n\n"
            "- Cannot separate a fault on M2 (HW) from settings (FW)."}))
        self.assertEqual(reason.analyze(EVIDENCE).classification,
                         "Not determined")

    def test_no_class_anywhere_in_the_headline_means_none(self):
        import json as _json
        self.reply(_json.dumps({"result":
            "**Root cause: something odd.**\n\n- (FW) mentioned later."}))
        self.assertEqual(reason.analyze(EVIDENCE).classification, "")

    def test_an_error_from_the_cli_is_reported_not_raised(self):
        self.reply('{"is_error": true, "result": "OAuth session expired"}')
        verdict = reason.analyze(EVIDENCE)
        self.assertFalse(verdict.ok)
        self.assertIn("OAuth", verdict.error)

    def test_rubbish_output_does_not_raise(self):
        for payload in ("", "   ", "not json", "{}", '{"result": ""}'):
            self.reply(payload)
            verdict = reason.analyze(EVIDENCE)
            self.assertFalse(verdict.ok, payload)
            self.assertTrue(verdict.error, payload)

    def test_empty_evidence_is_refused_before_spending_anything(self):
        self.setup.run_claude = lambda *a, **k: self.fail("should not be called")
        self.assertFalse(reason.analyze("   ").ok)

    def test_the_evidence_goes_on_stdin_never_in_the_argument_list(self):
        """A pack carries hostnames, ticket text and whatever symptom someone
        typed. An argv is readable by every process on the machine."""
        seen = {}

        def capture(argv, stdin=None, timeout=300):
            seen["argv"] = argv
            seen["stdin"] = stdin
            return 0, '{"result": "ok"}', ""

        self.setup.run_claude = capture
        reason.analyze(EVIDENCE)
        self.assertEqual(seen["stdin"], EVIDENCE)
        self.assertNotIn(EVIDENCE, " ".join(seen["argv"]))
        self.assertIn("--allowed-tools", seen["argv"])


class Rendering(unittest.TestCase):

    def test_a_failure_says_why_and_claims_nothing(self):
        md = reason.to_markdown(reason.Verdict(error="Claude isn't installed."))
        self.assertIn("Not analyzed", md)
        self.assertNotIn("Root cause", md)

    def test_a_clean_answer_says_what_the_check_does_and_does_not_mean(self):
        verdict = reason.Verdict(ok=True, text="- Saw `write after close`.",
                                 quoted=1, cost=0.17, seconds=25.0)
        md = reason.to_markdown(verdict)
        self.assertIn("does not say the reasoning is right", md)
        self.assertIn("Written by Claude. It is a reading of the evidence", md)

    def test_the_report_carries_no_stopwatch_or_price(self):
        """Both are in the status line under the report. A caveat about how
        much to trust this reads worse with a timing in the middle of it."""
        md = reason.to_markdown(reason.Verdict(
            ok=True, text="- Saw `write after close`.", quoted=1,
            cost=0.17, seconds=25.0))
        self.assertNotIn("$0.17", md)
        self.assertNotIn("25s", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
