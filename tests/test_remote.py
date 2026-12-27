"""scripts/remote.sh: Blu AOS on a virtual screen served by a real VNC server."""

import os
import shutil
import socket
import struct
import subprocess
import time
import unittest

import qt_support
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "remote.sh"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RemoteScriptTests(unittest.TestCase):
    def test_script_is_executable_and_parses(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        subprocess.run(["sh", "-n", str(SCRIPT)], check=True)

    def test_readme_documents_it(self):
        readme = (ROOT / "README.md").read_text()
        for needle in ("scripts/remote.sh", "ssh -L", "tigervnc-standalone-server"):
            self.assertIn(needle, readme)

    def test_without_a_vnc_server_it_says_how_to_get_one(self):
        env = {"PATH": "/nonexistent", "HOME": "/nonexistent"}
        result = subprocess.run(["/bin/sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 1)
        self.assertIn("sudo apt install tigervnc-standalone-server", result.stderr)

    def test_bad_settings_are_refused(self):
        for key, value in (("BLUAOS_VNC_SIZE", "huge"), ("BLUAOS_VNC_PORT", "59;rm")):
            env = {**os.environ, key: value}
            result = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20)
            self.assertNotEqual(result.returncode, 0, key)

    @unittest.skipUnless(shutil.which("Xtigervnc") or shutil.which("Xvnc"), "no VNC server installed")
    def test_serves_the_shell_to_a_modern_vnc_client_on_localhost_only(self):
        port = free_port()
        env = {**os.environ, "BLUAOS_VNC_PORT": str(port), "BLUAOS_VNC_DISPLAY": f":{60 + port % 30}",
               "BLUAOS_VNC_SIZE": "1024x640", "QT_QPA_PLATFORM": "xcb"}
        proc = subprocess.Popen(["sh", str(SCRIPT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            deadline = time.time() + 30
            conn = None
            while time.time() < deadline and conn is None:
                try:
                    conn = socket.create_connection(("127.0.0.1", port), 1)
                except OSError:
                    time.sleep(0.3)
            self.assertIsNotNone(conn, "VNC server never accepted a connection")
            with conn:
                self.assertTrue(conn.recv(12).startswith(b"RFB 003."))
                conn.sendall(b"RFB 003.008\n")              # what TigerVNC Viewer speaks
                count = conn.recv(1)[0]
                self.assertIn(1, conn.recv(count))              # "none" is offered
                conn.sendall(b"\x01")
                self.assertEqual(struct.unpack(">I", conn.recv(4))[0], 0)
                conn.sendall(b"\x01")
                width, height = struct.unpack(">HH", conn.recv(4))
                self.assertEqual((width, height), (1024, 640))
            # listening on this machine only
            listening = subprocess.run(["ss", "-ltn"], capture_output=True, text=True).stdout
            lines = [l for l in listening.splitlines() if f":{port} " in l or l.rstrip().endswith(f":{port}")]
            self.assertTrue(lines)
            self.assertFalse(any(("0.0.0.0:" + str(port)) in l or ("*:" + str(port)) in l for l in lines), lines)
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    unittest.main()
