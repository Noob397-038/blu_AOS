"""What a repair session reaches on this machine: the developer's session, which is a terminal.

`MachineTools` is the machine's `RepairTools` (bluaos.repair). The developer's session is a shell on a
terminal of its own (bluaos/system/terminal.py), one at a time, started when a repair session asks for
it and ended with the session. Each start and end is said on stderr, which on an installed machine is
the system's journal: a shell was open on this machine, and when.

The Recovery tool is not here: it comes with the system image.
"""

import sys
from typing import Callable

from bluaos.repair import TERMINAL, TOOLS, RepairError
from bluaos.system import terminal
from bluaos.terminal import Terminal, TerminalError


def _journal(line: str) -> None:
    print(f"bluaos: repair: {line}", file=sys.stderr)


class MachineTools:
    def __init__(self, start: Callable[[], Terminal] = terminal.PtyTerminal, usable: Callable[[], bool] = terminal.usable,
                 say: Callable[[str], None] = _journal):
        self._start = start
        self._usable = usable
        self._say = say
        self._terminal: Terminal | None = None

    def available(self) -> dict[str, bool]:
        return {tool: tool == TERMINAL and self._usable() for tool in TOOLS}

    def open(self, tool: str) -> object:
        if tool != TERMINAL:
            raise RepairError("not built")
        if not self._usable():
            raise RepairError("no terminal on this machine")
        if self._terminal is not None and self._terminal.alive():
            return self._terminal                     # one at a time: the one that is running
        self.shut()
        try:
            self._terminal = self._start()
        except TerminalError as error:
            raise RepairError(str(error)) from error
        self._say("a developer's terminal was opened")
        return self._terminal

    def shut(self) -> None:
        if self._terminal is None:
            return
        shell, self._terminal = self._terminal, None
        shell.close()
        self._say("the developer's terminal was closed")
