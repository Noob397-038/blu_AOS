"""The app's sandbox (bluaos/appsandbox.py): what bwrap is given for what the app has, and a real run on this machine
(bubblewrap, as the person's account): only its own folders, no network without the access, its SDK socket working."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bluaos import appsandbox
from bluaos.appsdk import broker, standin

PROBE = """#!/usr/bin/env python3
import os, socket
print("home", sorted(os.listdir("/home")))
print("files", sorted(os.listdir("/files")))
print("outside", os.path.exists("/var/lib/blu") or os.path.exists(os.environ.get("OUTSIDE", "/nonexistent")))
try:
    socket.create_connection(("127.0.0.1", 9), timeout=1)
except OSError as error:
    print("loopback", type(error).__name__)
import bluaos_app
app = bluaos_app.connect()
print("sdk", app.welcome["sdk"])
app.bye()
"""


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sbx-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        for place in ("Documents", "Pictures"):
            (self.home / place).mkdir()

    def run_for(self, access):
        return appsandbox.command(appsandbox.AppRun("com.oceanblu.x", Path("/apps/x/1.0.0"), Path("/data/x"),
                                                    Path("/run/x.sock"), "bin/x", access=set(access), home=self.home))

    def pairs(self, argv, flag):
        return [(argv[i + 1], argv[i + 2]) for i, a in enumerate(argv) if a == flag]

    def test_only_what_is_granted_is_bound(self):
        argv = self.run_for(["files.read:Documents", "files.write:Pictures"])
        self.assertIn((str(self.home / "Documents"), "/files/Documents"), self.pairs(argv, "--ro-bind"))
        self.assertIn((str(self.home / "Pictures"), "/files/Pictures"), self.pairs(argv, "--bind"))
        self.assertNotIn("--share-net", argv)
        self.assertEqual(argv[1], "--unshare-all")
        self.assertIn(("/apps/x/1.0.0", "/app"), self.pairs(argv, "--ro-bind"))
        self.assertIn(("/data/x", "/home/app"), self.pairs(argv, "--bind"))
        self.assertEqual(argv[-1], "/app/bin/x")

    def test_network_sound_and_the_environment(self):
        app = appsandbox.AppRun("com.oceanblu.x", Path("/a"), Path("/d"), Path("/s"), "bin/x", access={"network", "sound"},
                                pulse=Path("/run/user/1000/pulse/native"), language="bn", version="1.2.3")
        argv = appsandbox.command(app)
        self.assertIn("--share-net", argv)
        self.assertIn(("/run/user/1000/pulse/native", "/run/bluaos/pulse"), self.pairs(argv, "--ro-bind"))
        env = dict(self.pairs(argv, "--setenv"))
        self.assertEqual((env["BLUAOS_LANGUAGE"], env["BLUAOS_APP_VERSION"], env["LANG"]), ("bn", "1.2.3", "bn_BD.UTF-8"))
        self.assertIn("--clearenv", argv)
        no_sound = appsandbox.command(appsandbox.AppRun("x.y.z", Path("/a"), Path("/d"), Path("/s"), "bin/x",
                                                        pulse=Path("/p")))
        self.assertNotIn(("/p", "/run/bluaos/pulse"), self.pairs(no_sound, "--ro-bind"))


@unittest.skipUnless(shutil.which("bwrap"), "no bubblewrap here")
class RealRunTests(unittest.TestCase):
    def test_an_app_sees_only_its_own_and_reaches_its_broker(self):
        folder = Path(tempfile.mkdtemp(prefix="sbx-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "app/bin").mkdir(parents=True)
        (folder / "app/bin/probe").write_text(PROBE)
        (folder / "app/bin/probe").chmod(0o755)
        (folder / "home/Documents").mkdir(parents=True)
        (folder / "secret.txt").write_text("not the app's")
        sock = folder / "app.sock"
        server = broker.serve(str(sock), "com.oceanblu.probe", [], {}, standin.StandInBackend(say=lambda *_: None))
        self.addCleanup(server.close)
        app = appsandbox.AppRun("com.oceanblu.probe", folder / "app", folder / "data", sock, "bin/probe",
                                access={"files.read:Documents"}, home=folder / "home")
        process = appsandbox.launch(app, stdout=subprocess.PIPE, text=True)
        out, _ = process.communicate(timeout=60)
        self.assertEqual(process.returncode, 0, out)
        self.assertIn("home ['app']", out)
        self.assertIn("files ['Documents']", out)
        self.assertIn("outside False", out)
        self.assertIn("sdk 1", out)


if __name__ == "__main__":
    unittest.main()


class NoCapabilitiesTests(unittest.TestCase):
    """bwrap refuses to start with any capability; the shell's session hands its processes CAP_WAKE_ALARM as an ambient
    one (VM test of 1.2.35.9, 7 Nov: Blu Docs installed, never opened). The app's process drops every ambient capability
    before bwrap runs."""

    def test_launch_drops_ambient_capabilities_before_bwrap(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from bluaos import appsandbox
        asked = []
        with mock.patch("ctypes.CDLL") as cdll:
            cdll.return_value.prctl.side_effect = lambda *a: asked.append(a) or 0
            appsandbox.drop_ambient_capabilities()
        self.assertEqual(asked, [(47, 4, 0, 0, 0)])
        root = Path(tempfile.mkdtemp())
        run = appsandbox.AppRun("com.example.x", root / "app", root / "data", root / "s.sock", "run", [], access=set(),
                                home=root, picked=None, language="en", version="1", display="", xauthority=None,
                                pulse=None)
        with mock.patch("subprocess.Popen") as popen:
            appsandbox.launch(run)
        self.assertIs(popen.call_args.kwargs["preexec_fn"], appsandbox.drop_ambient_capabilities)
        # And it really runs in a child: a process started this way has no ambient capabilities.
        import subprocess
        out = subprocess.run(["grep", "CapAmb", "/proc/self/status"], capture_output=True, text=True,
                             preexec_fn=appsandbox.drop_ambient_capabilities).stdout
        self.assertEqual(out.split()[-1], "0000000000000000")


class DisplayTests(unittest.TestCase):
    """VM test of 1.2.36.10 (7 Nov): DISPLAY and XAUTHORITY were set before --clearenv and wiped, so every app failed
    with "could not connect to display"; then the cookie, made for the machine's host name, did not match inside the
    sandbox (host name "bluaos-app")."""

    def test_the_display_and_sound_survive_clearenv(self):
        from pathlib import Path
        from bluaos import appsandbox
        run = appsandbox.AppRun("x", Path("/tmp"), Path("/tmp/d"), Path("/tmp/s"), "run", [], access={"sound"},
                                display=":0", xauthority=Path("/tmp/c"), pulse=Path("/tmp/p"))
        cmd = appsandbox.command(run)
        after = cmd[cmd.index("--clearenv"):]
        before = cmd[:cmd.index("--clearenv")]
        for name, value in (("DISPLAY", ":0"), ("XAUTHORITY", "/run/bluaos/Xauthority"),
                            ("PULSE_SERVER", "unix:/run/bluaos/pulse")):
            self.assertIn(["--setenv", name, value], [after[i:i + 3] for i in range(len(after) - 2)], name)
            self.assertNotIn(name, before, name)

    def test_the_apps_cookie_matches_any_host_name(self):
        import shutil, subprocess, tempfile
        from pathlib import Path
        from bluaos import appsandbox
        if not shutil.which("xauth"):
            self.skipTest("no xauth")
        folder = Path(tempfile.mkdtemp())
        session = folder / "session"
        subprocess.run(["xauth", "-q", "-f", str(session), "add", ":7", ".", "0" * 32], check=True)
        import os
        old = os.environ.get("XAUTHORITY")
        os.environ["XAUTHORITY"] = str(session)
        try:
            cookie = appsandbox.app_cookie(":7", folder / "app")
        finally:
            if old is None:
                os.environ.pop("XAUTHORITY")
            else:
                os.environ["XAUTHORITY"] = old
        listed = subprocess.run(["xauth", "-f", str(cookie), "nlist"], capture_output=True, text=True).stdout
        self.assertTrue(listed.startswith("ffff"), listed)
