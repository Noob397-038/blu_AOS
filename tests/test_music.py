"""Music (bluaos/music.py): the library is the person's own Music folders and nothing outside them; the queue, shuffle,
repeat, seek and volume behave as a music player's do; and what the sound process says is understood. The sound process
itself (bluaos/sound.py) is tried for real where GStreamer is there (test_sound.py)."""

import os
import tempfile
import unittest
from pathlib import Path

import qt_support
from PyQt6.QtCore import QObject, pyqtSignal

from bluaos import music, settings
from bluaos.music import Library, MusicService, Root


class FakeTransport(QObject):
    """The sound process, as the tests play it: what it is sent is kept, and the test says what it says."""
    said = pyqtSignal(dict)
    stopped = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.sent: list[dict] = []
        self.up = False

    def running(self) -> bool:
        return self.up

    def send(self, what: dict) -> None:
        self.up = True
        self.sent.append(what)

    def close(self) -> None:
        self.up = False

    def say(self, **said) -> None:
        self.said.emit(said)

    def last(self, kind: str) -> dict | None:
        return next((s for s in reversed(self.sent) if s.get("do") == kind), None)


def tunes(folder: Path, *names: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"ID3 not really music")
    return folder


class MusicCase(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        base = Path(tempfile.mkdtemp())
        self.home = tunes(base / "home" / "Music", "01 - Amar Sonar Bangla.mp3", "Ekla Cholo.flac", "notes.txt",
                          ".hidden.mp3")
        tunes(self.home / "Live", "Concert.ogg")
        self.files = tunes(base / "ssd" / "Music", "a.wav", "b.m4a", "c.aac", "d.oga", "e.opus")
        self.outside = tunes(base / "secret", "theirs.mp3")
        self.roots = [Root("home", "Home", self.home), Root("files", "BLU_FILES", self.files)]
        self.library = Library(lambda: list(self.roots))
        self.transport = FakeTransport()
        self.service = MusicService(self.library, self.transport)

    def track(self, root: str, path: str) -> str:
        return Library.track_id(root, path)

    def settle(self):
        qt_support.settle(music.CHANGED_MS + 60)


class LibraryTests(MusicCase):
    def test_a_folder_lists_its_folders_then_its_tracks_by_name_and_nothing_else(self):
        listing = self.library.list("home")
        self.assertTrue(listing["ok"])
        self.assertEqual([f["name"] for f in listing["folders"]], ["Live"])
        self.assertEqual([t["name"] for t in listing["tracks"]], ["01 - Amar Sonar Bangla.mp3", "Ekla Cholo.flac"])
        self.assertEqual([t["title"] for t in listing["tracks"]], ["Amar Sonar Bangla", "Ekla Cholo"])   # "01 - " goes
        self.assertEqual(self.library.list("home", "Live")["crumbs"], [{"name": "Live", "path": "Live"}])

    def test_every_format_asked_for_is_played(self):
        listing = self.library.list("files")
        self.assertEqual([t["format"] for t in listing["tracks"]], ["wav", "m4a", "aac", "oga", "opus"])
        self.assertTrue(all(music.playable(f"x.{kind}") for kind in ("mp3", "m4a", "aac", "flac", "wav", "ogg")))
        self.assertFalse(music.playable("x.exe") or music.playable("x.txt") or music.playable(".x.mp3"))

    def test_nothing_outside_the_music_folders_is_reached_by_any_path(self):
        os.symlink(self.outside, self.home / "elsewhere")
        os.symlink(self.outside / "theirs.mp3", self.home / "theirs.mp3")
        listing = self.library.list("home")
        self.assertNotIn("elsewhere", [f["name"] for f in listing["folders"]])
        self.assertNotIn("theirs.mp3", [t["name"] for t in listing["tracks"]])
        for path in ("../../secret", "elsewhere", "../secret/theirs.mp3"):
            self.assertEqual(self.library.list("home", path), {"ok": False, "error": "not_found"}, path)
        for track in (self.track("home", "theirs.mp3"), self.track("home", "../../secret/theirs.mp3"),
                      self.track("nowhere", "a.mp3"), self.track("home", ".hidden.mp3"), self.track("home", "notes.txt")):
            self.assertIsNone(self.library.track(track), track)
            self.assertEqual(self.service.play_track(track), {"ok": False, "error": "not_found"})
        self.assertEqual(self.transport.sent, [])

    def test_blu_files_is_offered_only_while_it_is_there(self):
        self.assertEqual([r["id"] for r in self.service.state()["roots"]], ["home", "files"])
        self.roots.pop()
        self.assertEqual([r["id"] for r in self.service.state()["roots"]], ["home"])
        self.assertEqual(self.library.list("files"), {"ok": False, "error": "not_found"})


class OwnTagsTests(MusicCase):
    """Siam's ASUS: titles came from the file names, "(www.SongsLover.com)" and all. A song's own tags say what it is
    called and who sings it; its name, cleaned, only when it has none."""

    def tagged(self, name: str, title: str, artist: str) -> str:
        from test_tags import AUDIO, id3_text, id3v2
        (self.home / name).write_bytes(id3v2(3, [("TIT2", id3_text(title, 1)), ("TPE1", id3_text(artist, 1))]) + AUDIO)
        return self.track("home", name)

    def test_the_listing_the_playing_track_and_what_comes_next_have_their_tags(self):
        first = self.tagged("01 - track01 (www.SongsLover.com).mp3", "Tum Hi Ho (www.SongsLover.com)", "Arijit Singh")
        self.tagged("02 - track02.mp3", "Kesariya", "Arijit Singh - www.Songs.PK")
        (self.home / "03 - Channa Mereya (www.SongsLover.com).mp3").write_bytes(b"no tags in this one")
        listing = self.library.list("home")
        rows = {t["name"]: (t["title"], t["artist"]) for t in listing["tracks"]}
        self.assertEqual(rows["01 - track01 (www.SongsLover.com).mp3"], ("Tum Hi Ho", "Arijit Singh"))
        self.assertEqual(rows["02 - track02.mp3"], ("Kesariya", "Arijit Singh"))
        self.assertEqual(rows["03 - Channa Mereya (www.SongsLover.com).mp3"], ("Channa Mereya", ""))
        self.service.play_track(first)
        state = self.service.state()                       # before the sound process says a thing: already its own
        self.assertEqual((state["track"]["title"], state["track"]["artist"]), ("Tum Hi Ho", "Arijit Singh"))
        self.assertEqual([t["title"] for t in state["next"]][:2], ["Kesariya", "Channa Mereya"])
        self.transport.say(ev="tags", title="Something else", album="Aashiqui 2 (www.SongsLover.com)")
        state = self.service.state()                       # GStreamer's reading fills in only what ours lacked
        self.assertEqual((state["track"]["title"], state["track"]["album"]), ("Tum Hi Ho", "Aashiqui 2"))


class PlayingTests(MusicCase):
    def test_a_track_plays_and_the_rest_of_its_folder_follows(self):
        first = self.track("home", "01 - Amar Sonar Bangla.mp3")
        self.assertEqual(self.service.play_track(first), {"ok": True})
        play = self.transport.last("play")
        self.assertTrue(play["path"].endswith("01 - Amar Sonar Bangla.mp3"))
        self.assertEqual(play["volume"], music.DEFAULT_VOLUME)
        self.assertEqual(self.service.state()["status"], "loading")
        self.transport.say(ev="playing", path=play["path"])
        self.transport.say(ev="tags", title="Amar Sonar Bangla", artist="Rabindranath Tagore")
        self.transport.say(ev="position", position=12.5, duration=180.0)
        state = self.service.state()
        self.assertEqual((state["status"], state["position"], state["duration"]), ("playing", 12.5, 180.0))
        self.assertEqual((state["track"]["title"], state["track"]["artist"], state["track"]["folder_name"]),
                         ("Amar Sonar Bangla", "Rabindranath Tagore", "Home"))
        self.assertEqual([t["title"] for t in state["next"]], ["Ekla Cholo"])
        self.transport.say(ev="ended")
        self.assertTrue(self.transport.last("play")["path"].endswith("Ekla Cholo.flac"))
        self.transport.say(ev="ended")                    # the last of the folder: the end, back to the first, stopped
        state = self.service.state()
        self.assertEqual((state["status"], state["track"]["name"]), ("stopped", "01 - Amar Sonar Bangla.mp3"))

    def test_pause_resume_and_play_pause_in_one(self):
        self.service.play_track(self.track("home", "Ekla Cholo.flac"))
        self.transport.say(ev="playing", path="x")
        self.assertEqual(self.service.toggle(), {"ok": True})
        self.assertEqual((self.transport.sent[-1], self.service.state()["status"]), ({"do": "pause"}, "paused"))
        self.service.toggle()
        self.assertEqual((self.transport.sent[-1], self.service.state()["status"]), ({"do": "resume"}, "playing"))
        self.assertEqual(MusicService(self.library, FakeTransport()).toggle(), {"ok": False, "error": "nothing"})

    def test_next_and_previous_and_previous_starts_a_track_again_once_into_it(self):
        self.service.play_folder("files")
        names = lambda: Path(self.transport.last("play")["path"]).name      # noqa: E731
        self.assertEqual(names(), "a.wav")
        self.service.next()
        self.assertEqual(names(), "b.m4a")
        self.transport.say(ev="playing", path="x")
        self.transport.say(ev="position", position=10.0, duration=100.0)
        self.service.previous()
        self.assertEqual(self.transport.sent[-1], {"do": "seek", "seconds": 0.0})       # from its start
        self.transport.say(ev="position", position=1.0, duration=100.0)
        self.service.previous()
        self.assertEqual(names(), "a.wav")
        self.service.previous()                             # nothing before the first: the first again
        self.assertEqual(names(), "a.wav")

    def test_repeat_all_goes_round_and_repeat_one_plays_the_track_again_when_it_ends(self):
        self.service.set_repeat("all")
        self.service.play_track(self.track("files", "e.opus"))
        self.transport.say(ev="ended")
        self.assertEqual(Path(self.transport.last("play")["path"]).name, "a.wav")
        self.service.set_repeat("one")
        self.transport.say(ev="ended")
        self.assertEqual(Path(self.transport.last("play")["path"]).name, "a.wav")      # again
        self.service.next()                                                           # Next still goes on
        self.assertEqual(Path(self.transport.last("play")["path"]).name, "b.m4a")
        self.assertEqual(self.service.set_repeat("sometimes"), {"ok": False, "error": "invalid"})

    def test_shuffle_plays_every_track_once_starting_with_the_one_chosen(self):
        self.service.set_shuffle(True)
        chosen = self.track("files", "c.aac")
        self.service.play_track(chosen)
        played = [Path(self.transport.last("play")["path"]).name]
        for _ in range(4):
            self.transport.say(ev="ended")
            played.append(Path(self.transport.last("play")["path"]).name)
        self.assertEqual(played[0], "c.aac")
        self.assertEqual(sorted(played), ["a.wav", "b.m4a", "c.aac", "d.oga", "e.opus"])
        self.service.set_shuffle(False)                     # back in the folder's order, from where it is
        self.assertEqual(self.service.state()["track"]["name"], played[-1])

    def test_seek_is_kept_inside_the_track_and_the_volume_is_remembered(self):
        self.service.play_track(self.track("home", "Ekla Cholo.flac"))
        self.transport.say(ev="playing", path="x")
        self.transport.say(ev="position", position=1.0, duration=200.0)
        self.service.seek(500)
        self.assertEqual(self.transport.sent[-1], {"do": "seek", "seconds": 199.5})
        self.service.seek(-5)
        self.assertEqual(self.transport.sent[-1], {"do": "seek", "seconds": 0.0})
        self.service.set_volume(1.7)
        self.assertEqual(self.transport.sent[-1], {"do": "volume", "value": 1.0})
        self.service.set_volume(0.35)
        self.service.set_shuffle(True)
        self.service.set_repeat("all")
        again = MusicService(self.library, FakeTransport())
        self.assertEqual((again.volume, again.shuffle, again.repeat), (0.35, True, "all"))

    def test_a_track_that_will_not_play_is_passed_over_and_a_folder_of_them_stops(self):
        self.service.play_folder("files")
        self.transport.say(ev="error", path="/x/a.wav", message="no decoder")
        self.assertEqual(Path(self.transport.last("play")["path"]).name, "b.m4a")
        self.assertEqual(self.service.state()["error"], "unplayable")
        for _ in range(5):
            self.transport.say(ev="error", path="/x/whatever", message="no decoder")
        self.assertEqual(self.service.state()["status"], "stopped")
        plays = len([s for s in self.transport.sent if s.get("do") == "play"])
        self.assertLessEqual(plays, 5)                     # each tried once, then it gives up

    def test_the_sound_process_going_stops_what_played_and_it_comes_back_when_asked(self):
        self.service.play_track(self.track("home", "Ekla Cholo.flac"))
        self.transport.say(ev="playing", path="x")
        self.transport.up = False
        self.transport.stopped.emit()
        self.assertEqual(self.service.state()["status"], "stopped")
        self.service.toggle()
        self.assertTrue(self.transport.last("play")["path"].endswith("Ekla Cholo.flac"))

    def test_changes_are_said_once_for_several_at_once(self):
        said = []
        self.service.changed.connect(lambda: said.append(1))
        self.service.play_track(self.track("home", "Ekla Cholo.flac"))
        self.transport.say(ev="playing", path="x")
        self.transport.say(ev="position", position=0.5, duration=10.0)
        self.assertTrue(qt_support.wait_until(lambda: said, 3000))     # a loaded machine can be late with the timer
        qt_support.settle(music.CHANGED_MS * 3)
        self.assertEqual(len(said), 1)


class HearingTests(MusicCase):
    def test_the_computers_sound_is_heard_only_while_asked_and_said_as_it_comes(self):
        heard = []
        self.service.sound.connect(lambda *values: heard.append(values))
        self.service.listen(True)
        self.assertEqual(self.transport.sent, [{"do": "microphone", "on": False}, {"do": "listen", "on": True}])
        self.service.listen(True)                                            # once is enough
        self.assertEqual(len(self.transport.sent), 2)
        self.transport.say(**{"ev": "sound", "level": 0.5, "low": 0.8, "mid": 0.2, "high": 2.0, "beat": 0.7,
                              "out": -23.4, "in": None})
        self.assertEqual(heard[-1], (0.5, 0.8, 0.2, 1.0, 0.7, 0.0, 0.5))    # never more than 1; no energy said: the level
        self.assertEqual(self.service.heard()["levels"], {"out": -23.4, "in": None})
        self.service.listen(False)
        self.assertEqual(self.transport.sent[-1], {"do": "listen", "on": False})
        self.assertEqual(heard[-1], (0.0,) * 7)                             # calm at once
        self.assertEqual(self.service.heard()["levels"], {"out": None, "in": None})

    def test_settings_is_given_what_the_nucleus_is_given_its_gain_and_a_beat_for_a_fifth_of_a_second(self):
        self.service.listen(True)
        self.transport.say(**{"ev": "sound", "level": 0.68, "low": 0.5, "mid": 0.3, "high": 0.2, "beat": 0.9,
                              "gain": 1.6, "out": -30.0, "in": None})
        self.assertEqual(self.service.heard()["nucleus"], {"level": 0.68, "gain": 1.6, "beat": True})
        self.service._beat_at -= 0.25
        self.assertFalse(self.service.heard()["nucleus"]["beat"])
        self.service.listen(False)
        self.assertEqual(self.service.heard()["nucleus"], {"level": 0.0, "gain": 1.0, "beat": False})

    def test_heard_while_anyone_wants_it_the_nucleus_or_settings(self):
        self.service.listen(True, "nucleus")
        self.service.listen(True, "settings")
        self.service.listen(False, "nucleus")                                # Settings still shows its levels
        self.assertEqual(self.transport.sent, [{"do": "microphone", "on": False}, {"do": "listen", "on": True}])
        self.service.listen(False, "settings")
        self.assertEqual(self.transport.sent[-1], {"do": "listen", "on": False})

    def test_the_microphone_is_heard_only_once_the_switch_allows_it(self):
        """Off (the default), the sound process is told so before it listens, and never opens the microphone's ear."""
        self.service.allow_microphone(False)
        self.assertEqual(self.transport.sent, [])                           # nothing to say: it is not running
        self.service.listen(True)
        self.assertEqual(self.transport.sent[0], {"do": "microphone", "on": False})
        self.service.allow_microphone(True)
        self.assertEqual(self.transport.sent[-1], {"do": "microphone", "on": True})
        self.service.allow_microphone(True)                                  # said once
        self.assertEqual(sum(1 for said in self.transport.sent if said["do"] == "microphone"), 2)
        self.transport.say(ev="ready", formats=[])                          # started again: told again, before listening
        self.assertEqual(self.transport.sent[-2:], [{"do": "microphone", "on": True}, {"do": "listen", "on": True}])

    def test_what_is_heard_through_what_as_whom_is_kept_for_settings(self):
        self.service.listen(True)
        self.transport.say(ev="hearing", user="blu", server="PulseAudio (on PipeWire 1.4.7)",
                           output={"state": "on", "device": "alsa_output.pci.analog-stereo.monitor", "error": ""},
                           input={"state": "failed", "device": "", "error": "no such device"})
        heard = self.service.heard()
        self.assertEqual((heard["user"], heard["output"]["state"], heard["input"]["error"]),
                         ("blu", "on", "no such device"))
        self.transport.stopped.emit()                                       # the sound process went: nothing is known
        self.assertNotIn("user", self.service.heard())

    def test_listening_never_starts_music_and_a_monitor_that_fails_is_no_track_error(self):
        self.service.listen(True)
        self.transport.say(ev="error", path="", message="cannot hear the computer's sound")
        self.assertEqual((self.service.state()["status"], self.service.state()["error"]), ("stopped", ""))
        self.assertFalse([s for s in self.transport.sent if s.get("do") == "play"])


if __name__ == "__main__":
    unittest.main()
