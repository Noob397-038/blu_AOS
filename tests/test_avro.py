"""Avro Phonetic: ibus-avro's own engine, run as it is, and what it answers."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import qt_support  # noqa: F401  (sets up headless Qt; must come first)
from bluaos import avro
from bluaos.avro import FOLDER, LIST_SIZE, Avro, AvroError


def typed(engine: Avro, word: str) -> tuple[list[str], int]:
    """A word typed a letter at a time, as a person types it: the engine is asked after each letter."""
    answer = ([], 0)
    for end in range(1, len(word) + 1):
        answer = engine.suggest(word[:end])
    return answer


class EngineFilesTests(unittest.TestCase):
    def test_the_engine_is_ubuntus_ibus_avro_unchanged(self):
        sums = dict(reversed(line.split("  ")) for line in (FOLDER / "SHA256SUMS").read_text().splitlines())
        self.assertEqual(sorted(sums), sorted(f"{name}.js" for name in avro.MODULES))
        for name, digest in sums.items():
            self.assertEqual(hashlib.sha256((FOLDER / name).read_bytes()).hexdigest(), digest, name)
        self.assertEqual((FOLDER / "VERSION").read_text().strip(), "1.2+git20230914-3")

    def test_its_licence_and_authors_come_with_it(self):
        self.assertIn("Mozilla Public License Version 2.0", (FOLDER / "LICENSE").read_text())
        copyright = (FOLDER / "COPYRIGHT").read_text()
        self.assertIn("Sarim Khan", copyright)
        self.assertIn("OmicronLab", copyright)
        self.assertIn("MPL-2.0", copyright)

    def test_nothing_of_ibus_gjs_or_its_preferences_window_is_taken(self):
        kept = {path.name for path in FOLDER.iterdir()}
        self.assertEqual(kept - {f"{name}.js" for name in avro.MODULES}, {"SHA256SUMS", "VERSION", "LICENSE", "COPYRIGHT"})

    def test_the_script_that_takes_it_takes_the_same_files(self):
        script = (FOLDER.parents[2] / "scripts" / "fetch-avro.sh").read_text()
        self.assertIn("1.2+git20230914-3", script)
        for name in avro.MODULES:
            self.assertIn(f"{name}.js", script)


class TypingByEarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix="bluaos-avro-"))
        cls.engine = Avro(choices=cls.folder / "avro.json")

    def test_it_is_not_loaded_until_it_is_first_asked(self):
        engine = Avro(choices=self.folder / "unused.json")
        self.assertFalse(engine.loaded())
        engine.chose("ami", "আমি")                              # asked nothing that needs it: still not loaded
        engine.committed("ami", "আমি")
        self.assertFalse(engine.loaded())

    def test_words_are_typed_by_how_they_sound(self):
        for english, bangla in [("ami", "আমি"), ("bangladesh", "বাংলাদেশ"), ("kemon", "কেমন"), ("amar", "আমার"),
                                ("sonar", "সোনার"), ("dhonnobad", "ধন্যবাদ"), ("rrishi", "ঋষি")]:
            words, chosen = typed(self.engine, english)
            self.assertEqual(words[chosen], bangla, english)

    def test_digits_and_the_full_stop_are_bangla_ones(self):
        self.assertEqual(typed(self.engine, "123")[0][0], "১২৩")
        self.assertEqual(typed(self.engine, "ami.")[0][0], "আমি।")

    def test_more_than_one_word_is_offered_where_the_dictionary_has_them(self):
        words, _ = typed(self.engine, "bangla")
        self.assertIn("বাংলা", words)
        self.assertIn("বাঙলা", words)
        self.assertLessEqual(len(typed(self.engine, "a")[0]), LIST_SIZE)

    def test_a_word_the_dictionary_does_not_have_is_still_spelt_by_sound(self):
        words, chosen = typed(self.engine, "kompiutar")
        self.assertTrue(words and words[chosen])
        self.assertTrue(all("ঀ" <= letter <= "৿" for letter in words[chosen]))

    def test_the_word_picked_is_offered_first_next_time_and_after_a_restart(self):
        folder = Path(tempfile.mkdtemp(prefix="bluaos-avro-"))
        engine = Avro(choices=folder / "avro.json")
        words, chosen = typed(engine, "acho")
        other = words[(chosen + 2) % len(words)]
        engine.chose("acho", other)
        engine.committed("acho", other)
        self.assertEqual(json.loads((folder / "avro.json").read_text())["acho"], other)
        words, chosen = engine.suggest("acho")
        self.assertEqual(words[chosen], other)
        again = Avro(choices=folder / "avro.json")
        words, chosen = typed(again, "acho")
        self.assertEqual(words[chosen], other)

    def test_a_word_typed_again_writes_nothing(self):
        folder = Path(tempfile.mkdtemp(prefix="bluaos-avro-"))
        engine = Avro(choices=folder / "avro.json")
        words, chosen = typed(engine, "ki")
        engine.committed("ki", words[chosen])
        self.assertFalse((folder / "avro.json").exists())      # nothing was picked: nothing to keep

    def test_a_picks_file_that_is_not_one_is_not_read(self):
        folder = Path(tempfile.mkdtemp(prefix="bluaos-avro-"))
        for text in ("{not json", "[1, 2]", json.dumps({"ami": 7}), json.dumps({f"w{n}": "x" for n in range(avro.MOST_CHOICES + 1)})):
            (folder / "avro.json").write_text(text)
            engine = Avro(choices=folder / "avro.json")
            words, chosen = typed(engine, "ami")
            self.assertEqual(words[chosen], "আমি", text[:20])

    def test_an_engine_whose_files_are_not_there_says_so(self):
        with self.assertRaises(AvroError):
            Avro(folder=self.folder / "nowhere", choices=self.folder / "x.json").load()
        with self.assertRaises(AvroError):
            Avro(folder=self.folder / "nowhere", choices=self.folder / "x.json").suggest("ami")


if __name__ == "__main__":
    unittest.main()
