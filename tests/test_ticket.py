"""
Checks for reading a Jira ticket and holding it against the logs.

No network: every fixture here is the shape the real API returned, including
the two things that surprised us. Jira's field schema calls Test Environment a
string and then hands back Atlantis Document Format, so anything that assumes
`.strip()` works raises AttributeError on live data. And the field has no
format at all -- the spellings below were counted across 100 real tickets, not
imagined.

Run:  python3 tests/test_ticket.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import ticket as T          # noqa: E402


def adf(*lines):
    """The shape Jira actually returns for a multi-line text field."""
    return {"type": "doc", "version": 1,
            "content": [{"type": "paragraph",
                         "content": [{"type": "text", "text": line}]}
                        for line in lines]}


class FakePack:
    """Just the two things cross_check reads off an evidence pack."""

    def __init__(self, host="", versions=None):
        self.host = host
        self._versions = versions if versions is not None else {}

    def versions(self):
        return self._versions


ONE_BUILD = {("4.20.12", "e3c0ce2"): ["conductor"]}


# ---------------------------------------------------------------------------


class Flattening(unittest.TestCase):

    def test_adf_becomes_lines(self):
        self.assertEqual(T.adf_text(adf("Instrument: PROTO-0028",
                                        "Device-SW: v4.20.12")),
                         "Instrument: PROTO-0028\nDevice-SW: v4.20.12")

    def test_a_plain_string_passes_through(self):
        """Some fields really are strings. Both have to work."""
        self.assertEqual(T.adf_text("Instrument: Cherry"), "Instrument: Cherry")

    def test_empty_and_none_are_empty(self):
        for value in (None, "", {}, {"type": "doc", "content": []}):
            self.assertEqual(T.adf_text(value), "")

    def test_nested_marks_and_hard_breaks(self):
        doc = {"type": "doc", "content": [
            {"type": "paragraph", "content": [
                {"type": "text", "text": "SW: ", "marks": [{"type": "strong"}]},
                {"type": "text", "text": "4.20.11"},
                {"type": "hardBreak"},
                {"type": "text", "text": "Script: /qa/run.hs"}]}]}
        self.assertEqual(T.adf_text(doc), "SW: 4.20.11\nScript: /qa/run.hs")

    def test_links_and_mentions_keep_their_text(self):
        doc = {"type": "doc", "content": [{"type": "paragraph", "content": [
            {"type": "mention", "attrs": {"text": "@someone"}},
            {"type": "text", "text": " saw it on "},
            {"type": "inlineCard", "attrs": {"url": "http://jetson-21:8008/x"}}]}]}
        got = T.adf_text(doc)
        self.assertIn("@someone", got)
        self.assertIn("jetson-21", got)


class TheEnvironmentField(unittest.TestCase):
    """The spellings are real; the counts are from 100 tickets."""

    def test_the_common_shape(self):
        env = T.parse_env(adf("Instrument: PROTO-0028",
                              "Device-SW: v4.20.12",
                              "Jetson-21: Atlantis Staging v20261202043001",
                              "Script: /qa/serializable-QAEndToEnd.hs"))
        self.assertEqual(env.instrument, "proto-0028")
        self.assertEqual(env.version, "4.20.12")
        self.assertEqual(env.jetson, "jetson-21")
        self.assertTrue(env.script.endswith("QAEndToEnd.hs"))

    def test_v_prefix_is_not_part_of_the_version(self):
        """The first sweep here undercounted versions 90 -> 42 by using
        `\\b\\d+\\.` , which cannot match the 4 in v4.20.12."""
        self.assertEqual(T.parse_env("Device-SW: v4.20.12").version, "4.20.12")

    def test_version_and_commit_together(self):
        env = T.parse_env(adf("Test System: Proto-0027", "SW: 4.20.11-191fe0d"))
        self.assertEqual(env.instrument, "proto-0027")
        self.assertEqual((env.version, env.commit), ("4.20.11", "191fe0d"))

    def test_every_spelling_of_the_software_field(self):
        for label in ("Device-SW", "Device SW", "SW", "SW version",
                      "Software", "Software Version", "SW/FW", "Coder"):
            env = T.parse_env(f"{label}: v4.20.6")
            self.assertEqual(env.version, "4.20.6", label)

    def test_every_spelling_of_the_instrument_field(self):
        for label in ("Instrument", "Test System", "Insturment"):
            env = T.parse_env(f"{label}: PROTO-0028")
            self.assertEqual(env.instrument, "proto-0028", label)

    def test_misspelled_environment_still_lands(self):
        for label in ("Environment", "Enviornment", "Enivornment"):
            env = T.parse_env(f"{label}: Atlantis Manufacturing (v2.15.0)")
            self.assertTrue(env.atlantis, label)

    def test_the_jetson_is_not_the_instrument(self):
        for text in ("Instrument: PROTO-0028 + Jetson-21",
                     "Instrument: PROTO-0028 / Jetson-21"):
            env = T.parse_env(text)
            self.assertEqual(env.instrument, "proto-0028", text)
            self.assertEqual(env.jetson, "jetson-21", text)

    def test_a_jetson_build_number_is_not_the_software_version(self):
        """`Atlantis Staging v20261202043001` sits on the line below the real
        version in most tickets. Reading it would be confidently wrong."""
        env = T.parse_env(adf("Instrument: PROTO-0028",
                              "Jetson-21: Atlantis Staging v20261202043001 "
                              "(staging-a660ff05d7c364f6d127c726f02cf93f784d6afd)"))
        self.assertEqual(env.version, "")

    def test_prose_with_no_labels_at_all(self):
        """Five of the hundred look like this."""
        env = T.parse_env("OrbStack NixOS VM (aarch64), develop at e148c63a4e, "
                          "conductor 4.21.0 built with localdev,mock_edge.")
        self.assertEqual(env.version, "4.21.0")
        self.assertEqual(env.instrument, "")

    def test_a_bare_link_yields_nothing_and_says_so(self):
        env = T.parse_env("https://vitalslack.slack.com/archives/C0B9/p1793304")
        self.assertFalse(env.known())

    def test_unrecognised_labels_are_kept_verbatim(self):
        env = T.parse_env(adf("Instrument: PROTO-0028", "AT2 git hash: abc123"))
        self.assertEqual(env.instrument, "proto-0028")
        self.assertTrue(any("AT2 git hash" in line for line in env.unread))

    def test_nothing_is_invented_from_an_empty_field(self):
        env = T.parse_env(None)
        self.assertFalse(env.known())
        self.assertEqual((env.version, env.instrument), ("", ""))


class TicketAgainstLogs(unittest.TestCase):

    def make(self, env_text="", reproducible="Yes"):
        tk = T.Ticket("PROD-1")
        tk.env = T.parse_env(env_text)
        tk.reproducible = reproducible
        return tk

    def topic(self, notes, name):
        return next(n for n in notes if n.topic == name)

    def test_agreement_is_reported_as_agreement(self):
        tk = self.make("Instrument: PROTO-0028\nDevice-SW: v4.20.12")
        notes = T.cross_check(tk, FakePack("proto-0028-3725-007", ONE_BUILD))
        self.assertTrue(self.topic(notes, "build").agrees)
        self.assertTrue(self.topic(notes, "instrument").agrees)

    def test_a_different_version_is_called_out_loudly(self):
        tk = self.make("Device-SW: v4.18.9")
        note = self.topic(T.cross_check(tk, FakePack("x", ONE_BUILD)), "build")
        self.assertFalse(note.agrees)
        self.assertIn("4.18.9", note.text)
        self.assertIn("4.20.12", note.text)

    def test_same_version_different_commit_is_still_a_difference(self):
        tk = self.make("SW: 4.20.12-aaaaaaa")
        note = self.topic(T.cross_check(tk, FakePack("x", ONE_BUILD)), "build")
        self.assertFalse(note.agrees)
        self.assertIn("different build", note.text)

    def test_a_matching_commit_prefix_is_not_a_difference(self):
        tk = self.make("SW: 4.20.12-e3c0ce2a1b2")
        self.assertTrue(self.topic(T.cross_check(tk, FakePack("x", ONE_BUILD)),
                                   "build").agrees)

    def test_silence_is_not_agreement(self):
        """The important half: nothing to compare must never read as a tick."""
        tk = self.make("Instrument: PROTO-0028")
        note = self.topic(T.cross_check(tk, FakePack("proto-0028", ONE_BUILD)),
                          "build")
        self.assertIsNone(note.agrees)
        self.assertIn("does not say", note.text)

    def test_components_on_different_builds_cannot_be_checked(self):
        pack = FakePack("proto-0028", {("4.20.12", "e3c0ce2"): ["conductor"],
                                       ("4.20.11", "191fe0d"): ["ch-driver"]})
        note = self.topic(T.cross_check(self.make("SW: 4.20.12"), pack), "build")
        self.assertIsNone(note.agrees)
        self.assertIn("different builds", note.text)

    def test_a_different_instrument_is_called_out(self):
        tk = self.make("Instrument: PROTO-0022\nSW: 4.20.12")
        note = self.topic(T.cross_check(tk, FakePack("proto-0028-3725-007",
                                                     ONE_BUILD)), "instrument")
        self.assertFalse(note.agrees)

    def test_blank_reproducible_turns_into_a_question(self):
        tk = self.make("SW: 4.20.12", reproducible="")
        self.assertIn("does not say",
                      self.topic(T.cross_check(tk, FakePack("x", ONE_BUILD)),
                                 "reproducible").text)
        asks = dict((key, options) for key, _, options in tk.asks())
        self.assertIn("reproducible", asks)
        self.assertIn("Intermittent", asks["reproducible"])

    def test_hostname_prefix_matches_in_both_directions(self):
        self.assertTrue(T._same_host("proto-0028", "proto-0028-3725-007"))
        self.assertTrue(T._same_host("proto-0028-3725-007", "proto-0028"))
        self.assertFalse(T._same_host("proto-0028", "proto-0022"))
        self.assertFalse(T._same_host("", "proto-0028"))


class Rendering(unittest.TestCase):

    def test_the_section_says_it_is_reported_not_measured(self):
        tk = T.Ticket("PROD-1")
        tk.summary = "Dropoff failed"
        tk.env = T.parse_env("Instrument: PROTO-0028\nDevice-SW: v4.20.12")
        md = T.to_markdown(tk, FakePack("proto-0028-3725-007", ONE_BUILD))
        self.assertIn("reported, not measured", md)
        self.assertIn("PROD-1", md)
        self.assertIn("4.20.12", md)

    def test_it_renders_without_a_pack(self):
        tk = T.Ticket("PROD-1")
        tk.env = T.parse_env("Instrument: Cherry")
        md = T.to_markdown(tk)
        self.assertIn("cherry", md.lower())
        self.assertNotIn("Ticket against logs", md)


class Keys(unittest.TestCase):
    """However the key arrives, it is the same ticket."""

    def test_the_string_history_actually_produced(self):
        """The bug. The uploader recorded the normalised key and the app
        recorded what was typed, so one attach was on file twice; History
        joined them with a comma and handed that to fetch()."""
        both = "V1P-6049, https://vitalbio.atlassian.net/browse/V1P-6049"
        self.assertEqual(T.keys_from(both), ["V1P-6049"])
        self.assertEqual(T.key_from(both), "V1P-6049")

    def test_links_in_every_shape_the_uploader_accepts(self):
        for text in (
                "V1P-6049",
                "  v1p-6049  ",
                "https://vitalbio.atlassian.net/browse/V1P-6049",
                "https://vitalbio.atlassian.net/browse/V1P-6049?atlOrigin=eyJwIjo",
                "https://vitalbio.atlassian.net/browse/V1P-6049#comment-1",
                "see https://vitalbio.atlassian.net/browse/V1P-6049 for more"):
            self.assertEqual(T.key_from(text), "V1P-6049", text)

    def test_a_board_link_carries_its_key_in_the_query(self):
        """No /browse/ segment at all, so the parameter is checked first."""
        self.assertEqual(T.key_from(
            "https://vitalbio.atlassian.net/jira/software/projects/V1P/"
            "boards/12?selectedIssue=V1P-6049"), "V1P-6049")

    def test_two_real_tickets_stay_two(self):
        self.assertEqual(T.keys_from("PROD-8990, V1P-6049"),
                         ["PROD-8990", "V1P-6049"])

    def test_nothing_ticket_like_yields_nothing(self):
        for text in ("", "   ", "nonsense", "a run folder", None):
            self.assertEqual(T.keys_from(text), [], repr(text))

    def test_a_run_folder_name_is_not_mistaken_for_a_key(self):
        self.assertEqual(
            T.keys_from("LOGS_12_03_26/proto-0028/12-03-26T09-46-46"), [])

    def test_fetch_accepts_a_link(self):
        """It should not be refused before the request is even made."""
        self.assertEqual(
            T.key_from("https://vitalbio.atlassian.net/browse/V1P-6049"),
            "V1P-6049")

    def test_junk_is_refused_before_any_request_is_made(self):
        for bad in ("", "   ", "not a key", "1234", "PROD", "PROD-", "../etc"):
            got, detail = T.fetch(bad)
            self.assertIsNone(got, bad)
            self.assertTrue(detail, bad)

    def test_good_keys_pass_the_shape_check(self):
        for good in ("PROD-8990", "V1P-1", "prod-123"):
            self.assertTrue(T.KEY_RE.match(good.strip().upper()), good)


if __name__ == "__main__":
    unittest.main(verbosity=2)
