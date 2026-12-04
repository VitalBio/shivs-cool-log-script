"""
Checks on checking out the build a log line names.

The property worth protecting is the one that is easy to break and hard to
notice: the person's own clone must come out of this exactly as it went in.
Branch, HEAD and anything uncommitted. A tool that moves someone's checkout
to satisfy a report has done real damage, and they will find out later, in
the middle of something else.

The other half is the version-to-tag lookup, which is a boundary problem
dressed up as string matching: `gen-4/v4.20.1` and `gen-4/v4.20.12` differ by
one character and name different builds.

A real git repo is built here, small and thrown away, because the whole point
is the behaviour of `git worktree` and a stand-in for git would prove nothing.

Run:  python3 tests/test_worktree.py
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import worktree           # noqa: E402


def git(repo, *args):
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout.strip()


class Clone(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="worktree-test-")
        self.repo = os.path.join(self.tmp, "device-sw")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "develop")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "Test")

        self.commits = {}
        for version in ("4.20.1", "4.20.12", "4.21.2"):
            path = os.path.join(self.repo, "host", "conductor", "src")
            os.makedirs(path, exist_ok=True)
            with open(os.path.join(path, "mod.rs"), "w") as handle:
                handle.write(f"// build {version}\n")
            git(self.repo, "add", "-A")
            git(self.repo, "commit", "-qm", f"build {version}")
            git(self.repo, "tag", f"gen-4/v{version}")
            self.commits[version] = git(self.repo, "rev-parse", "--short", "HEAD")

        # A tag that names a version but points at the wrong commit, which is
        # the case where the hash in the log has to win.
        git(self.repo, "tag", "gen-4/v9.9.9", "HEAD~2")
        self.head = git(self.repo, "rev-parse", "HEAD")

        self.root = os.path.join(self.tmp, "worktrees")
        self.real_root = worktree.ROOT
        worktree.ROOT = self.root

    def tearDown(self):
        worktree.ROOT = self.real_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clone_state(self):
        return (git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"),
                git(self.repo, "rev-parse", "HEAD"),
                git(self.repo, "status", "--porcelain"))

    # -- finding the right tag ----------------------------------------------

    def test_the_version_matches_its_own_tag_and_not_a_prefix(self):
        """`v4.20.1` and `v4.20.12` are one character apart."""
        self.assertEqual(worktree.tags_for(self.repo, "4.20.1"),
                         ["gen-4/v4.20.1"])
        self.assertEqual(worktree.tags_for(self.repo, "4.20.12"),
                         ["gen-4/v4.20.12"])

    def test_a_version_with_no_tag_finds_nothing(self):
        self.assertEqual(worktree.tags_for(self.repo, "1.0.0"), [])

    def test_the_tag_is_used_when_it_agrees_with_the_logged_commit(self):
        ref, note = worktree.pick(self.repo, "4.20.12",
                                  self.commits["4.20.12"])
        self.assertEqual(ref, "gen-4/v4.20.12")
        self.assertIn("the commit the logs name", note)

    def test_the_logged_commit_wins_when_the_tag_disagrees(self):
        """A tag is a label someone moved; the hash in the log is evidence of
        what actually ran."""
        ref, note = worktree.pick(self.repo, "9.9.9",
                                  self.commits["4.21.2"])
        self.assertEqual(ref, self.commits["4.21.2"])
        self.assertIn("points elsewhere", note)

    def test_with_no_commit_the_tag_is_enough(self):
        ref, _ = worktree.pick(self.repo, "4.21.2")
        self.assertEqual(ref, "gen-4/v4.21.2")

    # -- the clone is left alone --------------------------------------------

    def test_the_clone_is_untouched_by_a_checkout(self):
        before = self.clone_state()
        path, detail = worktree.ensure(self.repo, "4.20.1",
                                       self.commits["4.20.1"])
        self.assertTrue(path, detail)
        self.assertEqual(self.clone_state(), before)

    def test_uncommitted_work_in_the_clone_survives(self):
        """The failure that would actually hurt someone."""
        scratch = os.path.join(self.repo, "notes.txt")
        with open(scratch, "w") as handle:
            handle.write("half-finished\n")
        worktree.ensure(self.repo, "4.20.1", self.commits["4.20.1"])
        self.assertTrue(os.path.exists(scratch))
        with open(scratch) as handle:
            self.assertEqual(handle.read(), "half-finished\n")
        self.assertIn("notes.txt", git(self.repo, "status", "--porcelain"))

    def test_the_checkout_holds_that_build(self):
        path, _ = worktree.ensure(self.repo, "4.20.1", self.commits["4.20.1"])
        with open(os.path.join(path, "host/conductor/src/mod.rs")) as handle:
            self.assertEqual(handle.read().strip(), "// build 4.20.1")

    def test_it_is_detached_so_nothing_can_be_pushed_from_it(self):
        path, _ = worktree.ensure(self.repo, "4.20.1", self.commits["4.20.1"])
        done = subprocess.run(["git", "-C", path, "symbolic-ref", "-q", "HEAD"],
                              capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0, "should be a detached HEAD")

    def test_asking_twice_reuses_the_folder(self):
        first, _ = worktree.ensure(self.repo, "4.20.1", self.commits["4.20.1"])
        second, detail = worktree.ensure(self.repo, "4.20.1",
                                         self.commits["4.20.1"])
        self.assertEqual(first, second)
        self.assertIn("already here", detail)

    def test_an_unknown_build_is_refused_with_a_reason(self):
        path, detail = worktree.ensure(self.repo, "1.0.0", "")
        self.assertEqual(path, "")
        self.assertIn("1.0.0", detail)

    # -- taking them away ----------------------------------------------------

    def test_the_clone_itself_is_never_removed(self):
        ok, detail = worktree.remove(self.repo, self.repo)
        self.assertFalse(ok)
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".git")))

    def test_a_folder_outside_the_app_s_own_is_never_removed(self):
        outsider = os.path.join(self.tmp, "somewhere-else")
        os.makedirs(outsider)
        ok, _ = worktree.remove(self.repo, outsider)
        self.assertFalse(ok)
        self.assertTrue(os.path.isdir(outsider))

    def test_a_checkout_can_be_removed(self):
        path, _ = worktree.ensure(self.repo, "4.20.1", self.commits["4.20.1"])
        ok, detail = worktree.remove(self.repo, path)
        self.assertTrue(ok, detail)
        self.assertFalse(os.path.isdir(path))

    def test_only_the_newest_few_are_kept(self):
        """Each one is a whole checkout. Without this they accumulate."""
        real_keep = worktree.KEEP
        worktree.KEEP = 2
        try:
            for version in ("4.20.1", "4.20.12", "4.21.2"):
                worktree.ensure(self.repo, version, self.commits[version])
            self.assertLessEqual(len(worktree.existing()), 2)
        finally:
            worktree.KEEP = real_keep


if __name__ == "__main__":
    unittest.main(verbosity=2)
