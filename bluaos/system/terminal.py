"""A shell on a terminal of its own: what the developer's session is, on the machine itself.

`PtyTerminal` starts the machine's shell on a new pseudo-terminal and is the other end of it: what
is typed goes in, what the shell says comes out, and closing it ends the shell and everything the
shell started. It runs as whoever runs Blu AOS, with that account's rights and no more.

The shell reads none of the account's own start-up files (.profile, .bashrc). This is the way in
when something is wrong: a file in the account's folder that is broken, or was changed by whatever
went wrong, must not be able to stop the terminal from opening or run before the first command.

Nothing here decides who may have one. That is the repair unlock (bluaos.repair): this is only ever
started inside an open repair session, and is closed when the session is.
"""

import fcntl
import os
import signal
import struct
import subprocess
import termios
from pathlib import Path

from bluaos.terminal import COLS, ROWS, TERM, TerminalError

# The shells to try, with what makes each one leave the account's start-up files alone and how its prompt is
# written. Not the account's own shell: the account Blu AOS runs as has none to log in with.
SHELLS = (("/bin/bash", ("--noprofile", "--norc"), r"\u@\h:\w\$ "), ("/bin/sh", (), "$ "))
START_UP_FILES = ("ENV", "BASH_ENV", "PROMPT_COMMAND")      # what would have a shell run a file or a command by itself
# On a machine installed from the Blu AOS image there is no terminal at all, the developer's included: the
# image carries this file (image/configure.sh), and it is part of the read-only system, so nothing can take it away.
NO_TERMINAL = Path("/usr/lib/bluaos/no-terminal")
WAIT_TO_END = 0.3                     # seconds a shell is given to go when it is told to, before it is made to
UNSENT_MOST = 1 << 20                 # typed (or pasted) faster than the shell reads: this much is held, the rest dropped
# The shell is started as the leader of a new session that has no terminal, and then opens this one
# itself: the first terminal such a process opens becomes the one it is controlled from, which is what
# makes Ctrl+C reach what is running and lets the shell run jobs. Nothing of ours runs between the fork
# and the shell (this process has threads, so nothing may).
_TAKE_THE_TERMINAL = 'exec "$@" <"$0" >"$0" 2>&1'


def shell() -> tuple[str, tuple, str] | None:
    """The shell to run (its path, how it is started, its prompt), or None if this machine has none."""
    return next((found for found in SHELLS if os.access(found[0], os.X_OK)), None)


def usable() -> bool:
    """Whether a terminal can be made here at all: never on a machine whose image says so (NO_TERMINAL)."""
    if NO_TERMINAL.exists():
        return False
    return shell() is not None and os.path.exists("/dev/ptmx")


class PtyTerminal:
    def __init__(self, rows: int = ROWS, cols: int = COLS, argv: list[str] | None = None,
                 env: dict[str, str] | None = None, cwd: str | None = None):
        surroundings = {name: value for name, value in os.environ.items() if name not in START_UP_FILES}
        if argv is None:
            found = shell()
            if found is None:
                raise TerminalError("no shell")
            argv = [found[0], *found[1]]
            surroundings["PS1"] = found[2]
        home = Path.home()
        try:
            master, slave = os.openpty()
        except OSError as error:
            raise TerminalError(str(error)) from error
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", max(1, rows), max(1, cols), 0, 0))
            self._process = subprocess.Popen(
                ["/bin/sh", "-c", _TAKE_THE_TERMINAL, os.ttyname(slave), *argv],
                stdin=slave, stdout=slave, stderr=slave, start_new_session=True, close_fds=True,
                env={**surroundings, "TERM": TERM, "BLUAOS_REPAIR": "1", **(env or {})},
                cwd=cwd if cwd is not None else str(home) if home.is_dir() else "/")
        except (OSError, ValueError) as error:
            os.close(master)
            raise TerminalError(str(error)) from error
        finally:
            os.close(slave)
        os.set_blocking(master, False)
        self._fd: int | None = master
        self._unsent = bytearray()

    def fileno(self) -> int:
        return self._fd if self._fd is not None else -1

    def alive(self) -> bool:
        return self._fd is not None and self._process.poll() is None

    def read(self) -> bytes:
        """What the shell has said since last asked. b"" when it has said nothing; EOFError once it has ended."""
        if self._fd is None:
            raise EOFError
        self._send()
        try:
            data = os.read(self._fd, 65536)
        except BlockingIOError:
            return b""
        except OSError:                       # the shell and everything on its terminal have gone
            raise EOFError from None
        if not data:
            raise EOFError
        return data

    def write(self, data: bytes) -> None:
        if self._fd is None:
            return
        self._unsent += data[:max(0, UNSENT_MOST - len(self._unsent))]
        self._send()

    def _send(self) -> None:
        while self._unsent and self._fd is not None:
            try:
                sent = os.write(self._fd, self._unsent[:4096])
            except BlockingIOError:
                return                        # it is not reading just now: the rest goes when it next says something
            except OSError:
                self._unsent.clear()
                return
            del self._unsent[:sent]

    def resize(self, rows: int, cols: int) -> None:
        if self._fd is None:
            return
        try:
            fcntl.ioctl(self._fd, termios.TIOCSWINSZ, struct.pack("HHHH", max(1, rows), max(1, cols), 0, 0))
        except OSError:
            pass

    def close(self) -> None:
        """End the shell and everything it started on this terminal, now. Safe to call again."""
        if self._fd is None:
            return
        pid, self._fd, fd = self._process.pid, None, self._fd
        self._unsent.clear()
        try:
            os.close(fd)                      # hanging up: the kernel tells the shell and whatever is in front
        except OSError:
            pass
        self._signal(pid, signal.SIGHUP)
        try:
            self._process.wait(WAIT_TO_END)
        except subprocess.TimeoutExpired:
            pass
        for member in _session(pid):          # whatever is left of the session, whether or not it listened
            try:
                os.kill(member, signal.SIGKILL)
            except OSError:
                pass
        try:
            self._process.wait(1.0)
        except subprocess.TimeoutExpired:
            pass

    @staticmethod
    def _signal(pid: int, what: int) -> None:
        try:
            os.killpg(pid, what)
        except OSError:
            pass


def _session(leader: int) -> list[int]:
    """Every process still in the session the shell led: the shell, and what it started and left running."""
    found = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return found
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            stat = Path("/proc", entry, "stat").read_text()
        except OSError:
            continue
        fields = stat.rpartition(")")[2].split()      # after the name, which may hold anything: state, parent, group, session
        if len(fields) > 3 and fields[3] == str(leader):
            found.append(int(entry))
    return found
