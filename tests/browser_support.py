"""A tiny local web server and a surface to drive, for the Browser's UI tests."""

import math
import struct
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import qt_support
from bluaos.browser import BrowserService
from bluaos.filesystem import DownloadSink
from bluaos.shell.browser_surface import BrowserSurface
from bluaos.stubs.browser import StubPolicySource, StubVaultSource

PAGES = {
    "/": ("text/html", b"<title>Home page</title><h1>home</h1>"),
    "/other": ("text/html", b"<title>Other page</title><h1>other</h1>"),
    "/login": ("text/html", b"<title>Sign in</title><form><input type=text id=u name=u>"
                            b"<input type=password id=p name=p></form>"),
    "/media": ("text/html", b"<title>Media</title><script>"
               b"window.result = 'pending';"
               b"function ask(){ navigator.geolocation.getCurrentPosition("
               b"() => window.result = 'granted', e => window.result = 'denied:' + e.code); }"
               b"</script>"),
    "/popup": ("text/html", b"<title>Popup</title><a id=l href='/other' target=_blank>x</a>"),
    "/dialogs": ("text/html", b"<title>Dialogs</title>"),
    "/file.bin": ("application/octet-stream", b"BINARY-CONTENT"),
    "/sound": ("text/html", b"<title>Sound</title><audio id=a src='/tone.wav' loop></audio>"),
}


def _tone() -> bytes:
    """Two seconds of a 440 Hz tone, as a WAV file: what a page plays."""
    rate, frames = 8000, b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 8000)))
                                  for i in range(16000))
    header = (b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
              + b"data" + struct.pack("<I", len(frames)))
    return header + frames


PAGES["/tone.wav"] = ("audio/wav", _tone())


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://localhost:%d/" % self.server.server_port)
            self.end_headers()
            return
        if path == "/redirect-blocked":
            self.send_response(302)
            self.send_header("Location", "https://www.facebook.com/")
            self.end_headers()
            return
        if path == "/download":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", 'attachment; filename="../report.bin"')
            self.send_header("Content-Length", "14")
            self.end_headers()
            self.wfile.write(b"BINARY-CONTENT")
            return
        kind, body = PAGES.get(path, ("text/html", b"<title>404</title>"))
        self.send_response(200 if path in PAGES else 404)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class WebServer:
    def __init__(self):
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_port
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def url(self, path: str = "/") -> str:
        return f"http://localhost:{self.port}{path}"

    def stop(self):
        self._server.shutdown()
        self._server.server_close()


class SurfaceCase(qt_support.ConfigTestCase):
    """A BrowserSurface on the stub sources, with a throwaway downloads folder."""

    @classmethod
    def setUpClass(cls):
        cls.web = WebServer()

    @classmethod
    def tearDownClass(cls):
        cls.web.stop()

    def setUp(self):
        super().setUp()
        self.vault = StubVaultSource()
        self.service = BrowserService(StubPolicySource(), self.vault)
        self.downloads = Path(tempfile.mkdtemp(prefix="bluaos-dl-"))
        self.surface = BrowserSurface(self.service, DownloadSink(self.downloads))
        self.surface.resize(900, 600)
        self.surface.show()   # a page that cannot be seen is not asked anything of

    def tearDown(self):
        self.surface.deleteLater()
        qt_support.settle(50)
        super().tearDown()

    def wait(self, predicate, what="condition"):
        self.assertTrue(qt_support.wait_until(predicate, 8000), f"{what} never became true")

    def active(self):
        return next(t for t in self.surface.state()["tabs"] if t["id"] == self.surface.state()["active"])

    def load(self, url):
        self.surface.navigate(url)
        self.wait(lambda: not self.active()["loading"] and self.active()["url"] == url, f"load {url}")
