"""Blu AOS's sound process (bluaos/sound.py), for real: GStreamer plays every format Music offers, pauses, seeks and
says where it is; it hears a sound and tells bass from mids from highs; and Music drives it end to end. Run where
GStreamer is there: the machine's own, or the copy unpacked (not installed) in ~/bluaos-build/tools/media-root on the
development laptop. Nothing is played aloud (fakesink, at the music's own pace)."""

import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import qt_support
from bluaos import sound
from bluaos.music import Library, MusicService, Root, Transport

ROOT = Path(__file__).resolve().parents[1]
TONES = Path(__file__).resolve().parent / "data" / "tones"
LOCAL = Path.home() / "bluaos-build/tools/media-root"


def gstreamer_env() -> dict | None:
    """The environment the sound process finds GStreamer in here, or None where there is none."""
    probe = "import gi; gi.require_version('Gst', '1.0'); from gi.repository import Gst; Gst.init(None); " \
            "import sys; sys.exit(0 if Gst.ElementFactory.find('playbin') and Gst.ElementFactory.find('avdec_aac') else 1)"
    if subprocess.run([sys.executable, "-c", probe], capture_output=True).returncode == 0:
        return {}
    if not (LOCAL / "usr/lib/x86_64-linux-gnu/girepository-1.0/Gst-1.0.typelib").exists():
        return None
    lib = LOCAL / "usr/lib/x86_64-linux-gnu"
    env = {"LD_LIBRARY_PATH": f"{lib}:{lib}/pulseaudio:{lib}/samba", "GI_TYPELIB_PATH": str(lib / "girepository-1.0"),
           "GST_PLUGIN_SYSTEM_PATH_1_0": f"{lib}/gstreamer-1.0:/usr/lib/x86_64-linux-gnu/gstreamer-1.0",
           "GST_PLUGIN_SCANNER_1_0": "/usr/lib/x86_64-linux-gnu/gstreamer1.0/gstreamer-1.0/gst-plugin-scanner",
           "GST_REGISTRY_1_0": str(Path(tempfile.gettempdir()) / "bluaos-tests-gst-registry.bin"),
           "PYTHONPATH": str(LOCAL / "usr/lib/python3/dist-packages")}
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, env={**os.environ, **env})
    return env if done.returncode == 0 else None


GST = gstreamer_env()


@unittest.skipIf(GST is None, "no GStreamer here")
class SoundProcessTests(unittest.TestCase):
    def setUp(self):
        env = {**os.environ, **GST, "BLUAOS_SOUND_SINK": "fakesink", "PYTHONUNBUFFERED": "1"}
        env.update(getattr(self, "extra_env", {}))
        self.process = subprocess.Popen([sys.executable, "-m", "bluaos.sound"], cwd=ROOT, env=env, text=True, bufsize=1,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._pending = b""
        self.addCleanup(self.stop)
        self.assertEqual(self.until("ready")[0]["formats"], list(sound.FORMATS))

    def stop(self):
        if self.process.poll() is None:
            self.send(do="quit")
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(5)
        for pipe in (self.process.stdin, self.process.stdout):
            if pipe and not pipe.closed:
                pipe.close()

    def send(self, **command):
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()

    def until(self, kind: str, timeout: float = 10.0) -> tuple[dict | None, list[dict]]:
        """What it says, a line at a time, until it says `kind`. Read straight from the pipe, the lines split here: a
        file's readline() keeps lines of its own that select() cannot see (two said at once, the second one waits)."""
        seen, end = [], time.monotonic() + timeout
        pending = getattr(self, "_pending", b"")
        while True:
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                said = json.loads(line)
                seen.append(said)
                if said["ev"] == kind:
                    self._pending = pending
                    return said, seen
            left = end - time.monotonic()
            if left <= 0:
                break
            ready, _, _ = select.select([self.process.stdout.fileno()], [], [], min(left, 0.2))
            if not ready:
                continue
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                break
            pending += chunk
        self._pending = pending
        return None, seen


class PlayingTests(SoundProcessTests):
    def test_every_format_music_offers_plays_to_its_end_with_its_tags_and_length(self):
        for kind in ("mp3", "m4a", "flac", "wav", "ogg"):
            with self.subTest(kind):
                self.send(do="play", path=str(TONES / f"tone.{kind}"), volume=0.8)
                ended, seen = self.until("ended", 8)
                self.assertIsNotNone(ended, [s["ev"] for s in seen])
                self.assertEqual([s for s in seen if s["ev"] == "error"], [])
                tags = [s for s in seen if s["ev"] == "tags"]
                self.assertEqual(tags[0]["title"], f"Tone in {kind}")
                self.assertEqual(len(tags), 1)                                  # said once, though streams repeat them
                durations = [s["duration"] for s in seen if s["ev"] == "position" and s["duration"]]
                self.assertAlmostEqual(durations[-1], 1.2, delta=0.15)

    def test_pause_seek_and_resume(self):
        self.send(do="play", path=str(TONES / "tone.flac"))
        self.until("playing")
        self.send(do="pause")
        self.assertIsNotNone(self.until("paused")[0])
        self.until("position", 1)                                              # where it paused
        self.send(do="seek", seconds=0.9)
        position, _ = self.until("position")
        self.assertAlmostEqual(position["position"], 0.9, delta=0.1)          # where it was asked, not a key frame
        started = time.monotonic()
        self.send(do="resume")
        self.assertIsNotNone(self.until("ended", 5)[0])
        self.assertLess(time.monotonic() - started, 1.5)                        # the rest only: 0.3 s

    def test_a_file_that_is_not_there_or_not_music_is_an_error_not_a_crash(self):
        self.send(do="play", path=str(TONES / "missing.mp3"))
        self.assertIsNotNone(self.until("error")[0])
        broken = Path(tempfile.mkdtemp()) / "broken.mp3"
        broken.write_bytes(b"not music at all" * 100)
        self.send(do="play", path=str(broken))
        self.assertIsNotNone(self.until("error", 8)[0])
        self.send(do="play", path=str(TONES / "tone.ogg"))                     # and it still plays what it can
        self.assertIsNotNone(self.until("ended", 8)[0])

    def test_it_goes_when_the_shell_goes(self):
        self.process.stdin.close()
        self.assertEqual(self.process.wait(5), 0)


class HearingTests(SoundProcessTests):
    def hear(self, frequency: int) -> dict:
        self.stop()
        self.extra_env = {"BLUAOS_SOUND_SOURCE": f"audiotestsrc wave=sine freq={frequency} volume=0.5 is-live=true"}
        self.setUp()
        self.send(do="listen", on=True)
        heard = []
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            said, _ = self.until("sound", 1)
            if said:
                heard.append(said)
        self.assertGreater(len(heard), 15)                                       # twenty times a second
        return heard[-1]

    def test_bass_mids_and_highs_are_told_apart(self):
        bass, mids, highs = self.hear(110), self.hear(1000), self.hear(4000)
        self.assertGreater(bass["low"], 0.5)
        self.assertEqual((bass["high"], mids["low"], mids["high"], highs["low"], highs["mid"]), (0.0, 0.0, 0.0, 0.0, 0.0))
        self.assertGreater(mids["mid"], 0.5)
        self.assertGreater(highs["high"], 0.5)
        for heard in (bass, mids, highs):
            self.assertGreater(heard["level"], 0.6)

    def test_listening_stops_with_calm_and_nothing_is_heard_until_asked(self):
        self.hear(440)
        self.send(do="listen", on=False)
        said, seen = self.until("sound", 2)
        quiet = [s for s in seen if s["ev"] == "sound"][-1]
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            more, _ = self.until("sound", 0.5)
            if more:
                quiet = more
        self.assertEqual((quiet["level"], quiet["low"], quiet["mid"], quiet["high"]), (0.0, 0.0, 0.0, 0.0))


# A voice, as far as a test tone goes: a 300 Hz tone 0.2 s long, every 0.4 s (a steady tone is a background now).
SPEAKING = ("audiotestsrc wave=ticks freq=300 volume=0.3 sine-periods-per-tick=60 tick-interval=400000000 "
            "apply-tick-ramp=true is-live=true")


class BothEarsTests(SoundProcessTests):
    """Siam's ASUS: the nucleus never moved with the Browser's sound. Now both ears open as soon as it listens, whatever
    plays; it says what it hears, through what, as whom; and an ear that fails is said, and tried again. The microphone's
    only once the person's switch allows it (1.1.18.0)."""

    def listen(self, output: str, microphone: str | None, seconds: float = 1.6,
               allowed: bool = True) -> tuple[list[dict], list[dict]]:
        self.stop()
        self.extra_env = {"BLUAOS_SOUND_SOURCE": output, **({"BLUAOS_SOUND_MIC": microphone} if microphone else {})}
        self.setUp()
        if allowed:
            self.send(do="microphone", on=True)
        self.send(do="listen", on=True)
        return self.hear_for(seconds)

    def hear_for(self, seconds: float) -> tuple[list[dict], list[dict]]:
        seen, end = [], time.monotonic() + seconds
        while time.monotonic() < end:
            said, more = self.until("never", 0.3)
            seen += more
        return [s for s in seen if s["ev"] == "sound"], [s for s in seen if s["ev"] == "hearing"]

    def test_the_microphone_moves_it_too_and_each_ear_says_how_loud(self):
        sounds, hearing = self.listen("audiotestsrc wave=silence is-live=true", SPEAKING, seconds=2.4)
        self.assertGreater(len(sounds), 25)                                         # twenty-five a second
        self.assertGreater(max(s["level"] for s in sounds), 0.6)                    # what the microphone hears shows
        self.assertGreater(max(s["voice"] for s in sounds), 0.6)                    # as a voice
        self.assertLess(sounds[-1]["out"], -90)                                     # and the computer is silent
        self.assertAlmostEqual(max(s["in"] for s in sounds if s["in"] is not None), -13.5, delta=2.0)   # a 0.3 sine
        told = hearing[-1]
        self.assertEqual((told["output"]["state"], told["input"]["state"]), ("on", "on"))
        self.assertTrue(told["user"])
        self.assertTrue(told["microphone"])
        self.assertEqual(told["output"]["floor"], round(sound.OUTPUT_FLOOR))        # the computer's: fixed
        self.assertLess(told["input"]["floor"], -40)                                # the microphone's: under the voice
        self.assertFalse(told["input"]["noise"])

    def test_the_microphone_is_not_heard_until_the_person_turns_it_on(self):
        """Siam: Blu AOS must not listen to the microphone all the time. Off (the default), its ear is never opened."""
        sounds, hearing = self.listen("audiotestsrc wave=silence is-live=true", SPEAKING, seconds=1.6, allowed=False)
        self.assertEqual((hearing[-1]["microphone"], hearing[-1]["input"]["state"]), (False, "off"))
        self.assertEqual({(s["level"], s["voice"], s["in"]) for s in sounds}, {(0.0, 0.0, None)})
        self.send(do="microphone", on=True)
        sounds, hearing = self.hear_for(2.0)
        self.assertEqual((hearing[-1]["microphone"], hearing[-1]["input"]["state"]), (True, "on"))
        self.assertGreater(max(s["voice"] for s in sounds), 0.6)
        self.send(do="microphone", on=False)
        told, _seen = self.until("hearing", 3)
        while told["input"]["state"] != "off":
            told, _seen = self.until("hearing", 3)
        self.assertFalse(told["microphone"])
        sounds, _hearing = self.hear_for(1.0)
        self.assertEqual({(s["voice"], s["in"]) for s in sounds[2:]}, {(0.0, None)})

    def test_a_microphone_that_sends_only_noise_never_moves_it(self):
        """Siam's ASUS: its broken microphone's bar moves in a quiet room, and the nucleus moved with it. Its steady
        background is learnt and ignored, and the gain never lifts what is under it."""
        sounds, hearing = self.listen("audiotestsrc wave=silence is-live=true",
                                      "audiotestsrc wave=white-noise volume=0.08 is-live=true", seconds=3.0)
        self.assertLess(max(s["in"] for s in sounds if s["in"] is not None), -20)       # it is heard, loudly
        self.assertEqual({(s["level"], s["voice"], s["beat"]) for s in sounds}, {(0.0, 0.0, 0.0)})
        noise = sorted(s["in"] for s in sounds if s["in"] is not None)[len(sounds) // 2]
        self.assertGreater(hearing[-1]["input"]["floor"], noise)                        # its floor is over it

    def test_an_ear_that_cannot_open_says_why_and_the_other_still_hears(self):
        sounds, hearing = self.listen("audiotestsrc wave=sine freq=110 volume=0.5 is-live=true",
                                      "nosuchsource-anywhere", seconds=1.2)
        told = hearing[-1]
        self.assertEqual(told["input"]["state"], "failed")
        self.assertTrue(told["input"]["error"])
        self.assertEqual(told["output"]["state"], "on")
        self.assertGreater(sounds[-1]["low"], 0.5)

    def test_an_ear_from_which_no_sound_comes_is_said_to_have_failed_not_left_starting(self):
        sounds, hearing = self.listen("audiotestsrc wave=silence is-live=true", "appsrc is-live=true format=time",
                                      seconds=sound.NOTHING_S + 2.5)
        told = hearing[-1]
        self.assertEqual((told["input"]["state"], told["input"]["error"]), ("failed", "no sound has come from it"))
        self.assertEqual(told["output"]["state"], "on")

    def test_what_it_hears_is_said_fifty_times_a_second(self):
        """Siam: it jumps within a few hundredths of a second of a sound. Each ear takes the sound in 10 ms pieces and
        measures every 20 ms, and what the nucleus is shown is said as each measurement comes: fifty a second."""
        self.assertLessEqual(sound.SOUND_NS, 20_000_000)
        for line in (sound.MONITOR, sound.MICROPHONE):
            self.assertIn("latency-time=10000", line)
        sounds, _hearing = self.listen("audiotestsrc wave=sine freq=220 volume=0.4 is-live=true", None, seconds=2.0)
        self.assertGreater(len(sounds), 70)                     # 2 s, less the ear's opening: about 85

    def test_in_silence_it_measures_and_says_little_and_the_first_sound_brings_it_back(self):
        """Its cost in silence was 13-18 % of a core on a Dell-sized machine: now, after QUIET_S with nothing to show,
        it measures ten times a second and says a line twice a second, and fifty a second come back with a sound."""
        once = ("audiotestsrc wave=ticks freq=200 volume=0.4 sine-periods-per-tick=60 tick-interval=4000000000 "
                "is-live=true")                                         # 0.3 s of tone, then 3.7 s of silence
        self.listen(once, None, seconds=0.0)
        lines, end = [], time.monotonic() + 9.5
        while time.monotonic() < end:
            _said, more = self.until("never", 0.05)
            lines += [(time.monotonic(), said) for said in more if said["ev"] == "sound"]
        moving = [at for at, said in lines if said["level"] > 0]
        tones = [moving[0]] + [later for earlier, later in zip(moving, moving[1:]) if later - earlier > 1.0]
        self.assertGreaterEqual(len(tones), 2)
        for tone in tones[1:]:
            ended = max(at for at in moving if at < tone)
            calm = [at for at, _said in lines if ended + sound.QUIET_S + 0.4 < at < tone - 0.1]
            self.assertLessEqual(len(calm), (tone - 0.5 - ended - sound.QUIET_S) / sound.QUIET_SAY_S + 2)
            back = [at for at, _said in lines if tone <= at < tone + 0.3]
            self.assertGreaterEqual(len(back), 8)                       # fifty a second again at once

    def test_listening_stopped_closes_both_and_says_so(self):
        self.listen("audiotestsrc wave=silence is-live=true", "audiotestsrc wave=silence is-live=true", seconds=0.8)
        self.send(do="listen", on=False)
        told, seen = self.until("hearing", 3)
        self.assertEqual((told["output"]["state"], told["input"]["state"]), ("off", "off"))


class AnalyserTests(unittest.TestCase):
    """What the nucleus is shown, from what each ear measures (sound.Analyser): no GStreamer needed."""

    @staticmethod
    def reading(rms: float, bass: float = -200.0, mids: float = -200.0, highs: float = -200.0) -> sound.Reading:
        return sound.Reading(rms, rms + 3.0, [bass, -200.0] + [mids] * 6 + [highs] * 24)

    def run_for(self, analyser, seconds: float, output=None, microphone=None, start: float = 100.0) -> list[dict]:
        frames, step = [], sound.SOUND_NS / 1e9
        for i in range(int(seconds / step)):
            out = output(i) if callable(output) else output
            mic = microphone(i) if callable(microphone) else microphone
            frames.append(analyser.frame(out, mic, start + i * step))
        return frames

    def test_a_sound_shows_in_the_first_measurement_of_it(self):
        """Nothing here waits: the first measurement of a sound after silence (20 ms of it) already shows the sound and
        its beat; the nucleus then eases toward it in 22 ms."""
        analyser = sound.Analyser()
        self.run_for(analyser, 2.0, output=self.reading(float("-inf")))
        first = analyser.frame(self.reading(-14.0, bass=-12.0, mids=-30.0), None, 102.0)
        self.assertGreater(first["level"], 0.5)
        self.assertGreater(first["low"], 0.5)
        self.assertGreater(first["beat"], 0.5)

    def test_silence_is_calm(self):
        frames = self.run_for(sound.Analyser(), 2.0, output=self.reading(float("-inf")))
        self.assertEqual({(f["level"], f["low"], f["mid"], f["high"], f["beat"]) for f in frames}, {(0, 0, 0, 0, 0)})
        self.assertIsNone(frames[-1]["out"])

    def test_quiet_sound_moves_it_clearly_louder_sound_more_and_a_near_silence_not_at_all(self):
        """Siam's ASUS: 1.1.15.0 barely moved. A quiet video and quiet music are lifted to move it clearly, loud music
        still more (1.1.14.0 made everything the same: full); what is hardly there is silence (a small gate)."""
        def settled(rms, mids):
            return self.run_for(sound.Analyser(), 4.0, output=self.reading(rms, mids=mids))[-1]
        quiet, very_quiet, loud = settled(-42.0, -45.0), settled(-50.0, -52.0), settled(-8.0, -10.0)
        self.assertGreater(quiet["level"], 0.5)
        self.assertGreater(very_quiet["level"], 0.45)
        self.assertGreater(loud["level"], quiet["level"] + 0.15)                 # louder is larger
        self.assertGreater(quiet["gain"], 1.4)                                    # by the gain, which loud sound has not
        self.assertEqual(loud["gain"], 1.0)
        self.assertEqual(settled(-67.0, -69.0)["level"], 0.0)                     # under the gate: still

    def test_the_bands_keep_their_balance(self):
        bassy = self.run_for(sound.Analyser(), 2.0, output=self.reading(-12.0, bass=-12.0, mids=-30.0, highs=-80.0))[-1]
        self.assertGreater(bassy["low"], 0.8)
        self.assertLess(bassy["mid"], bassy["low"] * 0.8)
        self.assertEqual(bassy["high"], 0.0)                     # more than 36 dB under the bass: spilt, not played

    def test_every_beat_is_caught(self):
        def kick(i):                                              # a kick every half second, quiet between
            return self.reading(-14.0 if i % 25 < 3 else -40.0, bass=-12.0 if i % 25 < 3 else -45.0, mids=-40.0)
        frames = self.run_for(sound.Analyser(), 6.0, output=kick)
        beats = [i for i, f in enumerate(frames) if f["beat"] > 0.5]
        onsets = sorted({i - i % 25 for i in beats})
        self.assertGreaterEqual(len(onsets), 11)                  # 12 kicks in 6 s: all of them, or all but the first
        self.assertTrue(all(i % 25 < 3 for i in beats))           # and only on them
        self.assertEqual(len(beats), len(onsets))                 # once each, not twice

    def test_a_quiet_song_has_its_beats_as_a_loud_one_does(self):
        def kick(louder):
            return lambda i: self.reading(-30.0 + louder if i % 25 < 3 else -50.0 + louder,
                                          bass=-28.0 + louder if i % 25 < 3 else -52.0 + louder, mids=-50.0 + louder)
        for louder in (0.0, 22.0):
            beats = [f["beat"] for f in self.run_for(sound.Analyser(), 4.0, output=kick(louder))]
            self.assertGreaterEqual(sum(1 for b in beats if b > 0.5), 7, louder)

    def test_speech_gives_onsets_and_moves_it_and_the_room_alone_is_calm(self):
        analyser = sound.Analyser()
        room = self.run_for(analyser, 8.0, microphone=self.reading(-52.0, mids=-55.0))
        self.assertLess(max(f["level"] for f in room[-50:]), 0.05)      # the room's own hum, once it is known
        def syllables(i):                                                # a speaking voice: syllables 4 a second
            return self.reading(-30.0 if i % 12 < 6 else -48.0, mids=-32.0 if i % 12 < 6 else -50.0)
        speech = self.run_for(analyser, 3.0, microphone=syllables, start=108.0)
        self.assertGreater(max(f["level"] for f in speech), 0.55)
        self.assertGreater(max(f["voice"] for f in speech), 0.55)                # said as a voice: the nucleolus answers it
        self.assertGreaterEqual(sum(1 for f in speech if f["beat"] > 0.2), 8)   # its syllables kick it
        self.assertLessEqual(max(f["beat"] for f in speech), sound.SYLLABLE)    # but send no shock ring: no beat of music


    def test_a_broken_microphone_never_moves_it_and_a_voice_over_it_still_does(self):
        """Siam's ASUS: a microphone that sends only noise in a quiet room (its bar always moving) moved the nucleus.
        Noise of every width, with crackles in it, is learnt within seconds and not one frame of it moves the nucleus
        after that, nor is it lifted by the gain; Settings is told it sends only noise; and a voice over it is heard."""
        import random
        for width in (2.0, 3.0, 5.0, 7.0):
            random.seed(int(width))
            def broken(_i):
                return self.reading(-20.0 if random.random() < 0.01 else random.gauss(-30.0, width))
            analyser = sound.Analyser()
            frames = self.run_for(analyser, 60.0, microphone=broken)
            self.assertEqual([f for f in frames[400:] if f["level"] or f["beat"] or f["voice"]], [], width)
            background = analyser.backgrounds["input"]
            self.assertTrue(background.noise, width)
            self.assertGreater(background.floor, -20.0, width)
            spoken = self.run_for(analyser, 3.0, start=160.0,
                                  microphone=lambda i: self.reading(-8.0) if i % 12 < 6 else broken(i))
            self.assertGreater(max(f["voice"] for f in spoken), 0.6, width)

    def test_a_long_talk_is_not_taken_for_the_room_and_the_floor_follows_the_room_down(self):
        import random
        random.seed(3)
        analyser = sound.Analyser()
        room = lambda _i: self.reading(random.gauss(-62.0, 1.0))                     # noqa: E731
        self.run_for(analyser, 12.0, microphone=room)
        self.assertLess(analyser.backgrounds["input"].floor, -50.0)
        self.assertFalse(analyser.backgrounds["input"].noise)                       # a quiet room is not noise
        talk = self.run_for(analyser, 40.0, start=112.0,                            # forty seconds without a pause
                            microphone=lambda i: self.reading(-30.0) if i % 12 < 6 else room(i))
        self.assertGreater(min(max(f["voice"] for f in talk[k:k + 50]) for k in range(0, len(talk), 50)), 0.5)
        self.run_for(analyser, 15.0, start=152.0, microphone=lambda i: self.reading(-36.0 + random.gauss(0, 1)))
        self.assertGreater(analyser.backgrounds["input"].floor, -36.0)              # a fan came on: it is learnt
        self.run_for(analyser, 6.0, start=167.0, microphone=room)                   # and went off
        self.assertLess(analyser.backgrounds["input"].floor, -50.0)

    def test_what_the_computer_plays_has_a_fixed_floor(self):
        analyser = sound.Analyser()
        self.run_for(analyser, 30.0, output=self.reading(-40.0, mids=-42.0))         # one steady note, for a long time
        self.assertEqual(analyser.backgrounds["output"].floor, sound.OUTPUT_FLOOR)
        self.assertGreater(analyser.frame(self.reading(-40.0, mids=-42.0), None, 131.0)["level"], 0.4)


@unittest.skipIf(GST is None, "no GStreamer here")
class MonitorLineTests(unittest.TestCase):
    def test_the_real_monitor_line_is_one_gstreamer_takes(self):
        # The tests hear their own test tone (BLUAOS_SOUND_SOURCE), so the line a real machine uses was never parsed:
        # 1.1.9.0 and 1.1.10.0 had a syntax error in it, and the nucleus never heard the computer's sound.
        probe = ("import gi; gi.require_version('Gst', '1.0'); from gi.repository import Gst; Gst.init(None); "
                 "from bluaos import sound; Gst.parse_launch(sound.monitor_description()); print('parsed')")
        done = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, **GST}, timeout=60)
        self.assertEqual(done.stdout.strip(), "parsed", done.stderr[-400:])
        self.assertIn("@DEFAULT_MONITOR@", sound.MONITOR)
        probe = probe.replace("sound.monitor_description()", "sound.monitor_description(sound.MICROPHONE, 'input')")
        done = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, **GST}, timeout=60)
        self.assertEqual(done.stdout.strip(), "parsed", done.stderr[-400:])       # and the microphone's
        self.assertIn("@DEFAULT_SOURCE@", sound.MICROPHONE)
        self.assertTrue(sound.monitor_description("audiotestsrc").startswith("audiotestsrc name=ear-source ! "))


class LoudnessTests(unittest.TestCase):
    def test_decibels_as_heard(self):
        self.assertEqual(sound.loudness(-90.0), 0.0)
        self.assertEqual(sound.loudness(float("-inf")), 0.0)
        self.assertEqual(sound.loudness(0.0), 1.0)
        self.assertAlmostEqual(sound.loudness(-30.0), 0.5)
        self.assertEqual(sound.bands([-10.0] + [-90.0] * 31), (sound.loudness(-10.0), 0.0, 0.0))
        self.assertEqual(sound.bands([-90.0, -10.0] + [-90.0] * 30), (0.0, 0.0, 0.0))      # the spill band: no one's


@unittest.skipIf(GST is None, "no GStreamer here")
class MusicEndToEndTests(qt_support.ConfigTestCase):
    def test_music_plays_a_folder_through_the_sound_process_to_its_end(self):
        saved = {k: os.environ.get(k) for k in [*GST, "BLUAOS_SOUND_SINK"]}
        os.environ.update(GST)
        os.environ["BLUAOS_SOUND_SINK"] = "fakesink"
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in saved.items()])
        folder = Path(tempfile.mkdtemp()) / "Music"
        folder.mkdir()
        for kind in ("mp3", "ogg"):
            shutil.copy(TONES / f"tone.{kind}", folder / f"{kind}.{kind}")
        transport = Transport()
        service = MusicService(Library(lambda: [Root("home", "Home", folder)]), transport)
        self.addCleanup(service.close)
        # What went to the sound process and what it said, in order. (Not the service's `changed`: it is said once for
        # several changes close together, and these tones are short: under load, a track's whole "loading, playing"
        # can fall inside one.)
        timeline = []
        send = transport.send
        transport.send = lambda what: (timeline.append(("play", Path(what["path"]).name)) if what.get("do") == "play"
                                       else None, send(what))[1]
        transport.said.connect(lambda said: timeline.append((said["ev"], "")) if said.get("ev") in ("playing", "ended")
                               else None)
        self.assertEqual(service.play_folder("home"), {"ok": True})
        self.assertTrue(qt_support.wait_until(lambda: service.state()["status"] == "stopped" and
                                              timeline.count(("ended", "")) >= 2, 15000), timeline)
        plays = [i for i, (what, _name) in enumerate(timeline) if what == "play"]
        self.assertEqual([timeline[i][1] for i in plays], ["mp3.mp3", "ogg.ogg"], timeline)  # the folder's order, once each
        # Each was playing after it was asked for, and both ended. (A track's "ended" is logged after the next one's
        # "play": the service hears it first, and asks for the next at once.)
        self.assertIn(("playing", ""), timeline[plays[0] + 1:plays[1]], timeline)
        self.assertIn(("playing", ""), timeline[plays[1] + 1:], timeline)
        self.assertEqual(timeline.count(("ended", "")), 2, timeline)
        self.assertEqual(service.state()["track"]["name"], "mp3.mp3")        # the end: back to the first, stopped
        self.assertEqual(service.state()["track"]["title"], "mp3")


if __name__ == "__main__":
    unittest.main()
