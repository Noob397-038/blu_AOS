"""Running the system's own tools (nmcli, busctl, pactl, lsblk, ...) without ever being hurt by them.

`run()` never raises and never waits for ever: a tool that is not installed, that fails, or that
hangs comes back as a result that says so. Output is asked for in plain English ("C" locale) so it
reads the same on every machine.
"""

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache

TIMEOUT = 5.0


@dataclass(frozen=True)
class Result:
    ok: bool
    out: str = ""
    err: str = ""
    code: int = 0           # the tool's exit status; -1 if it could not be run, -2 if it took too long

    def lines(self) -> list[str]:
        return [line for line in self.out.splitlines() if line.strip()]


@lru_cache(maxsize=None)
def have(tool: str) -> bool:
    """Whether the tool is installed."""
    return shutil.which(tool) is not None


def run(*argv: str, timeout: float = TIMEOUT, stdin: str | None = None) -> Result:
    env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, input=stdin, env=env,
                              errors="replace")
    except subprocess.TimeoutExpired:
        return Result(False, err="timed out", code=-2)
    except (OSError, ValueError) as error:      # not installed, not runnable
        return Result(False, err=str(error), code=-1)
    return Result(done.returncode == 0, done.stdout, done.stderr.strip(), done.returncode)


def unwrap(value):
    """What busctl's JSON says, without its type notes: {"type": "s", "data": "x"} -> "x", all the way down."""
    if isinstance(value, dict):
        if set(value) == {"type", "data"}:
            kind, data = value["type"], value["data"]
            if kind == "ay" and isinstance(data, list):                 # a byte string, as numbers, ending in a zero
                return bytes(b for b in data if b).decode("utf-8", "replace")
            if kind == "aay" and isinstance(data, list):
                return [bytes(b for b in item if b).decode("utf-8", "replace") for item in data]
            return unwrap(data)
        return {key: unwrap(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unwrap(item) for item in value]
    return value


def dbus_call(runner, service: str, path: str, interface: str, method: str, *arguments: str,
              timeout: float = TIMEOUT):
    """Call a method on the system bus and return what it answered, unwrapped; None if it could not be called."""
    done = runner("busctl", "--system", "--json=short", f"--timeout={int(max(timeout - 1, 1))}", "call", service, path,
                  interface, method, *arguments, timeout=timeout)
    if not done.ok:
        return None
    try:
        answer = unwrap(json.loads(done.out)) if done.out.strip() else []
    except ValueError:
        return None
    return answer[0] if isinstance(answer, list) and len(answer) == 1 else answer


def terse(line: str) -> list[str]:
    """One line of nmcli's terse output as its fields: colons divide them, and a colon or a
    backslash inside a field is written with a backslash before it."""
    fields, current, escaped = [], [], False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    fields.append("".join(current))
    return fields


def session(argv: list[str], steps: list[tuple[str, str, float]], timeout: float = 120.0) -> Result:
    """A tool that takes commands one by one and keeps working between them (bluetoothctl: its search lasts only while
    it is running, and it answers pairing requests as their agent). Each step is (command, what to wait for in its
    output (a regular expression, "" for nothing), the longest wait in seconds). Never raises; never runs past
    `timeout`. The result's `out` is everything the tool said."""
    import queue as queue_module
    import re
    import threading
    import time
    env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
    try:
        process = subprocess.Popen(list(argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, env=env, errors="replace", bufsize=1)
    except (OSError, ValueError) as error:
        return Result(False, err=str(error), code=-1)
    said: queue_module.Queue = queue_module.Queue()
    threading.Thread(target=lambda: [said.put(line) for line in process.stdout], daemon=True).start()
    out: list[str] = []
    ends = time.monotonic() + timeout
    try:
        for command, wait_for, longest in steps:
            if process.poll() is not None:
                break
            process.stdin.write(command + "\n")
            process.stdin.flush()
            pattern = re.compile(wait_for) if wait_for else None
            until = min(time.monotonic() + longest, ends)
            while time.monotonic() < until:
                try:
                    line = said.get(timeout=0.2)
                except queue_module.Empty:
                    continue
                out.append(line)
                if pattern is not None and pattern.search(line):
                    break
        if process.poll() is None:
            process.stdin.write("quit\n")
            process.stdin.flush()
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        process.kill()
    while not said.empty():
        out.append(said.get_nowait())
    text = "".join(out)
    return Result(process.returncode == 0, text, "", process.returncode if process.returncode is not None else -2)
