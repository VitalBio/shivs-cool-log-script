"""
Running the shell scripts without freezing the window.

Everything the app does to a device — fetching, following, a command — is the
same shape: start a process, stream what it prints, say when it stopped. QProcess
does that, and keeps the UI responsive while a slow ssh sits there thinking.
"""

import os, tempfile

from PyQt5.QtCore import QObject, QProcess, QProcessEnvironment, pyqtSignal

from data import scripts


class ProcRunner(QObject):
    """One process at a time. Starting a second one stops the first."""

    output   = pyqtSignal(str)     # a chunk of text, stdout and stderr interleaved
    began    = pyqtSignal()
    finished = pyqtSignal(int, str)   # exit code, run_dir (empty unless it was a fetch)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self._run_dir_file = ""
        self._cancelled = False

    # -- state ---------------------------------------------------------------

    def running(self):
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    # -- control -------------------------------------------------------------

    def start(self, argv, want_run_dir=False, env_extra=None):
        """Run argv from the log folder. want_run_dir asks the fetch script where
        the logs landed, via the same GL_RUN_DIR_FILE the menu already uses."""
        self.stop()
        self._cancelled = False
        argv = [a for a in argv if a]
        if not argv or not argv[0]:
            self.output.emit("Can't find the shell script this needs.\n")
            self.finished.emit(127, "")
            return

        env = QProcessEnvironment.systemEnvironment()
        for key, value in (env_extra or {}).items():
            env.insert(key, value)
        self._run_dir_file = ""
        if want_run_dir:
            fd, path = tempfile.mkstemp(prefix="lablogs-run-")
            os.close(fd)
            self._run_dir_file = path
            env.insert("GL_RUN_DIR_FILE", path)

        self.proc = QProcess(self)
        self.proc.setProcessEnvironment(env)
        self.proc.setWorkingDirectory(scripts.LOG_ROOT)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(self._error)
        self.began.emit()
        self.proc.start(argv[0], argv[1:])

    def stop(self):
        """Ask the process to go away, then insist if it doesn't."""
        if not self.running():
            return
        self._cancelled = True
        self.proc.terminate()
        if not self.proc.waitForFinished(2000):
            self.proc.kill()
            self.proc.waitForFinished(1000)

    # -- plumbing ------------------------------------------------------------

    def _read(self):
        if self.proc is None:
            return
        data = bytes(self.proc.readAllStandardOutput())
        if data:
            self.output.emit(data.decode("utf-8", "replace"))

    def _error(self, err):
        if err == QProcess.FailedToStart:
            self.output.emit("Couldn't start that — is the script still in your home folder?\n")

    def _done(self, code, status):
        run_dir = ""
        if self._run_dir_file:
            try:
                with open(self._run_dir_file) as fh:
                    run_dir = fh.read().strip()
            except OSError:
                run_dir = ""
            try:
                os.unlink(self._run_dir_file)
            except OSError:
                pass
            self._run_dir_file = ""
        if self._cancelled:
            self.output.emit("\nStopped.\n")
            code = -1
        elif status == QProcess.CrashExit and code == 0:
            code = -1
        self.proc = None
        self.finished.emit(code, run_dir)
