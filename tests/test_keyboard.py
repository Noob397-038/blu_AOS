"""The keyboard's layouts: which are switched on, which is in use, and layouts added afterwards as packs."""

import json
import tempfile
import unittest
from pathlib import Path

import qt_support

from bluaos import settings
from bluaos.keyboard import AVRO, BUILT_IN, DEFAULT, ENGLISH, MOST, PACK_PREFIX, PROBHAT, SETTING, KeyboardService, packs_folder
from bluaos.stubs.keyboard import StubKeyboardSource

SYMBOLS = 'default partial alphanumeric_keys\nxkb_symbols "basic" {\n    name[Group1]= "Test";\n    key <AD01> { [ a, A ] };\n};\n'


def pack(folder: Path, layout_id: str = "ne-test", file: str = "np", text: str = SYMBOLS, **more) -> Path:
    """A layout pack as it would arrive: a folder with layout.json and one symbols file."""
    folder.mkdir(parents=True, exist_ok=True)
    note = {"id": layout_id, "name": "Nepali (Test)", "native": "नेपाली", "short": "ने", "file": file, **more}
    (folder / "layout.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    (folder / file).write_text(text, encoding="utf-8")
    return folder


class KeyboardCase(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.machine = StubKeyboardSource()
        self.keyboard = KeyboardService(self.machine)
        self.heard = []
        self.keyboard.subscribe(lambda: self.heard.append(self.keyboard.active().id))
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)

    def ids(self) -> list[str]:
        return [layout.id for layout in self.keyboard.on()]


class LayoutTests(KeyboardCase):
    def setUp(self):
        super().setUp()
        self.keyboard.install(pack(self.scratch / "a-third", "third"))     # a layout that was added, to switch on and off
        self.heard.clear()

    def test_a_new_machine_has_english_and_both_ways_of_bangla_and_starts_in_english(self):
        self.assertEqual(self.ids(), list(DEFAULT))
        self.assertEqual(DEFAULT, ("us", "bd-avro", "bd-probhat"))
        self.keyboard.start()
        self.assertEqual(self.machine.calls, [("apply", ("us", "bd-probhat")), ("set_group", 0)])   # Avro is not the keyboard's
        self.assertEqual(self.keyboard.active(), ENGLISH)

    def test_english_and_bangla_by_sound_and_by_probhat_come_with_the_machine_and_nothing_else_does(self):
        self.assertEqual([layout.id for layout in BUILT_IN], ["us", "bd-avro", "bd-probhat"])
        avro, probhat = BUILT_IN[1], BUILT_IN[2]
        self.assertEqual((avro, probhat), (AVRO, PROBHAT))
        self.assertEqual((avro.engine, avro.symbols), ("avro", "us"))          # typed by sound, on English's keys
        self.assertEqual((avro.native, avro.short), ("বাংলা (অভ্র)", "বাং"))
        self.assertEqual((probhat.engine, probhat.symbols), ("", "bd(probhat)"))   # the fixed layout: XKB's own
        self.assertEqual((probhat.native, probhat.short), ("বাংলা (প্রভাত)", "প্র"))
        self.assertFalse(any(layout.pack for layout in BUILT_IN))

    def test_super_space_switches_between_english_and_the_other_one(self):
        self.keyboard.start()
        self.assertEqual(self.keyboard.switch(), AVRO)
        self.assertEqual(self.machine.at, 0)                                   # Avro: the keyboard stays in English
        self.assertEqual(self.keyboard.switch(), ENGLISH)
        self.assertEqual(self.keyboard.switch(), AVRO)
        self.assertEqual(self.heard, ["bd-avro", "us", "bd-avro"])

    def test_the_other_one_is_the_one_last_typed_in_besides_english(self):
        self.keyboard.start()
        self.keyboard.choose("bd-probhat")
        self.assertEqual(self.machine.at, 1)
        self.assertEqual(self.keyboard.switch(), ENGLISH)
        self.assertEqual(self.keyboard.switch(), PROBHAT)
        self.assertEqual(self.machine.at, 1)
        again = KeyboardService(StubKeyboardSource())                       # and after the shell is started again
        again.start()
        self.assertEqual(again.other(), PROBHAT)
        self.assertEqual(again.switch(), PROBHAT)

    def test_when_the_other_one_is_switched_off_the_next_one_on_takes_its_place(self):
        self.keyboard.start()
        self.keyboard.choose("bd-probhat")
        self.keyboard.choose("us")
        self.keyboard.set_on("bd-probhat", False)
        self.assertEqual(self.keyboard.other(), AVRO)
        self.keyboard.set_on("bd-avro", False)
        self.assertIsNone(self.keyboard.other())
        self.assertEqual(self.keyboard.switch(), ENGLISH)

    def test_a_layout_is_chosen_by_name_only_if_it_is_on(self):
        self.keyboard.start()
        self.assertEqual(self.keyboard.choose("bd-probhat"), {"ok": True})
        self.assertEqual(self.keyboard.active().id, "bd-probhat")
        self.assertEqual(self.keyboard.choose("third")["error"], "not_on")
        self.assertEqual(self.keyboard.active().id, "bd-probhat")

    def test_what_is_shown_is_what_the_keyboard_says_it_is_using(self):
        self.keyboard.start()
        self.machine.set_group = lambda index: None            # a keyboard that takes no notice
        self.keyboard.choose("bd-probhat")
        self.assertEqual(self.keyboard.active(), ENGLISH)
        self.keyboard.choose("bd-avro")                          # English's keys: nothing for it to refuse
        self.assertEqual(self.keyboard.active(), AVRO)

    def test_switching_a_layout_on_hands_the_keyboard_all_of_them(self):
        self.keyboard.start()
        self.assertEqual(self.keyboard.set_on("third", True), {"ok": True})
        self.assertEqual(self.ids(), ["us", "bd-avro", "bd-probhat", "third"])
        self.assertEqual(self.machine.calls[-2], ("apply", ("us", "bd-probhat", "third")))
        self.assertEqual(settings.get(SETTING), ["us", "bd-avro", "bd-probhat", "third"])

    def test_the_layout_in_use_stays_in_use_when_another_is_switched_off(self):
        self.keyboard.start()
        self.keyboard.set_on("third", True)
        self.keyboard.choose("third")
        self.keyboard.set_on("bd-probhat", False)
        self.assertEqual(self.ids(), ["us", "bd-avro", "third"])
        self.assertEqual(self.keyboard.active().id, "third")
        self.assertEqual(self.machine.at, 1)

    def test_switching_off_the_layout_in_use_goes_back_to_english(self):
        self.keyboard.start()
        self.keyboard.choose("bd-probhat")
        self.keyboard.set_on("bd-probhat", False)
        self.assertEqual(self.keyboard.active(), ENGLISH)
        self.keyboard.choose("bd-avro")
        self.keyboard.set_on("bd-avro", False)
        self.assertEqual(self.ids(), ["us"])
        self.assertEqual(self.keyboard.active(), ENGLISH)
        self.assertEqual(self.keyboard.switch(), ENGLISH)      # one layout: there is nothing to switch to

    def test_english_cannot_be_switched_off(self):
        self.assertEqual(self.keyboard.set_on("us", False)["error"], "always_on")
        self.assertEqual(self.ids()[0], "us")
        settings.put(SETTING, ["bd-probhat"])                  # whatever the settings say, it is there and first
        self.assertEqual(self.ids(), ["us", "bd-probhat"])

    def test_a_layout_the_keyboard_will_not_take_is_not_left_switched_on(self):
        self.keyboard.start()
        self.machine.refuse.add("third")
        self.assertEqual(self.keyboard.set_on("third", True)["error"], "failed")
        self.assertEqual(self.ids(), list(DEFAULT))
        self.assertEqual([l.id for l in self.machine.layouts], ["us", "bd-probhat"])

    def test_no_more_than_four_of_the_keyboards_own_are_on_at_once_and_avro_takes_no_room(self):
        for number in range(3):
            self.assertTrue(self.keyboard.install(pack(self.scratch / f"p{number}", f"extra-{number}"))["ok"])
        self.keyboard.set_on("extra-0", True)
        self.keyboard.set_on("extra-1", True)
        self.assertEqual([l.id for l in self.machine.layouts], ["us", "bd-probhat", "extra-0", "extra-1"])
        self.assertEqual(len(self.machine.layouts), MOST)
        self.assertEqual(self.keyboard.set_on("extra-2", True)["error"], "full")
        seen = self.keyboard.snapshot()
        self.assertTrue(seen["full"])
        self.assertEqual({row["id"]: row["can_add"] for row in seen["layouts"] if not row["on"]},
                         {"third": False, "extra-2": False})
        self.assertEqual(self.keyboard.set_on("bd-avro", False), {"ok": True})
        self.assertEqual(self.keyboard.set_on("bd-avro", True), {"ok": True})      # full or not
        self.assertEqual(len(self.ids()), MOST + 1)

    def test_settings_that_name_a_layout_that_is_gone_are_read_without_it(self):
        settings.put(SETTING, ["us", "long-gone", 7, "third"])
        self.assertEqual(self.ids(), ["us", "third"])

    def test_a_machine_whose_keyboard_cannot_be_set_is_left_alone(self):
        self.machine._usable = False
        self.keyboard.start()
        self.keyboard.switch()
        self.assertEqual(self.machine.calls, [])
        self.assertFalse(self.keyboard.snapshot()["available"])

    def test_the_layouts_are_handed_over_again_with_the_one_in_use_still_in_use(self):
        self.keyboard.start()
        self.keyboard.choose("bd-probhat")
        self.machine.layouts, self.machine.at = [], 0          # a keyboard was plugged in: the server is back to its own
        self.keyboard.refresh()
        self.assertEqual([l.id for l in self.machine.layouts], ["us", "bd-probhat"])
        self.assertEqual(self.machine.at, 1)

    def test_the_snapshot_says_what_is_on_what_is_in_use_and_what_super_space_goes_to(self):
        self.keyboard.start()
        seen = self.keyboard.snapshot()
        self.assertEqual((seen["active"], seen["other"], seen["engine"]), ("us", "bd-avro", ""))
        self.keyboard.switch()
        seen = self.keyboard.snapshot()
        self.assertEqual((seen["active"], seen["short"], seen["native"], seen["engine"]), ("bd-avro", "বাং", "বাংলা (অভ্র)", "avro"))
        self.assertTrue(seen["can_switch"])
        self.assertTrue(seen["choose"])                          # two besides English: the top bar lists them
        rows = {row["id"]: row for row in seen["layouts"]}
        self.assertEqual([row["id"] for row in seen["layouts"]], ["us", "bd-avro", "bd-probhat", "third"])   # the machine's own, then the added
        self.assertEqual([row["pack"] for row in seen["layouts"]], [False, False, False, True])
        self.assertTrue(rows["us"]["fixed"] and rows["us"]["on"])
        self.assertTrue(rows["bd-avro"]["active"])
        self.assertEqual(rows["bd-avro"]["engine"], "avro")
        self.assertFalse(rows["third"]["on"])
        self.assertTrue(rows["third"]["can_add"])
        self.keyboard.set_on("bd-probhat", False)
        self.assertFalse(self.keyboard.snapshot()["choose"])     # one besides English: the top bar switches

    def test_what_a_key_types_in_english_is_asked_of_the_keyboard(self):
        self.machine.english = {38: "aA", 10: "1!"}
        self.assertEqual([self.keyboard.latin(38, False, False), self.keyboard.latin(38, True, False),
                          self.keyboard.latin(38, False, True), self.keyboard.latin(10, False, True)], ["a", "A", "A", "1"])
        self.assertEqual(self.keyboard.latin(99, False, False), "")
        self.machine._usable = False
        self.assertEqual(self.keyboard.latin(38, False, False), "")


class PackTests(KeyboardCase):
    """A layout added afterwards: a folder with a note and a symbols file, copied in and then like any other."""

    def test_a_pack_is_copied_in_and_can_be_switched_on(self):
        self.keyboard.start()
        self.assertEqual(self.keyboard.install(pack(self.scratch / "in")), {"ok": True, "id": "ne-test"})
        added = next(layout for layout in self.keyboard.catalogue() if layout.id == "ne-test")
        self.assertTrue(added.pack)
        self.assertEqual((added.name, added.native, added.short), ("Nepali (Test)", "नेपाली", "ने"))
        self.assertEqual(added.symbols, PACK_PREFIX + "ne-test")        # under a name that is never one of XKB's own
        self.assertEqual((packs_folder() / "symbols" / (PACK_PREFIX + "ne-test")).read_text(), SYMBOLS)
        self.assertEqual(self.keyboard.set_on("ne-test", True), {"ok": True})
        self.assertEqual(self.machine.calls[-2], ("apply", ("us", "bd-probhat", "ne-test")))

    def test_a_pack_can_name_one_arrangement_inside_its_file(self):
        self.keyboard.install(pack(self.scratch / "in", variant="traditional"))
        self.assertEqual(self.keyboard.packs()[0].symbols, PACK_PREFIX + "ne-test(traditional)")

    def test_a_pack_stays_after_the_shell_is_started_again(self):
        self.keyboard.install(pack(self.scratch / "in"))
        self.keyboard.set_on("ne-test", True)
        again = KeyboardService(StubKeyboardSource())
        self.assertEqual([layout.id for layout in again.on()], ["us", "bd-avro", "bd-probhat", "ne-test"])

    def test_a_pack_put_in_the_folder_by_hand_is_found_too(self):
        folder = packs_folder()
        (folder / "symbols").mkdir(parents=True)
        (folder / "symbols" / (PACK_PREFIX + "by-hand")).write_text(SYMBOLS)
        (folder / "by-hand.json").write_text(json.dumps({"id": "by-hand", "name": "By hand"}))
        found = [layout for layout in self.keyboard.catalogue() if layout.pack]
        self.assertEqual([(l.id, l.name, l.native, l.short) for l in found], [("by-hand", "By hand", "By hand", "BY")])

    def test_what_is_not_a_pack_is_refused_and_nothing_is_kept(self):
        refused = {
            "no note": self.scratch / "empty",
            "a note that is not JSON": pack(self.scratch / "a"),
            "no symbols file": pack(self.scratch / "b"),
            "a file that is not a layout": pack(self.scratch / "c", text="rm -rf /\n"),
            "an id with a path in it": pack(self.scratch / "d", "../../etc"),
            "a file somewhere else": pack(self.scratch / "e", file="np", **{"file": "../np"}) if False else pack(self.scratch / "e"),
            "an arrangement that is not a name": pack(self.scratch / "f", variant="x)+us("),
            "too large to be a layout": pack(self.scratch / "g", text=SYMBOLS + "// padding\n" * 40000),
        }
        (self.scratch / "empty").mkdir()
        (self.scratch / "a" / "layout.json").write_text("{not json")
        (self.scratch / "b" / "np").unlink()
        note = json.loads((self.scratch / "e" / "layout.json").read_text())
        (self.scratch / "e" / "layout.json").write_text(json.dumps({**note, "file": "../e/np"}))
        for why, folder in refused.items():
            self.assertEqual(self.keyboard.install(folder), {"ok": False, "error": "not_a_pack"}, why)
        self.assertEqual(self.keyboard.packs(), [])
        self.assertFalse((packs_folder() / "symbols").exists() and any((packs_folder() / "symbols").iterdir()))

    def test_a_pack_cannot_take_the_place_of_a_layout_the_machine_came_with(self):
        self.assertEqual(self.keyboard.install(pack(self.scratch / "in", "us"))["error"], "taken")
        self.assertEqual(self.keyboard.install(pack(self.scratch / "in2", "bd-probhat"))["error"], "taken")
        self.assertEqual(self.keyboard.install(pack(self.scratch / "in3", "bd-avro"))["error"], "taken")

    def test_a_symbols_file_that_is_a_link_is_not_followed(self):
        folder = pack(self.scratch / "in")
        (folder / "np").unlink()
        (folder / "np").symlink_to("/etc/passwd")
        self.assertEqual(self.keyboard.install(folder)["error"], "not_a_pack")

    def test_a_pack_xkb_cannot_read_is_not_kept(self):
        self.machine.refuse.add("ne-test")
        self.assertEqual(self.keyboard.install(pack(self.scratch / "in"))["error"], "unreadable")
        self.assertEqual(self.keyboard.packs(), [])
        self.assertFalse((packs_folder() / "symbols" / (PACK_PREFIX + "ne-test")).exists())

    def test_a_newer_copy_of_a_pack_takes_the_older_ones_place_or_leaves_it_as_it_was(self):
        self.keyboard.install(pack(self.scratch / "one"))
        newer = SYMBOLS.replace("Test", "Newer")
        self.assertTrue(self.keyboard.install(pack(self.scratch / "two", text=newer))["ok"])
        kept = packs_folder() / "symbols" / (PACK_PREFIX + "ne-test")
        self.assertEqual(kept.read_text(), newer)
        self.machine.refuse.add("ne-test")
        self.assertFalse(self.keyboard.install(pack(self.scratch / "three", text=SYMBOLS.replace("Test", "Broken")))["ok"])
        self.assertEqual(kept.read_text(), newer)
        self.assertEqual(len(self.keyboard.packs()), 1)

    def test_removing_a_pack_switches_it_off_first(self):
        self.keyboard.start()
        self.keyboard.install(pack(self.scratch / "in"))
        self.keyboard.set_on("ne-test", True)
        self.keyboard.choose("ne-test")
        self.assertEqual(self.keyboard.remove("ne-test"), {"ok": True})
        self.assertEqual(self.ids(), list(DEFAULT))
        self.assertEqual(self.keyboard.active(), ENGLISH)
        self.assertEqual(list(packs_folder().glob("*.json")), [])
        self.assertEqual(self.keyboard.remove("ne-test")["error"], "not_found")
        self.assertEqual(self.keyboard.remove("bd-probhat")["error"], "not_found")      # the machine's own stay


if __name__ == "__main__":
    unittest.main()
