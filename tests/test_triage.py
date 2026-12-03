"""
Checks for the triage parser.

Fixtures are written here rather than pointed at a real run, because real runs
get archived, compressed and eventually fetched again with different content.
A test that only passes while a particular folder exists on one Mac is not a
test. The shapes below were copied from genuine proto-0028 and cherry logs.

Run:  python3 tests/test_triage.py
"""

import gzip
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import triage           # noqa: E402


def line(ts, proc, level, module, message, host="proto-0028-3725-007",
         version="4.20.12", commit="e3c0ce2", pid=1132):
    return (f"2026-12-03T{ts}-05:00 {host} {proc}-{version}-{commit}[{pid}]: "
            f"[{level:<5}] <{module}> {message}\n")


class Fixture:
    """A run folder that cleans up after itself."""

    def __init__(self, files):
        self.dir = tempfile.mkdtemp(prefix="triage-test-")
        for name, body in files.items():
            path = os.path.join(self.dir, name)
            if name.endswith(".gz"):
                with gzip.open(path, "wt") as handle:
                    handle.write(body)
            else:
                with open(path, "w") as handle:
                    handle.write(body)

    def __enter__(self):
        return self.dir

    def __exit__(self, *_):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)


OVERFLOW = "socket_client: channel queue overflow"
PROBLINK = "vital_host_shared::unix::problink_over_fd:302"


class TestLineParsing(unittest.TestCase):

    def test_reads_version_commit_and_source(self):
        body = line("09:41:54.894142", "conductor", "WARN", PROBLINK, OVERFLOW)
        with Fixture({"conductor.txt": body}) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.lines, 1)
        self.assertEqual(pack.unparsed, 0)
        self.assertEqual(pack.host, "proto-0028-3725-007")
        build = pack.builds["conductor"]
        self.assertEqual(build.version, "4.20.12")
        self.assertEqual(build.commit, "e3c0ce2")
        self.assertEqual(pack.commit(), "e3c0ce2")

    def test_keeps_the_hardware_variant(self):
        """ch-driver-beta1 is a drawer personality, not part of the name."""
        body = (line("09:41:50.247727", "ch-driver-beta1", "WARN", PROBLINK, OVERFLOW)
                + line("09:41:48.970782", "ht-driver-spinnaker", "WARN", PROBLINK, OVERFLOW))
        with Fixture({"drivers.txt": body}) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.variants(),
                         {"ch-driver": "beta1", "ht-driver": "spinnaker"})
        self.assertIn("ch-driver-beta1", pack.builds)

    def test_module_and_line_are_split(self):
        body = line("09:41:54.894142", "conductor", "WARN", PROBLINK, OVERFLOW)
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        hit = pack.hits["channel_queue_overflow"]
        self.assertEqual(list(hit.sources), [PROBLINK])

    def test_continuation_lines_are_not_counted_as_events(self):
        body = (line("09:41:54.894142", "conductor", "DEBUG", "x::y:1", "start {")
                + "    nested payload line with no timestamp\n"
                + "}\n")
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.lines, 3)
        self.assertEqual(pack.unparsed, 2)

    def test_reads_gzipped_runs(self):
        body = line("09:41:54.894142", "conductor", "WARN", PROBLINK, OVERFLOW)
        with Fixture({"conductor.txt.gz": body}) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.lines, 1)
        self.assertEqual(pack.hits["channel_queue_overflow"].count, 1)


class TestVariants(unittest.TestCase):
    """`conductor-research` is on most conductor logs. It is a build name, and
    reporting it as a hardware difference would invent one that is not there."""

    def test_driver_variants_are_hardware_and_conductor_is_not(self):
        body = (line("09:41:00.000000", "ch-driver-beta1", "INFO ", "a::b:1", "x")
                + line("09:41:01.000000", "ht-driver-spinnaker", "INFO ", "a::b:1", "x")
                + line("09:41:02.000000", "conductor-research", "INFO ", "a::b:1", "x"))
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.hardware_variants(),
                         {"ch-driver": "beta1", "ht-driver": "spinnaker"})
        self.assertEqual(pack.build_flavours(), {"conductor": "research"})
        md = pack.to_markdown()
        self.assertIn("Driver hardware variants", md)
        self.assertIn("not a hardware difference", md)

    def test_two_ht_personalities_are_distinguishable(self):
        """ht-driver-cx3 and ht-driver-spinnaker are not the same instrument."""
        a = Fixture({"c.txt": line("09:41:00.000000", "ht-driver-cx3",
                                   "INFO ", "a::b:1", "x")})
        b = Fixture({"c.txt": line("09:41:00.000000", "ht-driver-spinnaker",
                                   "INFO ", "a::b:1", "x")})
        with a as run_a, b as run_b:
            self.assertNotEqual(triage.triage(run_a).hardware_variants(),
                                triage.triage(run_b).hardware_variants())


class TestOlderBuilds(unittest.TestCase):
    """Pre-4.13 logs: lower-case padded level, no <module:line> at all."""

    def test_old_format_parses_and_says_it_has_no_source(self):
        body = ("2026-08-05T13:49:16.691283-04:00 vital-rpi5-tbn "
                "conductor-research-4.12.3-565a600[7139]: [debug   ] "
                "fixture.subsystem_comm_wait []\n"
                "2026-08-05T13:49:17.691283-04:00 vital-rpi5-tbn "
                "conductor-research-4.12.3-565a600[7139]: [error   ] "
                "cc.run_single_subsystem_request_fault ExecutionError\n")
        with Fixture({"conductor.txt": body}) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.unparsed, 0)
        self.assertEqual(pack.builds["conductor-research"].version, "4.12.3")
        self.assertEqual(pack.first_error.level, "ERROR")
        self.assertEqual(pack.first_error.where(), "")
        self.assertTrue(any("no source locations" in n for n in pack.notes))


class TestJournald(unittest.TestCase):

    def test_no_entries_is_an_empty_log_not_an_unreadable_line(self):
        """16 bytes of `-- No entries --` passes a size check and holds nothing."""
        with Fixture({"conductor.txt": "-- No entries --\n",
                      "cc.txt": "-- No entries --\n"}) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.unparsed, 0)
        self.assertEqual(len(pack.empty), 2)
        self.assertTrue(any("Every log in this run is empty" in n
                            for n in pack.notes))


class TestCounting(unittest.TestCase):

    def test_counts_and_span(self):
        body = "".join(
            line(f"09:4{m}:00.000000", "conductor", "WARN", PROBLINK, OVERFLOW)
            for m in range(1, 6))
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        hit = pack.hits["channel_queue_overflow"]
        self.assertEqual(hit.count, 5)
        self.assertEqual(hit.span_seconds(), 240.0)
        self.assertAlmostEqual(hit.rate_per_minute(), 1.25)

    def test_a_warning_from_two_drivers_is_credited_to_both(self):
        """The bug this pins: the group was labelled with whichever component
        logged it first, so 13 ht + 7 ch read as 'ch-driver 20'."""
        body = ("".join(line(f"09:41:{s:02d}.000000", "ht-driver-spinnaker",
                             "WARN", PROBLINK, "serial_client: channel queue overflow")
                        for s in range(13))
                + "".join(line(f"09:42:{s:02d}.000000", "ch-driver-beta1",
                               "WARN", PROBLINK, "serial_client: channel queue overflow")
                          for s in range(7)))
        with Fixture({"d.txt": body}) as run:
            pack = triage.triage(run)
        message, count = pack.dominant()[0]
        self.assertEqual(count, 20)
        self.assertEqual(pack.who(message), "ht-driver 13, ch-driver 7")
        self.assertEqual(pack.hits["channel_queue_overflow"].components,
                         {"ht-driver": 13, "ch-driver": 7})

    def test_numbers_are_blanked_so_repeats_group(self):
        body = "".join(
            line(f"09:41:{s:02d}.000000", "conductor", "ERROR",
                 "tower_http::trace::on_failure:93",
                 f"response failed {{ classification=Status code: 500; latency={s}.3 ms }}")
            for s in range(10))
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        errors = pack.distinct_errors()
        self.assertEqual(len(errors), 1, "ten latencies should be one message")
        self.assertEqual(errors[0][1], 10)


class TestFailureShape(unittest.TestCase):

    def build_run(self):
        return {
            "conductor.txt": (
                line("09:44:26.206438", "conductor", "ERROR",
                     "conductor::subsystem:495",
                     "run single subsystem request fault { error=GantryError(x) }")
                + line("09:44:29.100000", "conductor", "ERROR",
                       "conductor::workflow::self_recovery::toplevel:448",
                       "recovery failed { e=ExecutionError(SelfRecoveryNoProgress(())) }")),
            "ch.txt": line("09:44:20.000000", "ch-driver-beta1", "ERROR",
                           "vital_host_shared::diagnostics:90",
                           "router:fw_diag: firmware.ch.gantry.controller."
                           "continuous_m2_encoder_error_over_limit"),
        }

    def test_first_error_is_the_earliest_across_every_log(self):
        """A driver usually fails a beat before the conductor notices, so the
        first error must not simply be the conductor's first."""
        with Fixture(self.build_run()) as run:
            pack = triage.triage(run)
        self.assertEqual(pack.first_error.component, "ch-driver")
        self.assertEqual(pack.first_error.source, "ch.txt")

    def test_cascade_is_measured_from_the_first_error(self):
        with Fixture(self.build_run()) as run:
            pack = triage.triage(run)
        cascade = pack.cascade()
        self.assertEqual([c["after_seconds"] for c in cascade], [6.206, 9.1])

    def test_unknown_errors_are_reported_not_dropped(self):
        body = line("09:44:26.000000", "conductor", "ERROR", "conductor::mystery:1",
                    "something nobody has written a signature for")
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        unmatched = pack.unmatched_errors()
        self.assertEqual(len(unmatched), 1)
        self.assertIn("nobody has written a signature", unmatched[0]["message"])


class TestHonesty(unittest.TestCase):
    """The pack has to say what it could not establish."""

    def test_mixed_builds_are_called_out_and_block_the_commit(self):
        body = (line("09:41:00.000000", "conductor", "INFO ", "a::b:1", "x",
                     version="4.20.12", commit="e3c0ce2")
                + line("09:41:01.000000", "cc-driver", "INFO ", "a::b:1", "x",
                       version="4.17.3", commit="bd3fe9e"))
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        self.assertFalse(len(pack.versions()) == 1)
        self.assertEqual(pack.commit(), "", "no single commit to read source at")
        self.assertTrue(any("different builds" in n for n in pack.notes))
        self.assertIn("different builds", pack.to_markdown())

    def test_no_error_is_stated_rather_than_implied_clean(self):
        body = line("09:41:00.000000", "conductor", "INFO ", "a::b:1", "all good")
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
        self.assertIsNone(pack.first_error)
        self.assertTrue(any("No ERROR-level line" in n for n in pack.notes))

    def test_empty_log_is_reported(self):
        with Fixture({"conductor.txt": "", "cc.txt":
                      line("09:41:00.000000", "cc-driver", "INFO ", "a::b:1", "x")}) as run:
            pack = triage.triage(run)
        self.assertIn("conductor.txt", pack.empty)
        self.assertTrue(any("came back empty" in n for n in pack.notes))

    def test_missing_folder_does_not_crash(self):
        pack = triage.triage("/nonexistent/run/folder")
        self.assertEqual(pack.lines, 0)
        self.assertTrue(pack.notes)

    def test_folder_with_no_logs_does_not_crash(self):
        with Fixture({}) as run:
            pack = triage.triage(run)
        self.assertTrue(any("no log files" in n for n in pack.notes))


class TestRendering(unittest.TestCase):

    def test_markdown_holds_the_evidence_and_stays_small(self):
        body = "".join(
            line(f"09:4{m}:00.000000", "conductor", "WARN", PROBLINK, OVERFLOW)
            for m in range(1, 9))
        with Fixture({"c.txt": body}) as run:
            pack = triage.triage(run)
            md = pack.to_markdown()
        self.assertIn("channel queue overflow", md)
        self.assertIn("Not established here", md)
        self.assertIn("4.20.12-e3c0ce2", md)
        self.assertLess(len(md), 8000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
