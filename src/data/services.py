"""
Stopping and restarting the five services a fetch reads from.

The Commands page is for things someone deliberately added to a list. This is
not that: it is the same five services the fetch already knows about, with the
two things anyone ever wants to do to them, close enough to hand that you don't
go looking for a terminal.

They are built as ordinary Command objects rather than as a second kind of
thing, so a service button goes down exactly the path a listed command does --
the same confirmation naming the device, the same argv with BatchMode on, the
same console. One path, so a safeguard added to one is not missing from the
other.

Three decisions worth keeping:

  Restart is also Start. `systemctl restart` starts a unit that is stopped, so
  the pair of buttons has a way back from Stop without a third button that is
  only ever right once. Without that, Stop is a trap: a dead service and
  nothing on the page to revive it.

  All five, on every device. A `cc` device has no HT driver, and the honest
  answer when you ask for one is systemd's -- "Unit not found" -- in the
  console, which is clearer than a button that quietly isn't there. The app
  does not know a host's type on this page, and guessing it to grey out a
  button would be wrong more often than the error is confusing.

  Every one of them is `danger`. Restarting a driver is routine; stopping
  conductor on an instrument somebody else is using is not, and the two share
  a row. The dialog names the device, which is the fact that actually stops
  the wrong click.
"""

from data import commands

# The order is the order the buttons appear in, and it is a display decision,
# not the fetch script's. Conductor leads because it is the one you reach for
# first and the one worth finding without reading the row; the drivers follow.
SERVICES = (
    ("conductor-integrated.service", "Conductor"),
    ("cc-driver-integrated.service", "CC"),
    ("ia-driver-integrated.service", "IA"),
    ("ht-driver-integrated.service", "HT"),
    ("ch-driver-integrated.service", "CH"),
)

RESTART = "restart"
STOP = "stop"
ACTIONS = (RESTART, STOP)

VERB = {RESTART: "Restart", STOP: "Stop"}

_WHAT = {
    RESTART: ("Stops and starts {service}. Anything that service is doing is "
              "lost. This also starts it if it is stopped."),
    STOP: ("Stops {service} and leaves it stopped. Nothing restarts it on its "
           "own — use Restart to bring it back."),
}

# Conductor runs the instrument rather than driving one piece of it, so the
# blast radius is different and the dialog should say so rather than reuse a
# sentence written for a driver.
_CONDUCTOR = {
    RESTART: ("Stops and starts {service}, which runs the instrument. It is "
              "unavailable for a few seconds and anything mid-run is lost. "
              "This also starts it if it is stopped."),
    STOP: ("Stops {service}, which runs the instrument, and leaves it stopped. "
           "The instrument does nothing until it is back — use Restart."),
}


def names():
    """Just the unit names, in order."""
    return [service for service, _ in SERVICES]


def short(service):
    """The label on the button pair."""
    for name, label in SERVICES:
        if name == service:
            return label
    return service


def describe(service, action):
    table = _CONDUCTOR if service.startswith("conductor") else _WHAT
    return table[action].format(service=service)


# The red line in the dialog. Written per action, because the fixed one said
# "changes data ... cannot be undone" -- neither half of which is true here.
_WARNING = {
    RESTART: "This restarts a service on the device. Whatever it was doing is lost.",
    STOP: "This stops a service on the device. It stays stopped until you restart it.",
}

_CONDUCTOR_WARNING = {
    RESTART: "This restarts the instrument. Anything mid-run is lost.",
    STOP: "This stops the instrument. It does nothing until conductor is started again.",
}


def warning(service, action):
    table = _CONDUCTOR_WARNING if service.startswith("conductor") else _WARNING
    return table[action]


def command(service, action):
    """One service action, as the Command a listed command would be.

    Built fresh each time rather than kept in a dict: a Command carries UI
    state (is_new) and handing the same object to two buttons invites one to
    pick up the other's.
    """
    if action not in ACTIONS:
        raise ValueError(f"no such action: {action!r}")
    return commands.Command({
        "id": f"service-{action}-{short(service).lower()}",
        "label": f"{VERB[action]} {short(service)}",
        "description": describe(service, action),
        # sudo without a password is how the shipped restart-conductor command
        # has always worked on these devices; BatchMode ssh has no terminal to
        # answer a prompt with, so a device that asks for one fails loudly
        # rather than hanging.
        "command": f"sudo systemctl {action} {service}",
        "danger": True,
        "warning": warning(service, action),
        "hosts": [],
    }, shared=True)


def all_commands():
    """Every button on the panel, row by row: one service, then its actions."""
    return [(service, [command(service, action) for action in ACTIONS])
            for service in names()]
