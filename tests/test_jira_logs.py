"""
Checks on unpacking what someone else attached to a ticket.

An attachment is a file a stranger uploaded. Jira did not write it, the
person reading the ticket did not write it, and this is the one place in the
app that takes bytes from outside and writes them to disk -- so the tests
that matter here are the hostile ones. An archive entry called
`../../../.gl_jira_token` is a two-line change away from being written, and
nothing about the resulting folder would look wrong afterwards.

Nothing here talks to Jira: the download is stood in for, so the real
unpacking code runs against archives this file builds.

Run:  python3 tests/test_jira_logs.py
"""

import io
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import jira_logs           # noqa: E402


class Unpacking(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="jira-logs-test-")
        self.run = os.path.join(self.tmp, "run")
        os.makedirs(self.run)
        self.outside = os.path.join(self.tmp, "outside.txt")
        with open(self.outside, "w") as handle:
            handle.write("untouched\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def tar_with(self, entries):
        """entries: [(name, body)] or [(name, tarinfo)] for the odd ones."""
        path = os.path.join(self.tmp, "pack.tar.gz")
        with tarfile.open(path, "w:gz") as archive:
            for name, body in entries:
                if isinstance(body, tarfile.TarInfo):
                    archive.addfile(body)
                    continue
                raw = body.encode()
                info = tarfile.TarInfo(name)
                info.size = len(raw)
                archive.addfile(info, io.BytesIO(raw))
        return path

    def zip_with(self, entries):
        path = os.path.join(self.tmp, "pack.zip")
        with zipfile.ZipFile(path, "w") as archive:
            for name, body in entries:
                archive.writestr(name, body)
        return path

    def files(self):
        return sorted(f for f in os.listdir(self.run) if f.endswith(".txt"))

    # -- the ordinary case ---------------------------------------------------

    def test_log_files_land_flat_where_triage_reads_them(self):
        path = self.tar_with([("run/proto-0028_cc_driver_log.txt", "a line\n"),
                              ("run/proto-0028_ht_driver_log.txt", "b line\n")])
        self.assertEqual(jira_logs._unpack(path, self.run), [])
        self.assertEqual(self.files(), ["proto-0028_cc_driver_log.txt",
                                        "proto-0028_ht_driver_log.txt"])

    def test_contents_survive_exactly(self):
        path = self.tar_with([("x/a.txt", "gantry.controller.disabling\n")])
        jira_logs._unpack(path, self.run)
        with open(os.path.join(self.run, "a.txt")) as handle:
            self.assertEqual(handle.read(), "gantry.controller.disabling\n")

    def test_a_zip_works_the_same_way(self):
        path = self.zip_with([("logs/a.txt", "one\n"), ("logs/b.txt", "two\n")])
        self.assertEqual(jira_logs._unpack(path, self.run), [])
        self.assertEqual(self.files(), ["a.txt", "b.txt"])

    def test_things_that_are_not_logs_are_left_alone(self):
        path = self.zip_with([("shot.png", "not a log"), ("a.txt", "yes\n")])
        jira_logs._unpack(path, self.run)
        self.assertEqual(self.files(), ["a.txt"])

    def test_a_bare_log_file_is_just_copied(self):
        plain = os.path.join(self.tmp, "proto_cc_log.txt")
        with open(plain, "w") as handle:
            handle.write("line\n")
        self.assertEqual(jira_logs._unpack(plain, self.run), [])
        self.assertEqual(self.files(), ["proto_cc_log.txt"])

    # -- the hostile cases ---------------------------------------------------

    def test_a_tar_cannot_climb_out_of_the_folder(self):
        """`../../outside.txt` is how an archive writes where it likes. The
        file it aims at is real here, so a pass means it was overwritten."""
        path = self.tar_with([("../../outside.txt", "OWNED\n")])
        problems = jira_logs._unpack(path, self.run)
        self.assertTrue(problems)
        self.assertIn("outside the folder", problems[0])
        with open(self.outside) as handle:
            self.assertEqual(handle.read(), "untouched\n")

    def test_a_zip_cannot_climb_out_of_the_folder(self):
        path = self.zip_with([("../../outside.txt", "OWNED\n")])
        problems = jira_logs._unpack(path, self.run)
        self.assertTrue(problems)
        with open(self.outside) as handle:
            self.assertEqual(handle.read(), "untouched\n")

    def test_an_absolute_path_is_refused(self):
        target = os.path.join(self.tmp, "absolute.txt")
        path = self.tar_with([(target, "OWNED\n")])
        jira_logs._unpack(path, self.run)
        self.assertFalse(os.path.exists(target))

    def test_a_symlink_entry_is_never_written(self):
        """A symlink in an archive is a way of making the *next* entry land
        somewhere else. Nothing in a log pack needs one."""
        info = tarfile.TarInfo("escape")
        info.type = tarfile.SYMTYPE
        info.linkname = self.tmp
        path = self.tar_with([("escape", info), ("a.txt", "fine\n")])
        jira_logs._unpack(path, self.run)
        self.assertFalse(os.path.islink(os.path.join(self.run, "escape")))
        self.assertEqual(self.files(), ["a.txt"])

    def test_an_archive_that_would_fill_the_disk_is_stopped(self):
        real = jira_logs.MAX_TOTAL
        jira_logs.MAX_TOTAL = 10
        try:
            path = self.tar_with([("a.txt", "x" * 50), ("b.txt", "y" * 50)])
            problems = jira_logs._unpack(path, self.run)
            self.assertTrue(any("stopped at" in p for p in problems), problems)
        finally:
            jira_logs.MAX_TOTAL = real

    def test_too_many_entries_is_stopped(self):
        real = jira_logs.MAX_ENTRIES
        jira_logs.MAX_ENTRIES = 3
        try:
            path = self.zip_with([(f"f{i}.txt", "x") for i in range(10)])
            problems = jira_logs._unpack(path, self.run)
            self.assertTrue(any("too many entries" in p for p in problems))
        finally:
            jira_logs.MAX_ENTRIES = real

    def test_a_corrupt_archive_is_reported_not_raised(self):
        path = os.path.join(self.tmp, "broken.tar.gz")
        with open(path, "wb") as handle:
            handle.write(b"this is not an archive")
        problems = jira_logs._unpack(path, self.run)
        self.assertTrue(problems)

    def test_a_filename_cannot_be_a_path(self):
        self.assertEqual(jira_logs._safe_name("../../etc/passwd"), "passwd")
        self.assertEqual(jira_logs._safe_name("a/b.txt"), "b.txt")
        self.assertEqual(jira_logs._safe_name(".."), "")
        self.assertEqual(jira_logs._safe_name(""), "")


class Collecting(unittest.TestCase):
    """collect(), with the Jira half stood in for."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="jira-collect-test-")
        self.real_root = jira_logs.ROOT
        jira_logs.ROOT = os.path.join(self.tmp, "LOGS_FROM_JIRA")
        self.real_att = jira_logs.ticket.attachments
        self.real_dl = jira_logs.ticket.download_attachment

    def tearDown(self):
        jira_logs.ROOT = self.real_root
        jira_logs.ticket.attachments = self.real_att
        jira_logs.ticket.download_attachment = self.real_dl
        shutil.rmtree(self.tmp, ignore_errors=True)

    def serve(self, items, bodies, fail=()):
        jira_logs.ticket.attachments = lambda key: (items, "")

        def download(att_id, dest, timeout=300):
            if att_id in fail:
                return False, "Jira answered 404 for that attachment."
            with open(dest, "wb") as handle:
                handle.write(bodies[att_id])
            return True, ""
        jira_logs.ticket.download_attachment = download

    def test_a_ticket_with_logs_gives_a_folder_triage_can_read(self):
        self.serve([{"id": "1", "filename": "proto_cc_log.txt", "size": 6,
                     "created": "2026-12-01", "mime": "text/plain",
                     "author": "Someone"}],
                   {"1": b"a line\n"})
        run, detail = jira_logs.collect("PROD-1234")
        self.assertTrue(run, detail)
        self.assertEqual(detail, "")
        self.assertIn("proto_cc_log.txt", os.listdir(run))

    def test_one_bad_attachment_does_not_lose_the_others(self):
        """A screenshot that will not download should not stop an analysis of
        the four log files beside it."""
        self.serve([{"id": "1", "filename": "a.txt", "size": 2,
                     "created": "2026-12-01", "mime": "", "author": ""},
                    {"id": "2", "filename": "b.txt", "size": 2,
                     "created": "2026-12-01", "mime": "", "author": ""}],
                   {"1": b"ok\n"}, fail={"2"})
        run, detail = jira_logs.collect("PROD-1234")
        self.assertTrue(run)
        self.assertIn("a.txt", os.listdir(run))
        self.assertIn("b.txt", detail)

    def test_a_ticket_with_no_attachments_says_so(self):
        jira_logs.ticket.attachments = lambda key: ([], "")
        run, detail = jira_logs.collect("PROD-1234")
        self.assertEqual(run, "")
        self.assertIn("no attachments", detail)

    def test_attachments_that_hold_no_logs_are_said_so_and_kept(self):
        self.serve([{"id": "1", "filename": "shot.png", "size": 3,
                     "created": "2026-12-01", "mime": "image/png",
                     "author": ""}], {"1": b"png"})
        run, detail = jira_logs.collect("PROD-1234")
        self.assertTrue(run)
        self.assertIn("none of them held log files", detail)
        self.assertIn("shot.png", os.listdir(os.path.join(run, "_attachments")))

    def test_a_bad_key_never_reaches_jira(self):
        jira_logs.ticket.attachments = lambda key: self.fail("should not ask")
        run, detail = jira_logs.collect("not a key")
        self.assertEqual(run, "")
        self.assertTrue(detail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
