"""
Driving the row of circles from what a script prints.

Both `gl` and `glj` report their progress the same way — three machine-readable
lines, kept deliberately separate from the human output so that rewording a
message never breaks a window. One reader for both, because two readers of one
protocol drift, and the way you find out is a progress bar that quietly stops
moving.

    GL_STEP     <index> <total> <name>     a step exists  (glj only)
    GL_PROGRESS <finished> <total> <name>  that one is starting; - when done
    GL_RESULT   <index> <ok|failed>        how it ended

`gl` knows its services before it starts, so the caller sets the labels and no
GL_STEP is sent. `glj` does not: whether a run goes up as five attachments or
one archive is decided by arithmetic against the site's size limit, so the
names come first and the circles are built from them.

Everything that is not a marker is handed back, so the console still shows the
script talking.
"""


class StepFeed:
    """A StepBar, a status line, and the parser that moves them."""

    def __init__(self, bar, status=None, verb="Collecting", label=None,
                 finishing="Finishing up…", on_marker=None):
        self.bar = bar
        self.status = status
        self.verb = verb
        self.label = label or (lambda name: name)
        self.finishing = finishing
        # Called once, the first time a marker arrives. A page that hides its
        # row of circles until there is something to draw uses this: an older
        # copy of a script on someone's Mac says nothing at all, and an empty
        # row that never fills in is worse than no row.
        self.on_marker = on_marker
        self._names = []
        self._seen = False
        self._partial = ""

    # -- the caller ----------------------------------------------------------

    def start(self, labels=(), note=""):
        """Begin a run. `labels` for a script that doesn't announce its steps."""
        self._names = []
        self._seen = False
        self._partial = ""
        self.bar.set_steps(list(labels))
        self._say(note)

    def done(self, note=""):
        """Finished. The circles keep their outcome; the status line doesn't."""
        self._say(note)

    def feed(self, text):
        """Consume a chunk of output; return the part of it that is not markers.

        Output arrives in chunks that cut lines in half, so the tail is held
        back until the rest of it turns up. Returning it rather than writing it
        keeps this free of any opinion about where console text goes.
        """
        self._partial += text
        lines = self._partial.split("\n")
        self._partial = lines.pop()
        plain = [line for line in lines if not self._marker(line)]
        return "\n".join(plain) + "\n" if plain else ""

    def flush(self):
        """Whatever is left of a half-finished line."""
        rest, self._partial = self._partial, ""
        return rest

    # -- the markers ---------------------------------------------------------

    def _marker(self, line):
        for prefix, handler in (("GL_STEP ", self._step),
                                ("GL_PROGRESS ", self._progress),
                                ("GL_RESULT ", self._result)):
            if line.startswith(prefix):
                if not self._seen:
                    self._seen = True
                    if self.on_marker:
                        self.on_marker()
                handler(line)
                return True
        return False

    def _step(self, line):
        """GL_STEP <index> <total> <name>"""
        parts = line.split(None, 3)
        if len(parts) < 4:
            return
        try:
            index = int(parts[1])
        except ValueError:
            return
        while len(self._names) <= index:
            self._names.append("")
        self._names[index] = self.label(parts[3])
        self.bar.set_steps(self._names)

    def _progress(self, line):
        """GL_PROGRESS <finished> <total> <name, or - when there is no next>"""
        parts = line.split(None, 3)
        if len(parts) < 4:
            return
        try:
            done, total = int(parts[1]), int(parts[2])
        except ValueError:
            return
        if parts[3] == "-":
            self._say(self.finishing)
            return
        name = self.label(parts[3])
        # A caller that guessed the labels up front -- from a device type, or
        # from the files a past run left behind -- gets corrected here rather
        # than showing a wrong name for the rest of the run. Only guesses: a
        # script that sent GL_STEP has already said what its steps are called,
        # and nothing it says later is better information than that.
        if (not self._names and 0 <= done < len(self.bar.labels)
                and self.bar.labels[done] != name):
            self.bar.labels[done] = name
        self.bar.set_running(done)
        self._say(f"{self.verb} {name} — {done + 1} of {total}")

    def _result(self, line):
        """GL_RESULT <index> <ok|failed>"""
        parts = line.split()
        if len(parts) < 3:
            return
        try:
            index = int(parts[1])
        except ValueError:
            return
        self.bar.set_result(index, parts[2] == "ok")

    def _say(self, text):
        if self.status is not None:
            self.status.setText(text)
