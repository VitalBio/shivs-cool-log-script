"""
Checks for the service stop/restart buttons.

These send `sudo systemctl ...` to a real instrument, so what is worth pinning
is not that the strings are right -- you can read those -- but the properties
that stop a wrong click from being expensive, and that nothing here quietly
takes a shortcut around the path a listed command goes down.

Run:  python3 tests/test_services.py
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from data import commands, services        # noqa: E402

FETCHED = ("ia-driver-integrated.service", "ht-driver-integrated.service",
           "cc-driver-integrated.service", "ch-driver-integrated.service",
           "conductor-integrated.service")


class TheList(unittest.TestCase):

    def test_it_is_the_five_a_fetch_reads(self):
        """Not a list of its own. If the fetch script grows a sixth service,
        this is where it has to be added too, and the mismatch should be a
        failing test rather than a button nobody noticed is missing.

        Which five, not in which order -- the row's order is a separate
        decision, pinned below."""
        self.assertEqual(sorted(services.names()), sorted(FETCHED))

    def test_conductor_comes_first(self):
        """The one you reach for first should be findable without reading the
        row. The drivers follow it."""
        self.assertEqual(services.names(), [
            "conductor-integrated.service",
            "cc-driver-integrated.service",
            "ia-driver-integrated.service",
            "ht-driver-integrated.service",
            "ch-driver-integrated.service",
        ])

    def test_the_fetch_script_still_names_exactly_these(self):
        """Read from the script rather than restated, so the two cannot drift
        apart without someone being told."""
        here = os.path.dirname(__file__)
        script = os.path.join(here, "..", "shivs_cool_log_script.sh")
        with open(script) as fh:
            body = fh.read()
        line = [l for l in body.splitlines()
                if l.strip().startswith("inst)")]
        self.assertEqual(len(line), 1, "the inst service list moved")
        # The names sit inside a quoted echo, so the first and last words
        # carry the quote characters with them.
        named = re.findall(r"[\w.-]+\.service", line[0])
        self.assertEqual(sorted(named), sorted(FETCHED))

    def test_every_service_has_a_short_label(self):
        for service in services.names():
            self.assertTrue(services.short(service))
            self.assertNotEqual(services.short(service), service)


class WhatGetsSent(unittest.TestCase):

    def test_the_two_actions_and_nothing_else(self):
        self.assertEqual(services.ACTIONS, ("restart", "stop"))

    def test_an_unknown_action_is_refused_rather_than_sent(self):
        """A typo must not become `sudo systemctl disable ...` on an
        instrument."""
        for bad in ("disable", "mask", "", "restart; rm -rf /", None):
            with self.assertRaises((ValueError, KeyError, TypeError)):
                services.command("conductor-integrated.service", bad)

    def test_the_command_is_what_you_would_type(self):
        cmd = services.command("cc-driver-integrated.service", "restart")
        self.assertEqual(cmd.command,
                         "sudo systemctl restart cc-driver-integrated.service")

    def test_nothing_is_interpolated_that_a_shell_could_reopen(self):
        """argv puts the command in one entry so the remote shell sees it as
        written. That only holds while the command itself is a plain line."""
        for service, cmds in services.all_commands():
            for cmd in cmds:
                for ch in (";", "&&", "|", "`", "$("):
                    self.assertNotIn(ch, cmd.command, cmd.command)


class SafetyProperties(unittest.TestCase):

    def test_every_button_is_marked_danger(self):
        """Restarting a driver is routine; stopping conductor on an instrument
        somebody is using is not, and they sit in the same grid. The dialog
        that names the device is what actually stops the wrong click."""
        for service, cmds in services.all_commands():
            for cmd in cmds:
                self.assertTrue(cmd.danger, cmd.label)

    def test_each_one_explains_itself(self):
        """The text is the dialog's body. An empty one leaves a confirmation
        that says only "are you sure"."""
        for service, cmds in services.all_commands():
            for cmd in cmds:
                self.assertTrue(cmd.description.strip(), cmd.label)
                self.assertIn(service, cmd.description)

    def test_stop_says_how_to_undo_itself(self):
        """Stop with no way back is a trap: a dead service and no button to
        revive it. Restart is the way back, and it has to be said where the
        person stopping it is looking."""
        for service in services.names():
            text = services.command(service, "stop").description
            self.assertIn("Restart", text, service)

    def test_restart_says_it_also_starts(self):
        for service in services.names():
            self.assertIn("start", services.command(service, "restart").description)

    def test_the_warning_fits_what_the_command_actually_does(self):
        """The dialog's red line used to be fixed text written for a SQL
        delete: "changes data ... cannot be undone". Stopping a service changes
        no data and Restart puts it back, and a warning that overstates gets
        read past -- taking the accurate ones with it."""
        for service, cmds in services.all_commands():
            for cmd in cmds:
                self.assertNotIn("changes data", cmd.warning, cmd.label)
                self.assertNotIn("cannot be undone", cmd.warning, cmd.label)
                self.assertTrue(cmd.warning.strip())

    def test_a_listed_command_keeps_the_old_warning(self):
        """Nothing in commands.json says `warning`, so the delete that the
        sentence was written for must still get it."""
        plain = commands.Command({"label": "x", "command": "y", "danger": True})
        self.assertEqual(plain.warning, commands.DEFAULT_WARNING)
        self.assertIn("cannot be undone", plain.warning)

    def test_stopping_conductor_warns_about_the_instrument(self):
        """"a service" undersells it: conductor stopped is an instrument that
        does nothing."""
        stop = services.command("conductor-integrated.service", "stop")
        self.assertIn("instrument", stop.warning)

    def test_conductor_is_described_as_more_than_a_driver(self):
        """It runs the instrument. Reusing the driver sentence would understate
        what stopping it does."""
        for action in services.ACTIONS:
            text = services.command("conductor-integrated.service", action).description
            self.assertIn("instrument", text)


class SamePathAsAListedCommand(unittest.TestCase):
    """The point of building these as Command objects is that they cannot
    drift into a second, less careful way of reaching a device."""

    def test_they_are_real_commands(self):
        for service, cmds in services.all_commands():
            for cmd in cmds:
                self.assertIsInstance(cmd, commands.Command)
                self.assertTrue(cmd.valid(), cmd.label)

    def test_they_go_out_over_ssh_with_batchmode(self):
        cmd = services.command("ia-driver-integrated.service", "restart")
        argv = cmd.argv("proto-0030")
        self.assertEqual(argv[0], "ssh")
        self.assertIn("BatchMode=yes", argv)
        self.assertEqual(argv[-1], cmd.command)   # one entry, not re-split

    def test_they_are_offered_on_every_device(self):
        for service, cmds in services.all_commands():
            for cmd in cmds:
                self.assertTrue(cmd.allowed_on("proto-0030"))
                self.assertTrue(cmd.allowed_on("anything"))

    def test_each_button_gets_its_own_object(self):
        """Command carries UI state. Sharing one between two buttons lets one
        pick up the other's "new" badge."""
        first = services.command("cc-driver-integrated.service", "stop")
        second = services.command("cc-driver-integrated.service", "stop")
        self.assertIsNot(first, second)
        self.assertEqual(first.command, second.command)

    def test_the_ids_are_distinct(self):
        ids = [c.id for _, cmds in services.all_commands() for c in cmds]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 10)


class TheSharedListAfterwards(unittest.TestCase):

    def test_the_superseded_entries_are_gone(self):
        """conductor-status was asked to go. restart-conductor sends the exact
        line the Conductor Restart button now sends, and one command reachable
        two ways is two places to keep right."""
        import json
        here = os.path.dirname(__file__)
        with open(os.path.join(here, "..", "commands.json")) as fh:
            listed = {c["id"] for c in json.load(fh)["commands"]}
        self.assertNotIn("conductor-status", listed)
        self.assertNotIn("restart-conductor", listed)

    def test_nothing_in_the_list_duplicates_a_button(self):
        sent = {c.command for _, cmds in services.all_commands() for c in cmds}
        listed, _ = commands.load()
        for cmd in listed:
            self.assertNotIn(cmd.command, sent, cmd.label)


if __name__ == "__main__":
    unittest.main(verbosity=2)
