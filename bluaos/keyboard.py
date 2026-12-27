"""The keyboard's layout: which layouts the machine has, which are switched on, and which is in use.

One layout is in use at a time, and **Super+Space goes between English and the other one**: from
English to the layout last typed in besides it (Bangla, on a new machine), and from that back to
English. The top bar shows which is in use and, when more than two are on, lists them to choose from;
Settings does too. English (US) is always switched on and always first: it is what the machine starts
in, and what keeps Ctrl+C a Ctrl+C while another layout is in use. A field that only takes English (a
password) types English whichever is in use: that is bluaos/shell/typing.py's.

Most layouts are XKB's own (the ones Linux already has: nothing is drawn or mapped here). One is not:
Bangla (Avro Phonetic) is typed by sound on English's keys ("ami" is আমি), by Avro's own engine
(bluaos/avro.py) through the shell's typing layer; to the keyboard it is English. Bangla (Probhat), the
fixed layout, is the second way to type Bangla.

More layouts can be added as **packs**: a folder holding `layout.json` and one XKB symbols file.
`KeyboardService.install` checks a pack and takes a copy; nothing else is needed for it to be listed and
switched on. Where packs will come from (a catalogue on our servers, and a signature that says who made
each one) is not built: `install` is the door it will come through.

    layout.json   {"id": "ne-traditional", "name": "Nepali (Traditional)", "native": "नेपाली",
                   "short": "ने", "file": "np", "variant": ""}
    np            the symbols file, as XKB reads it

`KeyboardSource` is the machine (the X server's keyboard); the rules are here.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from bluaos import settings

SETTING = "keyboard.layouts"      # the ids switched on, in order; English (US) is first whatever this says
OTHER_SETTING = "keyboard.other"  # the layout Super+Space goes to from English: the one last typed in besides it
MOST = 4                          # XKB layouts on at once (English among them): as many as XKB holds. Avro takes no room
PACK_PREFIX = "bluaos_"           # an installed pack's symbols file is kept under this name: never one of XKB's own
MAX_SYMBOLS_BYTES = 256 * 1024
_ID = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
_VARIANT = re.compile(r"^[A-Za-z0-9_-]{0,32}$")


@dataclass(frozen=True)
class Layout:
    id: str
    name: str                     # in English: "Bangla (Probhat)"
    native: str                   # in its own writing: "বাংলা (প্রভাত)"
    short: str                    # what the top bar shows: "EN", "বাং"
    symbols: str                  # what XKB calls it: "us", "bd(probhat)"
    pack: bool = False            # added afterwards, not one the machine came with
    engine: str = ""              # "": XKB types it. "avro": typed by sound on English's keys (bluaos/avro.py)


ENGLISH = Layout("us", "English (US)", "English (US)", "EN", "us")
AVRO = Layout("bd-avro", "Bangla (Avro Phonetic)", "বাংলা (অভ্র)", "বাং", "us", engine="avro")
PROBHAT = Layout("bd-probhat", "Bangla (Probhat)", "বাংলা (প্রভাত)", "প্র", "bd(probhat)")
# English and Bangla's two ways come with the machine; every other layout is one that is added (a pack).
BUILT_IN = (ENGLISH, AVRO, PROBHAT)
DEFAULT = ("us", "bd-avro", "bd-probhat")    # a new machine: English, and Bangla by sound a key press away


class KeyboardError(Exception):
    """The keyboard would not take it."""


class KeyboardSource(Protocol):
    def usable(self) -> bool: ...                                  # whether layouts can be set from here at all
    def apply(self, layouts: list[Layout], folder: Path) -> None: ...     # these, in this order; raises KeyboardError
    def compiles(self, layout: Layout, folder: Path) -> bool: ...  # whether XKB can read it (a pack is checked before it is kept)
    def group(self) -> int | None: ...                             # which of them is in use now: 0 is the first
    def set_group(self, index: int) -> None: ...
    def latin(self, keycode: int, shift: bool, caps: bool) -> str: ...  # what a key types in the first (English), or ""


def _fail(code: str, **more) -> dict:
    return {"ok": False, "error": code, **more}


def packs_folder() -> Path:
    """Where added layouts are kept: beside the settings, so they stay when Blu AOS is updated."""
    return settings.path().parent / "layouts"


class KeyboardService:
    def __init__(self, source: KeyboardSource, folder: Callable[[], Path] = packs_folder):
        self._source = source
        self._folder = folder
        self._active = 0                  # which of the switched-on layouts is in use
        self._listeners: list[Callable[[], None]] = []

    def subscribe(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def _announce(self) -> None:
        for listener in list(self._listeners):
            listener()

    # --- what there is ----------------------------------------------------------------------------------

    def available(self) -> bool:
        return self._source.usable()

    def packs(self) -> list[Layout]:
        """The layouts that were added, read from their folder each time: one that is put there by hand is found too."""
        found = []
        try:
            notes = sorted(self._folder().glob("*.json"))
        except OSError:
            return found
        for note in notes:
            layout = self._read_pack(note)
            if layout is not None and (self._folder() / "symbols" / (PACK_PREFIX + layout.id)).is_file():
                found.append(layout)
        return found

    @staticmethod
    def _read_pack(note: Path) -> Layout | None:
        try:
            said = json.loads(note.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return _layout_of(said) if isinstance(said, dict) and said.get("id") == note.stem else None

    def catalogue(self) -> list[Layout]:
        """Every layout that can be switched on: the machine's own, then the added ones by name."""
        own = {layout.id for layout in BUILT_IN}
        return [*BUILT_IN, *sorted((p for p in self.packs() if p.id not in own), key=lambda p: p.name.lower())]

    def on(self) -> list[Layout]:
        """The layouts switched on, in the order they were switched on. English (US) is always the first."""
        known = {layout.id: layout for layout in self.catalogue()}
        saved = settings.get(SETTING)
        wanted = [i for i in saved if isinstance(i, str)] if isinstance(saved, list) else list(DEFAULT)
        chosen = [ENGLISH]
        for layout_id in wanted:
            layout = known.get(layout_id)
            if layout is not None and layout not in chosen and (layout.engine or len(_xkb(chosen)) < MOST):
                chosen.append(layout)
        return chosen

    def active(self) -> Layout:
        chosen = self.on()
        return chosen[self._active] if self._active < len(chosen) else chosen[0]

    def other(self) -> Layout | None:
        """The layout Super+Space goes to from English: the one last typed in besides English, if it is still
        on, else the first that is on after English. None when English is the only one."""
        chosen = self.on()
        last = settings.get(OTHER_SETTING)
        return next((l for l in chosen[1:] if l.id == last), chosen[1] if len(chosen) > 1 else None)

    def snapshot(self) -> dict:
        chosen, active, other = self.on(), self.active(), self.other()
        full = len(_xkb(chosen)) >= MOST
        return {
            "available": self.available(),
            "active": active.id, "short": active.short, "name": active.name, "native": active.native,
            "engine": active.engine,
            "can_switch": len(chosen) > 1,
            "other": other.id if other else "",
            "choose": len(chosen) > 2,        # more than one besides English: the top bar lists them
            "most": MOST, "full": full,
            "layouts": [{"id": l.id, "name": l.name, "native": l.native, "short": l.short, "on": l in chosen,
                         "active": l == active, "fixed": l == ENGLISH, "pack": l.pack, "engine": l.engine,
                         "can_add": l not in chosen and (bool(l.engine) or not full)} for l in self.catalogue()],
        }

    # --- using them -------------------------------------------------------------------------------------

    def start(self) -> None:
        """Called once as the shell starts: give the keyboard the layouts that are switched on, English in use."""
        self._active = 0
        self._apply()

    def refresh(self) -> None:
        """Give the keyboard its layouts again, the one in use still in use. A keyboard plugged in afterwards
        arrives with the machine's plain layout and takes the others' place the moment it is typed on."""
        self._apply()

    def _apply(self) -> bool:
        if not self._source.usable():
            return False
        chosen = self.on()
        try:
            self._source.apply(_xkb(chosen), self._folder())
            self._source.set_group(_group(self.active(), chosen))
        except KeyboardError:
            return False
        return True

    def switch(self) -> Layout:
        """English and the other layout in turn (Super+Space): from English to the one last typed in besides
        it, and from any other back to English."""
        chosen = self.on()
        other = self.other()
        if self.active() != ENGLISH or other is None:
            return self._use(0, chosen)
        return self._use(chosen.index(other), chosen)

    def choose(self, layout_id: str) -> dict:
        chosen = self.on()
        index = next((i for i, layout in enumerate(chosen) if layout.id == layout_id), None)
        if index is None:
            return _fail("not_on")
        self._use(index, chosen)
        return {"ok": True}

    def _use(self, index: int, chosen: list[Layout]) -> Layout:
        self._active = index
        wanted = _group(chosen[index], chosen)
        if self._source.usable():
            try:
                self._source.set_group(wanted)
            except KeyboardError:
                pass                      # the keyboard stays as it was; what is shown is asked of it below
            at = self._source.group()
            groups = _xkb(chosen)
            if at is not None and at != wanted and at < len(groups):
                self._active = chosen.index(groups[at])
        if self._active:
            settings.put(OTHER_SETTING, chosen[self._active].id)
        self._announce()
        return chosen[self._active]

    def latin(self, keycode: int, shift: bool, caps: bool) -> str:
        """What a key types in English (US), whichever layout is in use: for the fields that take only English.
        "" where the keyboard cannot say (no X server)."""
        if not self._source.usable():
            return ""
        try:
            return self._source.latin(keycode, shift, caps)
        except (AttributeError, KeyboardError):
            return ""

    def set_on(self, layout_id: str, on: bool) -> dict:
        """Switch a layout on or off. English (US) stays on; no more than four XKB layouts are on at once."""
        if layout_id == ENGLISH.id:
            return {"ok": True} if on else _fail("always_on")
        layout = next((l for l in self.catalogue() if l.id == layout_id), None)
        if layout is None:
            return _fail("not_found")
        chosen, using = self.on(), self.active()
        if on == (layout in chosen):
            return {"ok": True}
        if on and not layout.engine and len(_xkb(chosen)) >= MOST:
            return _fail("full")
        after = [*chosen, layout] if on else [l for l in chosen if l != layout]
        settings.put(SETTING, [l.id for l in after])
        self._active = after.index(using) if using in after else 0      # the one in use stays in use, unless it was the one taken away
        if self._source.usable() and not self._apply():
            settings.put(SETTING, [l.id for l in chosen])                # the keyboard would not have it: as it was
            self._active = chosen.index(using)
            self._apply()
            return _fail("failed")
        self._announce()
        return {"ok": True}

    # --- adding layouts ---------------------------------------------------------------------------------

    def install(self, pack: Path) -> dict:
        """Take a copy of a layout pack (a folder: `layout.json` and its symbols file), so that it can be
        switched on. The pack is read, never run. Who made it is not checked here: that belongs to whatever
        fetches packs, which is not built yet."""
        pack = Path(pack)
        try:
            said = json.loads((pack / "layout.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _fail("not_a_pack")
        layout = _layout_of(said) if isinstance(said, dict) else None
        file = said.get("file") if isinstance(said, dict) else None
        if layout is None or not isinstance(file, str) or Path(file).name != file or not file:
            return _fail("not_a_pack")
        if any(layout.id == own.id for own in BUILT_IN):
            return _fail("taken")
        source = pack / file
        try:
            if not source.is_file() or source.is_symlink() or source.stat().st_size > MAX_SYMBOLS_BYTES:
                return _fail("not_a_pack")
            text = source.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return _fail("not_a_pack")
        if "xkb_symbols" not in text:
            return _fail("not_a_pack")
        folder = self._folder()
        kept, note = folder / "symbols" / (PACK_PREFIX + layout.id), folder / f"{layout.id}.json"
        before = kept.read_text(encoding="utf-8") if kept.is_file() else None
        try:
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(text, encoding="utf-8")
            if not self._source.compiles(layout, folder):
                raise KeyboardError("XKB cannot read it")
            note.write_text(json.dumps({**said, "id": layout.id}, ensure_ascii=False, indent=2), encoding="utf-8")
        except (OSError, KeyboardError) as error:
            if before is None:
                kept.unlink(missing_ok=True)
            else:
                kept.write_text(before, encoding="utf-8")
            return _fail("unreadable" if isinstance(error, KeyboardError) else "not_saved")
        self._announce()
        return {"ok": True, "id": layout.id}

    def remove(self, layout_id: str) -> dict:
        """Take an added layout away again. The machine's own cannot be removed, only switched off."""
        if not any(pack.id == layout_id for pack in self.packs()):
            return _fail("not_found")
        off = self.set_on(layout_id, False)
        if not off["ok"]:
            return off
        folder = self._folder()
        (folder / f"{layout_id}.json").unlink(missing_ok=True)
        (folder / "symbols" / (PACK_PREFIX + layout_id)).unlink(missing_ok=True)
        self._announce()
        return {"ok": True}


def _xkb(layouts: list[Layout]) -> list[Layout]:
    """The ones the keyboard itself is given, as its groups: all but those typed through an engine."""
    return [layout for layout in layouts if not layout.engine]


def _group(layout: Layout, chosen: list[Layout]) -> int:
    """Which of the keyboard's groups a layout is typed in: its own, or English's (the first) for Avro."""
    groups = _xkb(chosen)
    return groups.index(layout) if layout in groups else 0


def _layout_of(said: dict) -> Layout | None:
    """A pack's layout.json as a Layout, or None if it is not one."""
    layout_id, name, variant = said.get("id"), said.get("name"), said.get("variant", "")
    if not (isinstance(layout_id, str) and _ID.match(layout_id) and isinstance(name, str) and name.strip()):
        return None
    if not (isinstance(variant, str) and _VARIANT.match(variant)):
        return None
    name = " ".join(name.split())[:48]
    native, short = said.get("native"), said.get("short")
    native = " ".join(native.split())[:48] if isinstance(native, str) and native.strip() else name
    short = short.strip()[:4] if isinstance(short, str) and short.strip() else layout_id[:2].upper()
    symbols = PACK_PREFIX + layout_id + (f"({variant})" if variant else "")
    return Layout(layout_id, name, native, short, symbols, pack=True)
