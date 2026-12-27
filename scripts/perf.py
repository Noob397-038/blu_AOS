"""Measure the shell as it really runs, on a real screen. scripts/perf.sh sets one up and runs this.

    perf.py VNC_PORT [REPOSITORY]

It starts the shell, then times four things, each for a few seconds, while a VNC viewer is attached
(scripts/vnc_probe.py), since that is how the shell is usually looked at:

    at rest               Blu alone on the stage
    opening an app        from the click to a window on screen, and to a page that can be used
    two windows open      at rest again, with Files and Settings open
    dragging a window     the pointer drags Settings' title bar there and back

and reports, for each: how many frames a second reached the screen, how long the shell's own thread
(the one that answers the pointer and the keyboard) was ever kept from answering, how much of a
processor core the shell, the pages and the VNC server each used, and how much was sent to the viewer.
REPOSITORY lets it measure another checkout (an older commit, for a before and after).
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(sys.argv[1])
REPOSITORY = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(HERE)
sys.path.insert(0, REPOSITORY)
os.environ["BLUAOS_CONFIG_DIR"] = tempfile.mkdtemp(prefix="bluaos-perf-")      # never the real settings

from PyQt6 import QtWebEngineWidgets  # noqa: E402,F401  (must precede QApplication)
from PyQt6.QtCore import QElapsedTimer, QEvent, QEventLoop, QObject, Qt, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(["bluaos-perf"])
try:
    from bluaos import fonts
    fonts.load()
except ImportError:
    pass
from bluaos.shell.window import ShellWindow  # noqa: E402

TICKS = os.sysconf("SC_CLK_TCK")
SECONDS = float(os.environ.get("PERF_SECONDS", "6"))
APPS = ("files", "settings")


def cpu_seconds(pid: int | None) -> float:
    try:
        fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / TICKS
    except (OSError, IndexError, TypeError):
        return 0.0


def memory_mib(pid: int) -> float:
    try:
        for line in open(f"/proc/{pid}/smaps_rollup"):
            if line.startswith("Pss:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def children(pid: int) -> list[int]:
    found = []
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                parent = int(open(f"/proc/{entry}/stat").read().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError):
                continue
            if parent == pid:
                found += [int(entry), *children(int(entry))]
    return found


def display_server() -> int | None:
    """The VNC server whose screen this is on."""
    display = os.environ.get("DISPLAY", "")
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                command = open(f"/proc/{entry}/cmdline").read().split("\0")
            except OSError:
                continue
            if command and "vnc" in command[0].lower() and display in command:
                return int(entry)
    return None


class Heartbeat(QObject):
    """A timer on the shell's own thread, every 2 ms. A beat that comes late is time the thread
    could not have answered anything."""

    def __init__(self) -> None:
        super().__init__()
        self.clock = QElapsedTimer()
        self.clock.start()
        self.gaps: list[float] = []
        self.last: float | None = None
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.beat)
        self.timer.start(2)

    def beat(self) -> None:
        now = self.clock.nsecsElapsed() / 1e6
        if self.last is not None:
            self.gaps.append(now - self.last)
        self.last = now

    def take(self) -> list[float]:
        gaps, self.gaps = sorted(self.gaps), []
        return gaps


class Frames(QObject):
    """Counts the times the shell's window is put on the screen: each is one frame."""

    def __init__(self, target: QObject) -> None:
        super().__init__()
        self.count = 0
        target.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.UpdateRequest:
            self.count += 1
        return False


def wait(ms: float) -> None:
    loop = QEventLoop()
    QTimer.singleShot(int(ms), loop.quit)
    loop.exec()


ME, SERVER = os.getpid(), display_server()
heartbeat = Heartbeat()
window = ShellWindow(dev=False, first_boot=False)
frames = Frames(window)
window.showFullScreen()
window.fit_screen()
wait(2500)
rows: list[dict] = []


def measure(name: str, drag: tuple | None = None) -> None:
    pages = children(ME)
    heartbeat.take()
    frames.count = 0
    before = (cpu_seconds(ME), sum(cpu_seconds(p) for p in pages), cpu_seconds(SERVER), time.thread_time(), time.perf_counter())
    command = [sys.executable, os.path.join(HERE, "vnc_probe.py"), str(PORT), str(SECONDS)]
    viewer = subprocess.Popen(command + (["drag", *map(str, drag)] if drag else []), stdout=subprocess.PIPE, text=True)
    while viewer.poll() is None:
        wait(20)
    span = time.perf_counter() - before[4]
    gaps = heartbeat.take()
    pages = children(ME)
    sent = json.loads(viewer.stdout.read() or "{}")
    rows.append({
        "what": name,
        "frames a second": round(frames.count / span, 1),
        "longest wait, ms": round(gaps[-1], 1) if gaps else None,
        "wait (19 in 20 are under), ms": round(gaps[int(len(gaps) * 0.95)], 1) if gaps else None,
        "shell's thread busy, %": round(100 * (time.thread_time() - before[3]) / span, 1),
        "shell CPU, %": round(100 * (cpu_seconds(ME) - before[0]) / span, 1),
        "pages CPU, %": round(100 * (sum(cpu_seconds(p) for p in pages) - before[1]) / span, 1),
        "VNC server CPU, %": round(100 * (cpu_seconds(SERVER) - before[2]) / span, 1),
        "sent to viewer, Mbit/s": sent.get("mbit"),
    })


measure("at rest")

opened = {}
for screen in APPS:
    heartbeat.take()
    began = time.perf_counter()
    window.launch(screen)
    shown = usable = None
    ready = {"yes": False}
    while time.perf_counter() - began < 30 and usable is None:
        wait(4)
        app_window = window.windows.window(screen) if hasattr(window, "windows") else None
        if shown is None and app_window is not None and app_window.isVisible():
            shown = (time.perf_counter() - began) * 1000
        host = window.host(screen) if hasattr(window, "host") else None
        if host is not None:
            host.page().runJavaScript("document.body && document.body.dataset.ready === '1'",
                                      lambda value: ready.__setitem__("yes", bool(value)))
        if ready["yes"] and shown is not None:
            usable = (time.perf_counter() - began) * 1000
    gaps = heartbeat.take()
    opened[screen] = {"window on screen, ms": round(shown or -1), "page usable, ms": round(usable or -1),
                      "longest wait, ms": round(gaps[-1], 1) if gaps else None}
    wait(800)

measure("two windows open")
front = window.windows.window(window.windows.active)
corner = front.mapTo(window, front.rect().topLeft())
measure("dragging a window", drag=(corner.x() + 200, corner.y() + 18, corner.x() + 460, corner.y() + 138, 120))
wait(300)
pages = children(ME)

print(f"\nscreen {window.width()} x {window.height()}, {SECONDS:.0f} seconds each\n")
print(f"{'':<32}" + "".join(f"{row['what']:>20}" for row in rows))
for column in (c for c in rows[0] if c != "what"):
    print(f"{column:<32}" + "".join(f"{str(row[column]):>20}" for row in rows))
print()
for screen, times in opened.items():
    print(f"opening {screen:<10} " + ",  ".join(f"{k} {v}" for k, v in times.items()))
print(f"\nmemory: shell {memory_mib(ME):.0f} MiB, pages {sum(memory_mib(p) for p in pages):.0f} MiB in {len(pages)} processes")
if os.environ.get("PERF_JSON"):
    print(json.dumps({"rows": rows, "opened": opened}))
sys.stdout.flush()
os._exit(0)
