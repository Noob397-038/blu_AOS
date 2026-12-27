"""A machine to test the real sources against: its tools answer from a script, and its /sys is a folder.

`Tools` stands where bluaos.system.run.run does. It is told what each command prints (matched by the
words the command begins with, longest first) and remembers every command it was asked to run, so a
test can see both what the shell understood and what it asked the machine to do.
"""

import json
from pathlib import Path

from bluaos.system.run import Result


class Tools:
    def __init__(self, answers: dict | None = None, installed: set | None = None):
        self.answers = dict(answers or {})        # "nmcli radio" -> text, a Result, or a function of the argv
        self.installed = installed                # None: whatever has an answer is installed
        self.calls: list[tuple] = []

    def have(self, tool: str) -> bool:
        if self.installed is not None:
            return tool in self.installed
        return any(key.split()[0] == tool for key in self.answers)

    def __call__(self, *argv: str, timeout: float = 5.0, stdin: str | None = None) -> Result:
        self.calls.append(argv)
        if not self.have(argv[0]):
            return Result(False, err=f"{argv[0]}: not found", code=-1)
        line = " ".join(argv)
        for key in sorted(self.answers, key=len, reverse=True):
            if line == key or line.startswith(key + " "):
                answer = self.answers[key]
                if callable(answer):
                    answer = answer(argv)
                return answer if isinstance(answer, Result) else Result(True, str(answer))
        return Result(True, "")

    def asked(self, start: str) -> list[tuple]:
        """Every command run that began with these words."""
        return [call for call in self.calls if " ".join(call).startswith(start)]


def bus(objects: dict) -> str:
    """What busctl prints for GetManagedObjects, from plain {path: {interface: {property: value}}}."""
    def note(value):
        kind = "b" if isinstance(value, bool) else "n" if isinstance(value, int) else "s"
        return {"type": kind, "data": value}
    return json.dumps({"type": "a{oa{sa{sv}}}", "data": [{
        path: {interface: {name: note(value) for name, value in properties.items()} for interface, properties in interfaces.items()}
        for path, interfaces in objects.items()}]})


def tree(root: Path, files: dict) -> Path:
    """Make files under `root`: {"class/backlight/panel/brightness": "50"}."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(text))
    return root
