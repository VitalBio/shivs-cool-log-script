"""
Checks for "did this log come back with anything in it".

The bug these pin: the test used to be `size == 0`. journald writes
`-- No entries --` when the window held nothing, which is sixteen bytes of
healthy-looking file, so a fetch where every service logged nothing reported
as a clean run. 68 files across 32 runs on the first Mac this was checked on.

Run:  python3 tests/test_empty_logs.py
"""

import gzip
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import archive           # noqa: E402

REAL = (b"2026-12-03T09:41:48.526840-05:00 proto-0028-3725-007 "
        b"conductor-4.20.12-e3c0ce2[1132]: [INFO ] <conductor::http:117> "
        b"auth refresh session\n")


class EmptyCheck(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="empty-test-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, body, compressed=False):
        path = os.path.join(self.dir, f"log{len(os.listdir(self.dir))}.txt")
        if compressed:
            path += archive.SUFFIX
            with gzip.open(path, "wb") as fh:
                fh.write(body)
        else:
            with open(path, "wb") as fh:
                fh.write(body)
        return path

    def both(self, body):
        """Every case has to behave the same compressed and not."""
        return self.write(body), self.write(body, compressed=True)

    # -- holds nothing ------------------------------------------------------

    def test_zero_bytes(self):
        for path in self.both(b""):
            self.assertTrue(archive.holds_nothing(path), path)

    def test_no_entries_is_empty_despite_having_a_size(self):
        for path in self.both(b"-- No entries --\n"):
            self.assertGreater(os.path.getsize(path), 0)
            self.assertTrue(archive.holds_nothing(path), path)

    def test_no_entries_without_trailing_newline(self):
        for path in self.both(b"-- No entries --"):
            self.assertTrue(archive.holds_nothing(path), path)

    def test_only_journald_markers(self):
        body = b"-- Logs begin at Tue 2026-12-02 09:00:00 EST. --\n-- Reboot --\n"
        for path in self.both(body):
            self.assertTrue(archive.holds_nothing(path), path)

    def test_only_blank_lines(self):
        for path in self.both(b"\n\n\n"):
            self.assertTrue(archive.holds_nothing(path), path)

    # -- holds something ----------------------------------------------------

    def test_one_real_line_is_not_empty(self):
        for path in self.both(REAL):
            self.assertFalse(archive.holds_nothing(path), path)

    def test_marker_followed_by_real_content_is_not_empty(self):
        """A `Logs begin at` header above real lines must not read as empty."""
        for path in self.both(b"-- Logs begin at Tue. --\n" + REAL):
            self.assertFalse(archive.holds_nothing(path), path)

    def test_large_file_is_not_empty(self):
        for path in self.both(REAL * 500):
            self.assertFalse(archive.holds_nothing(path), path)

    def test_a_long_file_is_never_read_whole_to_answer(self):
        """Cheap enough to run over every file in History."""
        path = self.write(REAL * 200_000)          # ~27 MB
        import time
        start = time.monotonic()
        self.assertFalse(archive.holds_nothing(path))
        self.assertLess(time.monotonic() - start, 0.05)

    def test_missing_file_does_not_raise(self):
        self.assertTrue(archive.holds_nothing(os.path.join(self.dir, "gone.txt")))


class RunLevel(unittest.TestCase):
    """What History and the fetch result actually say."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="empty-run-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_with(self, bodies):
        from data import history
        for name, body in bodies.items():
            with open(os.path.join(self.dir, name), "wb") as fh:
                fh.write(body)
        run = history.Run({"run_dir": "x", "host": "cherry"})
        run._files = sorted(os.path.join(self.dir, n) for n in bodies)
        return run

    def test_every_service_silent_is_reported(self):
        run = self.run_with({f"{n}.txt": b"-- No entries --\n"
                             for n in ("cc", "ch", "ht", "ia", "conductor")})
        self.assertEqual(len(run.empty_files()), 5)
        self.assertEqual(len(run.empty_files()), len(run.files()),
                         "this is the 'every file came back empty' message")

    def test_one_service_silent_is_reported(self):
        bodies = {f"{n}.txt": REAL for n in ("cc", "ch", "ht", "conductor")}
        bodies["ia.txt"] = b"-- No entries --\n"
        run = self.run_with(bodies)
        self.assertEqual([os.path.basename(f) for f in run.empty_files()],
                         ["ia.txt"])

    def test_a_healthy_run_reports_nothing(self):
        run = self.run_with({f"{n}.txt": REAL * 10
                             for n in ("cc", "ch", "ht", "ia", "conductor")})
        self.assertEqual(run.empty_files(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
