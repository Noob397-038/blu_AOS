"""A stand-in for the machine's keyboard: it takes whatever layouts it is given and remembers which is in use.

This is the thing to replace: anything implementing `bluaos.keyboard.KeyboardSource`.
"""

from pathlib import Path

from bluaos.keyboard import KeyboardError, Layout


class StubKeyboardSource:
    def __init__(self, usable: bool = True):
        self._usable = usable
        self.layouts: list[Layout] = []
        self.at = 0
        self.refuse: set[str] = set()                  # layout ids this keyboard will not take (for tests)
        self.calls: list[tuple] = []                   # everything asked of the machine, for tests
        self.english: dict[int, str] = {}              # keycode: what it types in English, plain then shifted ("aA")

    def usable(self) -> bool:
        return self._usable

    def apply(self, layouts: list[Layout], folder: Path) -> None:
        self.calls.append(("apply", tuple(layout.id for layout in layouts)))
        if any(layout.id in self.refuse for layout in layouts):
            raise KeyboardError("it would not load")
        self.layouts, self.at = list(layouts), 0       # a keyboard handed new layouts starts on the first

    def compiles(self, layout: Layout, folder: Path) -> bool:
        return layout.id not in self.refuse

    def group(self) -> int | None:
        return self.at

    def set_group(self, index: int) -> None:
        self.calls.append(("set_group", index))
        if not 0 <= index < max(len(self.layouts), 1):
            raise KeyboardError("there is no such layout")
        self.at = index

    def latin(self, keycode: int, shift: bool, caps: bool) -> str:
        pair = self.english.get(keycode, "")
        text = pair[1 if shift else 0] if len(pair) == 2 else ""
        return text.swapcase() if caps and text.isalpha() else text
