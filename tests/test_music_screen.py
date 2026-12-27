"""The Music app's screen end to end (screens/music/index.html, MusicBridge), over real folders and a stand-in sound
process; and the dock's Music panel and the media keys."""

import json
import tempfile
import unittest
from pathlib import Path

import qt_support
from app_screen import ScreenTestCase
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication

from bluaos import i18n
from bluaos.bridge import MusicBridge
from bluaos.music import Library, MusicService, Root
from bluaos.shell.home import MusicArea
from test_music import FakeTransport, tunes


class MusicScreenTests(ScreenTestCase):
    SCREEN = "music"

    def make_bridge(self):
        base = Path(tempfile.mkdtemp())
        self.home = tunes(base / "home" / "Music", "01 - Amar Sonar Bangla.mp3", "Ekla Cholo.flac")
        tunes(self.home / "Live", "Concert.ogg")
        self.files = tunes(base / "ssd" / "Music", "Highway.m4a")
        self.roots = [Root("home", "Home", self.home), Root("files", "BLU_FILES", self.files)]
        self.transport = FakeTransport()
        self.service = MusicService(Library(lambda: list(self.roots)), self.transport)
        return "music", MusicBridge(self.service, self.keeper, self.prefs)

    def rows(self, kind="track") -> list[str]:
        return self.texts(f'#list .row[data-kind="{kind}"] .name')

    def settled(self):
        qt_support.settle(250)

    def root_crumb(self) -> list[str]:
        """The trail's first crumb, word by word (a chevron between: one separator, as between folders)."""
        return self.q("[...document.querySelector('#crumbs button').childNodes].filter(n => n.nodeType === 3)"
                      ".map(n => n.textContent)")

    def test_home_and_blu_files_are_where_music_is_and_a_folder_lists_folders_then_tracks(self):
        self.assertEqual(self.text("title"), "Music")
        self.assertEqual(self.q("[...document.querySelectorAll('#roots button')].map(b => b.dataset.root)"), ["home", "files"])
        self.assertEqual(self.rows("folder"), ["Live"])
        self.assertEqual(self.rows(), ["Amar Sonar Bangla", "Ekla Cholo"])
        self.assertEqual(self.root_crumb(), ["Home", "Music"])
        self.assertEqual(self.q("document.querySelectorAll('#crumbs button .sep').length"), 1)
        self.click('#list .row[data-kind="folder"]')
        self.assertTrue(self.until("document.querySelectorAll('#crumbs button').length === 2"))
        self.assertEqual(self.rows(), ["Concert"])
        self.click("#up")
        self.assertTrue(self.until("document.querySelectorAll('#crumbs button').length === 1"))
        self.click('#roots button[data-root="files"]')
        self.assertTrue(self.until("document.querySelector('#crumbs button').textContent === 'BLU_FILESMusic'"))
        self.assertEqual(self.rows(), ["Highway"])

    def test_a_track_chosen_plays_and_what_plays_is_shown_with_its_controls(self):
        self.click('#list .row[data-kind="track"]')
        self.assertTrue(qt_support.wait_until(lambda: self.transport.last("play") is not None))
        self.assertTrue(self.transport.last("play")["path"].endswith("01 - Amar Sonar Bangla.mp3"))
        self.transport.say(ev="playing", path="x")
        self.transport.say(ev="tags", title="Amar Sonar Bangla", artist="Rabindranath Tagore")
        self.transport.say(ev="position", position=65.0, duration=200.0)
        self.assertTrue(self.until("document.getElementById('now-title').textContent === 'Amar Sonar Bangla'"))
        self.assertIn("Rabindranath Tagore", self.text("now-where"))
        self.assertEqual((self.text("at"), self.text("length")), ("1:05", "3:20"))
        self.assertTrue(self.q("document.querySelector('#list .row.playing .name').textContent === 'Amar Sonar Bangla'"))
        self.assertTrue(self.q("document.getElementById('art').classList.contains('on')"))         # the disc turns
        self.assertEqual(self.q("document.getElementById('toggle').title"), "Pause")
        self.assertEqual(self.texts("#upnext li span:last-child"), ["Ekla Cholo"])
        self.click("#toggle")
        self.assertTrue(qt_support.wait_until(lambda: self.transport.sent[-1] == {"do": "pause"}))
        self.click("#next")
        self.assertTrue(qt_support.wait_until(lambda: self.transport.last("play")["path"].endswith("Ekla Cholo.flac")))

    def test_play_all_shuffle_repeat_volume_and_seek_reach_the_player(self):
        self.click("#play-all")
        self.assertTrue(qt_support.wait_until(lambda: self.transport.last("play") is not None))
        self.transport.say(ev="playing", path="x")
        self.transport.say(ev="position", position=10.0, duration=100.0)
        self.click("#repeat")
        self.assertTrue(qt_support.wait_until(lambda: self.service.repeat == "all"))
        self.click("#repeat")
        self.assertTrue(qt_support.wait_until(lambda: self.service.repeat == "one"))
        self.assertTrue(self.until("document.getElementById('repeat').title === 'Repeat: this track'"))
        self.click("#shuffle")
        self.assertTrue(qt_support.wait_until(lambda: self.service.shuffle))
        self.assertTrue(self.until("document.getElementById('shuffle').getAttribute('aria-pressed') === 'true'"))
        self.q("(() => { const v = document.getElementById('volume'); v.value = 40; v.dispatchEvent(new Event('input')); })()")
        self.assertTrue(qt_support.wait_until(lambda: abs(self.service.volume - 0.4) < 1e-6))
        self.assertTrue(self.until("document.getElementById('seek').max === '100'"))     # the track's length is known
        self.q("(() => { const s = document.getElementById('seek'); s.value = 42; s.dispatchEvent(new Event('input'));"
               " s.dispatchEvent(new Event('change')); })()")
        self.assertTrue(qt_support.wait_until(lambda: {"do": "seek", "seconds": 42.0} in self.transport.sent), self.transport.sent)
        plays = len([c for c in self.transport.sent if c["do"] == "play"])
        self.click("#shuffle-all")
        self.assertTrue(qt_support.wait_until(lambda: len([c for c in self.transport.sent if c["do"] == "play"]) == plays + 1))
        self.assertTrue(self.service.shuffle)

    def test_blu_files_pulled_out_goes_and_the_screen_goes_home(self):
        self.click('#roots button[data-root="files"]')
        self.assertTrue(self.until("document.querySelector('#crumbs button').textContent === 'BLU_FILESMusic'"))
        self.roots.pop()
        self.service.set_volume(0.5)                         # anything that is said: the screen hears the change
        self.assertTrue(self.until("document.querySelectorAll('#roots button').length === 1"))
        self.assertTrue(self.until("document.querySelector('#crumbs button').textContent === 'HomeMusic'"))

    def test_an_empty_music_folder_says_how_to_fill_it(self):
        for path in self.home.rglob("*"):
            if path.is_file():
                path.unlink()
        (self.home / "Live").rmdir()
        self.q("go('home', '').then(() => 0)")
        self.assertTrue(self.until("document.querySelector('#list .empty') !== null"))
        self.assertIn("No music here yet", self.q("document.getElementById('list').textContent"))
        self.assertIn("mp3, m4a, flac, wav or ogg", self.q("document.getElementById('list').textContent"))
        self.assertTrue(self.q("document.getElementById('play-all').disabled"))
        self.assertEqual(self.text("now-title"), "Nothing playing")

    def test_bangla(self):
        self.prefs.set_language("bn")
        self.assertTrue(self.until(f"document.getElementById('title').textContent === {i18n.tr('music.title', 'bn')!r}"))
        self.assertEqual(self.root_crumb(), [i18n.tr("music.root.home", "bn"), "Music"])


class DockAndKeysTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.area = MusicArea()
        self.area.resize(420, 150)
        self.area.show()
        self.asked = []
        self.area.control.connect(self.asked.append)
        self.area.open_asked.connect(lambda: self.asked.append("open"))

    def tearDown(self):
        self.area.deleteLater()
        super().tearDown()

    def click(self, point: QPointF) -> None:
        for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            QApplication.sendEvent(self.area, QMouseEvent(kind, point, self.area.mapToGlobal(point), Qt.MouseButton.LeftButton,
                                                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    def test_with_nothing_playing_it_says_so_and_a_press_opens_music(self):
        self.area.grab()                                             # painted: its buttons are where they are drawn
        self.assertEqual(self.area.accessibleName(), "Music")
        self.click(self.area._buttons["toggle"].center())
        self.click(QPointF(30, 120))
        self.assertEqual(self.asked, ["open", "open"])

    def test_with_a_track_its_buttons_play_pause_and_go_on_and_elsewhere_opens_music(self):
        self.area.set_music({"status": "playing", "position": 30.0, "duration": 120.0,
                             "track": {"title": "Ekla Cholo", "artist": "Tagore", "folder_name": "Home", "id": "home|x"}})
        self.area.grab()
        self.assertEqual(self.area.accessibleName(), "Music: Ekla Cholo")
        for name in ("previous", "toggle", "next"):
            self.click(self.area._buttons[name].center())
        self.click(QPointF(200, 20))
        self.assertEqual(self.asked, ["previous", "toggle", "next", "open"])

    def test_the_media_keys_are_musics_whatever_has_the_keyboard(self):
        from bluaos.shell.window import MEDIA_KEYS, ShellWindow
        window = ShellWindow()
        self.addCleanup(window.leave)
        done = []
        window.music_control = lambda what: done.append(what) or {"ok": True}
        for key in (Qt.Key.Key_MediaTogglePlayPause, Qt.Key.Key_MediaNext, Qt.Key.Key_MediaPrevious, Qt.Key.Key_MediaStop):
            handled = window.eventFilter(window, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            self.assertTrue(handled)
        self.assertEqual(done, ["toggle", "next", "previous", "stop"])
        self.assertEqual(MEDIA_KEYS[Qt.Key.Key_MediaPlay], "toggle")

    def test_the_shells_music_is_home_s_music_folder_and_the_ssds_blu_files_while_it_is_there(self):
        from bluaos.filesystem import Volume
        from bluaos.shell.window import ShellWindow
        from bluaos.stubs.files import StubStorage, sample_home
        home = sample_home()
        storage = StubStorage(home, [Volume("/dev/sdb3", "BLU_FILES", "exfat", 1, 1, "own", str(home.parent), portable=True)])
        window = ShellWindow(storage_source=storage)
        self.addCleanup(window.leave)
        roots = window._music_roots()
        self.assertEqual([(r.id, r.path) for r in roots], [("home", home / "Music"), ("files", home.parent / "Music")])
        storage.shown.clear()
        self.assertEqual([r.id for r in window._music_roots()], ["home"])
        self.assertIn("music", [a.id for a in window.apps])


if __name__ == "__main__":
    unittest.main()
