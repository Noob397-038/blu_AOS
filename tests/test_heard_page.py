"""Settings › Sound's "What Blu AOS hears": live meters for the computer's sound and the microphone, their devices, and
as whom and through what they are heard, so a real machine shows whether its sound is heard at all (Siam's ASUS: the
nucleus never moved, and nothing said why)."""

import qt_support
from bluaos.bridge import SettingsBridge
from bluaos.preferences import Preferences
from bluaos.shell.screen_host import ScreenHost
from bluaos.timekeeper import TimeKeeper
from qt_support import eval_js as js


class FakeMusic:
    def __init__(self):
        self.asked: list[tuple[bool, str]] = []
        self.now = {"listening": False, "levels": {"out": None, "in": None}}

    def listen(self, on: bool, who: str = "nucleus") -> None:
        self.asked.append((on, who))

    def heard(self) -> dict:
        return dict(self.now)


HEARING = {"listening": True, "running": True, "user": "blu", "server": "PulseAudio (on PipeWire 1.4.7)",
           "default_output": "alsa_output.pci-0000_00_1f.3.analog-stereo",
           "default_input": "alsa_input.pci-0000_00_1f.3.analog-stereo",
           "output": {"state": "on", "device": "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor", "error": ""},
           "input": {"state": "on", "device": "alsa_input.pci-0000_00_1f.3.analog-stereo", "error": ""}}


class HeardPageTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.keeper.set_timezone("UTC")
        self.prefs = Preferences()
        self.music = FakeMusic()
        self.bridge = SettingsBridge(self.keeper, self.prefs, None)
        self.bridge.hear_with(self.music)
        self.host = ScreenHost()
        self.host.resize(1100, 760)
        self.host.expose("bluaos", self.bridge, {"settings"})
        self.host.show()
        self.host.load_screen("settings")
        self.page = self.host.page()
        self.assertTrue(qt_support.wait_until(lambda: js(self.page, "document.body?.dataset.ready === '1'")))

    def tearDown(self):
        self.bridge.watchSound(False)
        self.host.close()
        super().tearDown()

    def q(self, expression: str):
        return js(self.page, expression)

    def row(self, key: str) -> dict:
        return self.q(f"""(() => {{ const r = document.getElementById('heard-{key}');
            return {{ name: r.querySelector('b').textContent, device: r.querySelector('.heard-name span').textContent,
                     figure: r.querySelector('output').textContent, bar: r.querySelector('.heard-bar i').style.width,
                     failed: r.classList.contains('failed') }}; }})()""")

    def open_sound(self) -> None:
        self.q("document.querySelector('nav button[data-section=\"sound\"]').click()")

    def until(self, expression: str) -> bool:
        return qt_support.wait_until(lambda: self.q(expression), 5000)

    def test_it_listens_only_while_the_sound_section_shows(self):
        self.open_sound()
        self.assertEqual(self.music.asked[-1], (True, "settings"))
        self.q("document.querySelector('nav button[data-section=\"display\"]').click()")
        self.assertEqual(self.music.asked[-1], (False, "settings"))

    def test_each_ear_shows_how_loud_live_and_through_what(self):
        self.music.now = {**HEARING, "levels": {"out": -21.0, "in": -48.4}}
        self.open_sound()
        self.assertTrue(self.until("document.getElementById('heard-output').querySelector('output').textContent === '\u221221 dB'"))
        output, microphone = self.row("output"), self.row("input")
        self.assertEqual((output["name"], output["device"]), ("This computer's sound",
                                                               "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor"))
        self.assertAlmostEqual(float(output["bar"].rstrip("%")), 70.0, delta=0.5)        # -21 of -70..0
        self.assertEqual((microphone["name"], microphone["figure"]), ("Microphone", "\u221248 dB"))
        self.assertEqual(self.q("document.getElementById('heard-as').textContent"),
                         "Heard as blu, through PulseAudio (on PipeWire 1.4.7)")
        self.music.now = {**HEARING, "levels": {"out": -6.0, "in": -48.4}}             # it moves as the sound does
        self.assertTrue(self.until("document.getElementById('heard-output').querySelector('output').textContent === '\u22126 dB'"))

    def test_an_ear_that_is_not_heard_says_why_and_silence_says_silent(self):
        self.music.now = {**HEARING, "levels": {"out": None, "in": None},
                          "input": {"state": "failed", "device": "", "error": "Connection refused"}}
        self.open_sound()
        self.assertTrue(self.until("document.getElementById('heard-input').classList.contains('failed')"))
        self.assertEqual(self.row("input")["device"], "Not heard: Connection refused")
        self.assertEqual((self.row("output")["figure"], self.row("output")["bar"]), ("Silent", "0px"))

    def test_the_nucleus_row_shows_the_very_level_the_nucleus_draws_with_how_much_it_is_lifted_and_each_beat(self):
        self.music.now = {**HEARING, "levels": {"out": -30.0, "in": None},
                          "nucleus": {"level": 0.68, "gain": 1.63, "beat": True}}
        self.open_sound()
        self.assertTrue(self.until("document.getElementById('heard-nucleus').querySelector('output').textContent === '68%'"))
        row = self.row("nucleus")
        self.assertEqual((row["name"], row["device"], row["bar"]), ("What the nucleus shows", "Quiet sound lifted ×1.6", "68%"))
        self.assertTrue(self.q("document.querySelector('#heard-nucleus .heard-beat').classList.contains('on')"))
        self.music.now = {**self.music.now, "nucleus": {"level": 0.2, "gain": 1.0, "beat": False}}
        self.assertTrue(self.until("!document.querySelector('#heard-nucleus .heard-beat').classList.contains('on')"))
        self.assertEqual((self.row("nucleus")["figure"], self.row("nucleus")["device"]), ("20%", ""))   # loud: not lifted

    def test_each_ear_shows_its_noise_floor_and_a_microphone_that_sends_only_noise_says_so(self):
        """Siam's ASUS: its broken microphone's bar moved in a quiet room. Each ear's floor is shown (the bar shaded up to
        it: what is under it is ignored), and a microphone that sends only noise says so plainly."""
        self.music.now = {**HEARING, "microphone": True, "levels": {"out": -40.0, "in": -33.0},
                          "output": {**HEARING["output"], "floor": -70},
                          "input": {**HEARING["input"], "floor": -24, "noise": True}}
        self.open_sound()
        self.assertTrue(self.until("!document.getElementById('heard-noise').hidden"))
        self.assertEqual(self.q("document.getElementById('heard-noise').textContent"),
                         "The microphone sends only noise. Blu AOS ignores it, so the nucleus stays still. To be heard, "
                         "choose another microphone in Hear through, or plug in a headset.")
        notes = self.q("[...document.querySelectorAll('.heard .heard-note')].map(n => n.textContent)")
        self.assertEqual(notes[:2], ["Noise floor \u221270 dB", "Noise floor \u221224 dB"])
        self.assertTrue(self.q("document.getElementById('heard-input').classList.contains('noisy')"))
        shade = self.q("document.querySelector('#heard-input .heard-bar u').style.width")
        self.assertAlmostEqual(float(shade.rstrip("%")), 100 * (70 - 24) / 70, delta=0.5)
        self.music.now = {**self.music.now, "input": {**self.music.now["input"], "noise": False, "floor": -54}}
        self.assertTrue(self.until("document.getElementById('heard-noise').hidden"))

    def test_with_the_microphone_off_its_row_says_so_and_nothing_else(self):
        self.music.now = {**HEARING, "microphone": False, "levels": {"out": -40.0, "in": None},
                          "input": {"state": "off", "device": "", "error": "", "floor": None, "noise": False}}
        self.open_sound()
        self.assertTrue(self.until("document.querySelector('#heard-input .heard-name span').textContent === 'Off'"))
        self.assertEqual((self.row("input")["figure"], self.row("input")["bar"]), ("", "0px"))
        self.assertTrue(self.q("document.getElementById('heard-noise').hidden"))

    def test_the_nucleus_row_says_how_many_frames_a_second_it_is_drawn_at(self):
        drawn = {"frames": 60, "moving": True, "cost": 6.1, "slow": False}
        self.bridge.count_frames_with(lambda: dict(drawn))
        self.music.now = {**HEARING, "levels": {"out": -30.0, "in": None}, "nucleus": {"level": 0.5, "gain": 1.0, "beat": False}}
        self.open_sound()
        note = "document.querySelector('#heard-nucleus .heard-note').textContent"
        self.assertTrue(self.until(f"{note} === '60 frames a second'"))
        drawn.update(frames=15, moving=False)
        self.assertTrue(self.until(f"{note} === 'Still: drawn only as it breathes'"))
        # This page open over it, nothing of it is drawn: what it drew the last second it moved is said.
        drawn.update(frames=0, moving=False, moving_frames=58)
        self.assertTrue(self.until(f"{note} === '58 frames a second while it moves'"))

    def test_in_bangla_with_its_own_digits(self):
        self.prefs.set_language("bn")
        self.music.now = {**HEARING, "levels": {"out": -21.0, "in": None}}
        self.open_sound()
        self.assertTrue(self.until("document.getElementById('heard-output').querySelector('output').textContent === '\u2212২১ dB'"))
        self.assertEqual(self.q("document.getElementById('heard-title').textContent"), "Blu AOS কী শুনছে")
