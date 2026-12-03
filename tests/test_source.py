"""
Checks for turning `<crate::module:line>` back into code.

Built against a small repo made here rather than against device-sw, so these
pass on a machine that has never cloned it. The shapes are real ones: a crate
whose folder is not its name (cc-driver lives at host/cc), a module written
inline inside another file, and a tracing target that looks exactly like a
module path and is not one.

Run:  python3 tests/test_source.py
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import source           # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True,
                          text=True, check=True).stdout.strip()


class Repo:
    """A throwaway git repo shaped like device-sw."""

    FILES = {
        # name in the manifest is not the folder, exactly like cc-driver.
        "host/cc/Cargo.toml": '[package]\nname = "cc-driver"\nversion = "0.1.0"\n\n'
                              '[[bin]]\nname = "cc-helper"\n',
        "host/shared/Cargo.toml": '[package]\nname = "vital-host-shared"\n',
        "host/conductor/Cargo.toml": '[package]\nname = "conductor"\n',

        "host/cc/src/workflow/mod.rs": "\n".join(
            [f"// line {n}" for n in range(1, 40)] +
            ['    debug!(msg = ?msg, "handle from firmware");'] +     # line 40
            [f"// line {n}" for n in range(41, 60)]) + "\n",

        "host/shared/src/unix/problink_over_fd.rs": "\n".join(
            [f"// line {n}" for n in range(1, 10)] +
            ['    warn!("channel queue overflow");'] +                # line 10
            [f"// line {n}" for n in range(11, 20)]) + "\n",

        # `probes` has no file: it is written inside internet.rs.
        "host/conductor/src/http/internet.rs": "\n".join(
            ["mod probes {"] +
            [f"    // line {n}" for n in range(2, 15)] +
            ['    debug!(%url, "edge probe response");'] +            # line 15
            ["}"]) + "\n",

        # A tracing target that looks like a module and is not one.
        "host/conductor/src/http/gui_log.rs": "\n".join(
            [f"// line {n}" for n in range(1, 20)] +
            ['const GUI_LOG_TARGET: &str = "conductor::gui";'] +      # line 20
            [f"// line {n}" for n in range(21, 25)] +
            ['    warn!(target: GUI_LOG_TARGET, "{message}");']) + "\n",   # line 25

        "host/conductor/src/csv.rs": "\n".join(
            [f"// line {n}" for n in range(1, 5)] +
            ['    error!("write after close");']) + "\n",             # line 5
    }

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="source-test-")
        for path, body in self.FILES.items():
            full = os.path.join(self.dir, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as fh:
                fh.write(body)
        git(self.dir, "init", "-q")
        git(self.dir, "config", "user.email", "t@example.invalid")
        git(self.dir, "config", "user.name", "test")
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-q", "-m", "fixture")
        self.commit = git(self.dir, "rev-parse", "--short", "HEAD")
        return self

    def __exit__(self, *_):
        shutil.rmtree(self.dir, ignore_errors=True)

    def at(self, where, **kw):
        return source.resolve(self.dir, self.commit, where, **kw)


class CrateMap(unittest.TestCase):

    def test_folder_is_read_from_the_manifest_not_guessed(self):
        with Repo() as repo:
            source.forget()
            crates = source.crate_map(repo.dir, repo.commit)
        self.assertEqual(crates["cc-driver"], "host/cc")
        self.assertEqual(crates["vital-host-shared"], "host/shared")

    def test_only_the_package_name_is_taken_from_a_manifest(self):
        """A [[bin]] section repeats `name = `, and in device-sw it repeats the
        package name, so taking the first hit per file is right there. A bin
        named something else is dropped rather than overwriting the package --
        worth knowing if a crate ever grows a differently-named binary, since
        its module paths would then use that name."""
        with Repo() as repo:
            source.forget()
            crates = source.crate_map(repo.dir, repo.commit)
        self.assertEqual(crates["cc-driver"], "host/cc")
        self.assertNotIn("cc-helper", crates)


class Resolving(unittest.TestCase):

    def setUp(self):
        source.forget()

    def test_module_with_its_own_file(self):
        with Repo() as repo:
            loc = repo.at("vital_host_shared::unix::problink_over_fd:10")
        self.assertTrue(loc.found())
        self.assertEqual(loc.path, "host/shared/src/unix/problink_over_fd.rs")
        self.assertEqual(loc.text(), 'warn!("channel queue overflow");')
        self.assertTrue(loc.cite().endswith(":10"))

    def test_underscores_in_the_log_are_hyphens_in_the_manifest(self):
        with Repo() as repo:
            loc = repo.at("cc_driver::workflow:40")
        self.assertTrue(loc.found())
        self.assertEqual(loc.path, "host/cc/src/workflow/mod.rs")
        self.assertIn("handle from firmware", loc.text())

    def test_inline_module_resolves_to_the_file_that_holds_it(self):
        with Repo() as repo:
            loc = repo.at("conductor::http::internet::probes:15")
        self.assertTrue(loc.found())
        self.assertEqual(loc.path, "host/conductor/src/http/internet.rs")
        self.assertEqual(loc.inline_of, "probes")
        self.assertIn("edge probe response", loc.text())

    def test_tracing_target_is_found_and_marked_as_one(self):
        """conductor::gui is a target string, not a module. Saying so matters:
        those lines are the GUI's own output, not conductor code failing."""
        with Repo() as repo:
            loc = repo.at("conductor::gui:25")
        self.assertTrue(loc.found())
        self.assertEqual(loc.path, "host/conductor/src/http/gui_log.rs")
        self.assertTrue(loc.is_target)
        self.assertIn("GUI_LOG_TARGET", loc.text())

    def test_context_lines_surround_the_one_asked_for(self):
        with Repo() as repo:
            loc = repo.at("conductor::csv:5", context=2)
        self.assertTrue(loc.found())
        self.assertEqual(loc.first_line, 3)
        self.assertEqual(len(loc.lines), 3)
        self.assertEqual(loc.text(), 'error!("write after close");')


class SayingWhyNot(unittest.TestCase):
    """An unresolved citation has to read as a reason, not a blank."""

    def setUp(self):
        source.forget()

    def test_third_party_crate_is_named_as_such(self):
        with Repo() as repo:
            loc = repo.at("tower_http::trace::on_failure:93")
        self.assertFalse(loc.found())
        self.assertIn("third-party", loc.missing)
        self.assertIn("tower_http", loc.missing)

    def test_line_past_the_end_means_a_different_build(self):
        with Repo() as repo:
            loc = repo.at("conductor::csv:99999")
        self.assertFalse(loc.found())
        self.assertIn("different build", loc.missing)

    def test_no_clone_says_so(self):
        loc = source.resolve("/nope/not/a/clone", "abc1234", "conductor::csv:5")
        self.assertFalse(loc.found())
        self.assertIn("no device-sw clone", loc.missing)

    def test_rubbish_input_does_not_raise(self):
        with Repo() as repo:
            for bad in ("", "   ", ":::", "not a module path", "123:456"):
                loc = repo.at(bad)
                self.assertFalse(loc.found(), bad)
                self.assertTrue(loc.missing, f"{bad!r} gave no reason")

    def test_a_build_not_in_the_clone_is_not_blamed_on_the_crate(self):
        """The bug this pins: `git grep` at a commit the clone does not have
        just fails, the crate map comes back empty, and every lookup was then
        told `conductor is not a crate in device-sw`. 51 first-party crates
        across 40 real runs were labelled third-party that way."""
        with Repo() as repo:
            loc = source.resolve(repo.dir, "0" * 40, "conductor::csv:5")
        self.assertFalse(loc.found())
        self.assertIn("isn't in the device-sw clone", loc.missing)
        self.assertNotIn("third-party", loc.missing)

    def test_unknown_commit_is_reported(self):
        with Repo() as repo:
            ok, detail = source.commit_info(repo.dir, "0000000")
        self.assertFalse(ok)
        self.assertIn("not in this clone", detail)


class LeavesTheCloneAlone(unittest.TestCase):
    """The repo is somebody's working checkout. Reading must not disturb it."""

    def test_resolving_changes_no_branch_and_no_file(self):
        with Repo() as repo:
            git(repo.dir, "checkout", "-q", "-b", "someones-work")
            with open(os.path.join(repo.dir, "scratch.txt"), "w") as fh:
                fh.write("uncommitted work\n")
            before_branch = git(repo.dir, "branch", "--show-current")
            before_status = git(repo.dir, "status", "--short")

            source.forget()
            loc = repo.at("conductor::csv:5")
            self.assertTrue(loc.found())

            self.assertEqual(git(repo.dir, "branch", "--show-current"), before_branch)
            self.assertEqual(git(repo.dir, "status", "--short"), before_status)
            with open(os.path.join(repo.dir, "scratch.txt")) as fh:
                self.assertEqual(fh.read(), "uncommitted work\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
