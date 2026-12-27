"""Avro Phonetic: Bangla typed by how it sounds ("ami" is আমি), with the list of words Avro offers.

The engine is not ours. It is ibus-avro's (Sarim Khan and OmicronLab, MPL-2.0): the files of Ubuntu's
ibus-avro package exactly as they are (bluaos/data/avro; scripts/fetch-avro.sh takes them, and a test
checks them against SHA256SUMS). They hold the phonetic rules, the dictionary, autocorrect, and the way
the suggestions are put in order and the one a person picked is remembered. They are JavaScript written
for gjs; here they run in Qt's own JavaScript engine, which the shell has anyway, with gjs's `imports`
stood in for. Nothing of IBus is used or needed.

The word a person picks is remembered the way ibus-avro remembers it, but in a file of Blu AOS's own
beside its settings (avro.json) instead of ~/.candidate-selections.json.

The engine takes a moment and some memory to load (its dictionary is 160,000 words), so it is loaded
the first time Bangla is typed this way, not when the shell starts.
"""

import json
import os
import re
from pathlib import Path

from bluaos import settings

FOLDER = Path(__file__).resolve().parent / "data" / "avro"
# In the order they need each other (each one's `imports.<name>` is loaded before it).
MODULES = ("utf8", "levenshtein", "avrodict", "avroregexlib", "dbsearch", "avrolib", "autocorrect", "suffixdict",
           "suggestionbuilder")
LIST_SIZE = 15                  # how many words are offered at most: ibus-avro's own default ("lutable-size")
CHOICES = "avro.json"           # the words picked, beside settings.json
MOST_CHOICES = 20000            # a file that has grown past this is not read: something other than typing made it

_NAMES = re.compile(r"^(?:var|const|let|function)\s+([A-Za-z_$][\w$]*)", re.M)
_DICTIONARY = re.compile(r"^var tables = (\{.*\});?\s*$", re.S)

# What gjs's `imports.gi` gives suggestionbuilder.js, stood in for: it keeps the picks in a file through Gio,
# and here they are kept by choices() and remember() instead. Every file it asks for "does not exist yet",
# and writing one does nothing.
_STAND_INS = """
(function () {
    var file = { query_exists: function () { return false; }, create_async: function () {}, delete: function () {} };
    return {
        Gio: { File: { new_for_path: function () { return file; } }, FileCreateFlags: { NONE: 0 } },
        GLib: { get_home_dir: function () { return ""; } }
    };
})()
"""


class AvroError(Exception):
    """The engine could not be loaded or did not answer."""


def choices_path() -> Path:
    return settings.path().parent / CHOICES


class Avro:
    """ibus-avro's suggestion builder, asked from Python."""

    def __init__(self, folder: Path = FOLDER, choices: Path | None = None):
        self._folder = Path(folder)
        self._choices = choices
        self._js = None
        self._builder = None
        self._saved = ""            # the picks as last written, so a word typed again writes nothing

    def loaded(self) -> bool:
        return self._builder is not None

    def load(self) -> None:
        """Load the engine, if it is not loaded yet. Raises AvroError if it cannot be."""
        if self._builder is not None:
            return
        from PyQt6.QtQml import QJSEngine        # here, so that the shell starts without it
        js = QJSEngine()
        imports = js.newObject()
        imports.setProperty("gi", self._run(js, _STAND_INS, "imports.gi"))
        quiet = self._run(js, "(function () {})", "print")
        for name in MODULES:
            imports.setProperty(name, self._module(js, name, imports, quiet))
        builder = self._run(js, "(function (imports) { return new imports.suggestionbuilder.SuggestionBuilder(); })",
                            "builder").call([imports])
        if builder.isError():
            raise AvroError(f"the suggestion builder did not start: {builder.toString()}")
        self._js, self._builder = js, builder
        self._suggest = self._method("suggest")
        self._chose = self._method("updateCandidateSelection")
        self._committed = self._method("stringCommitted")
        self._picks = self._run(js, "(function (b) { return JSON.stringify(b._candidateSelections); })", "picks")
        self._keep = self._run(js, "(function (b, text) { b._candidateSelections = JSON.parse(text); })", "keep")
        picks = self._read_choices()
        if picks:
            self._keep.call([builder, json.dumps(picks, ensure_ascii=False)])
        self._saved = self._picks.call([builder]).toString()

    @staticmethod
    def _run(js, source: str, name: str):
        value = js.evaluate(source, name)
        if value.isError():
            raise AvroError(f"{name}: {value.toString()}")
        return value

    def _module(self, js, name: str, imports, quiet):
        """One of the engine's files as gjs would give it: an object holding what the file declares."""
        try:
            source = (self._folder / f"{name}.js").read_text(encoding="utf-8")
        except OSError as error:
            raise AvroError(f"{name}.js: {error}") from error
        dictionary = _DICTIONARY.match(source) if name == "avrodict" else None
        if dictionary:
            # The dictionary is one object written out in full. Read as data it is ready in a third of the time
            # and half the memory it takes to run it as a program, and it is the same object either way.
            parse = self._run(js, "(function (text) { return { tables: JSON.parse(text) }; })", name)
            value = parse.call([dictionary.group(1)])
        else:
            names = list(dict.fromkeys(_NAMES.findall(source)))
            body = ",".join(f"{n}: typeof {n} === 'undefined' ? undefined : {n}" for n in names)
            wrapped = f"(function (imports, print) {{\n{source}\n;return {{{body}}};\n}})"
            value = self._run(js, wrapped, f"{name}.js").call([imports, quiet])
        if value.isError():
            raise AvroError(f"{name}.js: {value.toString()}")
        return value

    def _method(self, name: str):
        caller = self._run(self._js, f"(function (b, a, c) {{ return b.{name}(a, c); }})", name)
        return lambda *args: self._call(caller, list(args))

    def _call(self, caller, args: list):
        value = caller.call([self._builder, *args])
        if value.isError():
            raise AvroError(value.toString())
        return value

    # --- typing ---------------------------------------------------------------------------------------

    def suggest(self, typed: str) -> tuple[list[str], int]:
        """The words for what has been typed so far, best first, and which of them to offer first: the
        one picked for it before, if one was. Loads the engine if it is not loaded yet."""
        self.load()
        answer = self._suggest(typed).toVariant()
        words = [w for w in (answer or {}).get("words", []) if isinstance(w, str) and w][:LIST_SIZE]
        if not words:
            return [typed], 0
        chosen = answer.get("prevSelection", 0)
        chosen = int(chosen) if isinstance(chosen, (int, float)) and 0 <= chosen < len(words) else 0
        return words, chosen

    def chose(self, typed: str, word: str) -> None:
        """Another of the words was moved to: that is the one offered first for this from now on."""
        if self._builder is not None:
            self._chose(typed, word)

    def committed(self, typed: str, word: str) -> None:
        """A word was put into the text: what was picked is kept for next time."""
        if self._builder is None:
            return
        self._committed(typed, word)
        picks = self._picks.call([self._builder]).toString()
        if picks != self._saved and self._write_choices(picks):
            self._saved = picks

    # --- the picks, kept --------------------------------------------------------------------------------

    def _path(self) -> Path:
        return self._choices if self._choices is not None else choices_path()

    def _read_choices(self) -> dict[str, str]:
        try:
            said = json.loads(self._path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(said, dict) or len(said) > MOST_CHOICES:
            return {}
        return {k: v for k, v in said.items() if isinstance(k, str) and isinstance(v, str) and 0 < len(k) <= 64
                and 0 < len(v) <= 128}

    def _write_choices(self, text: str) -> bool:
        target = self._path()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            scratch = target.with_suffix(".tmp")
            scratch.write_text(text, encoding="utf-8")
            os.replace(scratch, target)
        except OSError:
            return False
        return True
