"""The sandbox an app runs in (docs/contract/APP-PACKAGE.md, "The sandbox an app runs in"), with bubblewrap: as the
person's account, in namespaces of its own (processes, network, IPC, host name), seeing only

    /usr, a few files of /etc        Blu AOS's, read-only
    /app                             the app's own files, read-only (APPS/<id>/<version>)
    /home/app                        its data folder, writable: the only place it keeps anything (DATA/<id>)
    /tmp                             its own, gone when it stops
    /files/<place>                   the person's folder, with files.read:<place> (read-only) or files.write:<place>
    /picked                          what the person handed it through the picker
    /run/bluaos/app.sock             its SDK socket (the broker's, bluaos/appsdk/broker.py)
    /run/bluaos/sdk                  the module bluaos_app (on its PYTHONPATH)
    the display                      X11, with a copy of the session's cookie (see app_cookie: untrusted clients get no typing)
    the network, sound, the camera   only with their access; the graphics chip, for drawing

`command()` is pure: what bwrap is given, from what the app has; `launch()` runs it. Nothing here decides access: the
grants come from the caller (the manifest and the person).
"""

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

APPS = Path("/var/lib/bluaos/apps")
SDK_PATH = Path("/usr/lib/bluaos/sdk")
REPO_SDK = Path(__file__).resolve().parents[1] / "sdk"
PLACES = ("Documents", "Downloads", "Pictures", "Music", "Videos", "Desktop")
ETC = ("fonts", "ssl", "ca-certificates", "localtime", "mime.types", "alternatives", "ld.so.cache", "gtk-3.0")


@dataclass
class AppRun:
    app_id: str
    folder: Path                    # APPS/<id>/<version>
    data: Path                      # the app's data folder (in the person's Home)
    socket: Path                    # its SDK socket, outside
    run: str                        # the entry, inside app/
    args: list = field(default_factory=list)
    access: set = field(default_factory=set)       # what it has now (listed, and granted where asked)
    home: Path = Path.home()
    picked: Path | None = None      # the picker's folder for it
    language: str = "en"
    version: str = ""
    display: str = ""               # DISPLAY
    xauthority: Path | None = None  # its copy of the session's X cookie
    pulse: Path | None = None       # PipeWire's pulse socket
    sdk: Path | None = None         # where bluaos_app is (Blu AOS's, or this repository's)


def window_name(app_id: str) -> str:
    """The WM_CLASS instance an app's windows carry: "bluapp." and its id."""
    return "bluapp." + "".join(c for c in app_id if c.isalnum() or c in "._-")[:100]


def command(app: AppRun, bwrap: str = "bwrap") -> list[str]:
    extra: dict[str, str] = {}      # set after --clearenv, with the rest (set before it, they were wiped: 7 Nov, the VM)
    a = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--hostname", "bluaos-app",
         "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
         "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
         "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/run/bluaos", "--dir", "/files"]
    for name in ETC:
        if Path("/etc", name).exists():
            a += ["--ro-bind", f"/etc/{name}", f"/etc/{name}"]
    if "network" in app.access:
        a += ["--share-net"]
        for name in ("resolv.conf", "hosts", "nsswitch.conf"):
            if Path("/etc", name).exists():
                a += ["--ro-bind", f"/etc/{name}", f"/etc/{name}"]
    a += ["--ro-bind", str(app.folder), "/app", "--bind", str(app.data), "/home/app",
          "--bind", str(app.socket), "/run/bluaos/app.sock"]
    sdk = app.sdk or (SDK_PATH if SDK_PATH.is_dir() else REPO_SDK)
    a += ["--ro-bind", str(sdk), "/run/bluaos/sdk"]
    for place in PLACES:
        source = app.home / place
        if not source.is_dir():
            continue
        if f"files.write:{place}" in app.access:
            a += ["--bind", str(source), f"/files/{place}"]
        elif f"files.read:{place}" in app.access:
            a += ["--ro-bind", str(source), f"/files/{place}"]
    if app.picked is not None and "files.pick" in app.access:
        a += ["--bind", str(app.picked), "/picked"]
    if app.display:
        number = app.display.split(":")[-1].split(".")[0]
        a += ["--ro-bind", f"/tmp/.X11-unix/X{number}", f"/tmp/.X11-unix/X{number}"]
        extra["DISPLAY"] = app.display
        if app.xauthority is not None:
            a += ["--ro-bind", str(app.xauthority), "/run/bluaos/Xauthority"]
            extra["XAUTHORITY"] = "/run/bluaos/Xauthority"
    if Path("/dev/dri").is_dir():
        a += ["--dev-bind", "/dev/dri", "/dev/dri"]                  # drawing; not the screen of anyone else
    if app.pulse is not None and ({"sound", "microphone"} & app.access):
        a += ["--ro-bind", str(app.pulse), "/run/bluaos/pulse"]
        extra["PULSE_SERVER"] = "unix:/run/bluaos/pulse"
    if "camera" in app.access:
        for device in sorted(Path("/dev").glob("video[0-9]*")):
            a += ["--dev-bind", str(device), str(device)]
    environment = {"HOME": "/home/app", "BLUAOS_SDK": "/run/bluaos/app.sock", "BLUAOS_APP_ID": app.app_id,
                   "BLUAOS_APP_VERSION": app.version, "BLUAOS_LANGUAGE": app.language,
                   "LANG": "bn_BD.UTF-8" if app.language == "bn" else "en_GB.UTF-8",
                   "PYTHONPATH": "/run/bluaos/sdk:/app/lib", "XDG_RUNTIME_DIR": "/tmp", "PATH": "/usr/bin:/bin",
                   "QT_QPA_PLATFORM": os.environ.get("BLUAOS_APP_QPA", "xcb"),
                   # Its windows' WM_CLASS instance: how the shell finds them and frames them (bluaos/system/xwindows.py).
                   "RESOURCE_NAME": window_name(app.app_id)}
    environment.update(extra)
    a += ["--clearenv"]
    for key, value in environment.items():
        a += ["--setenv", key, value]
    a += ["--chdir", "/app", "--", f"/app/{app.run.removeprefix('./')}", *[str(x) for x in app.args]]
    return a


def app_cookie(display: str, path: Path) -> Path | None:
    """The app's X cookie: the session's own for this display, copied as a wildcard entry (family ffff: any host name,
    since inside the sandbox the host name is "bluaos-app"). Not an "untrusted" one: the X SECURITY extension takes XKB
    away from untrusted clients and Qt then gets no typing at all (tested 7 Nov: an untrusted QLineEdit received nothing,
    a trusted one "abc"). So an app can see the screen as any X client can; files, network and other apps' data stay
    shut by bwrap. Keeping apps off each other's windows needs a nested display per app (later)."""
    xauth = shutil.which("xauth")
    if not xauth or not display:
        return None
    listed = subprocess.run([xauth, "nlist", display], capture_output=True, text=True)
    lines = [("ffff" + line[4:]) for line in listed.stdout.splitlines() if len(line) > 4]
    if listed.returncode != 0 or not lines:
        return None
    path.unlink(missing_ok=True)
    merged = subprocess.run([xauth, "-f", str(path), "nmerge", "-"], input="\n".join(lines) + "\n",
                            capture_output=True, text=True)
    if merged.returncode != 0 or not path.exists():
        return None
    os.chmod(path, 0o600)
    return path


PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL = 47, 4


def drop_ambient_capabilities() -> None:
    """In the app's process, before bwrap: no ambient capabilities. The shell's login session hands its processes
    CAP_WAKE_ALARM as an ambient capability, and bwrap refuses to start with any ("Unexpected capabilities but not
    setuid": the VM test of 1.2.35.9, 7 Nov, where Blu Docs installed but never opened). Nothing is added, only dropped."""
    import ctypes
    ctypes.CDLL(None, use_errno=True).prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0)


def launch(app: AppRun, bwrap: str = "bwrap", **popen) -> subprocess.Popen:
    app.data.mkdir(parents=True, exist_ok=True)
    os.chmod(app.data, 0o700)
    if app.picked is not None:
        app.picked.mkdir(parents=True, exist_ok=True)
    popen.setdefault("preexec_fn", drop_ambient_capabilities)
    return subprocess.Popen(command(app, bwrap), stdin=subprocess.DEVNULL, close_fds=True, start_new_session=True, **popen)
