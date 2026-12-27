"""The user's choices that the whole shell follows: language and Blu's accent colour.

The timezone has its own keeper (timekeeper.py) because time ticks; these two only change
when the user changes them. Both are validated here, so nothing downstream sees a bad value,
and both persist through settings.py.
"""

import re

from PyQt6.QtCore import QObject, pyqtSignal

from bluaos import i18n, settings, theme

LANGUAGE_SETTING = "language"
ACCENT_SETTING = "accent"
MOTION_SETTING = "motion.reduced"   # True: the nucleus, the rings and every animation stand still

# Offered as swatches in Settings. All stand out against the dark background.
ACCENT_PRESETS = ("#139BFF", "#65C5FF", "#997DFF", "#37D5AA", "#F5BA5B", "#FB6980")   # the design's tokens

MIN_CONTRAST = 3.0  # below this Blu would be hard to see on the background
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def normalise_accent(value: object) -> str | None:
    """"#4c8dff" -> "#4C8DFF"; None when it is not a usable accent."""
    if not isinstance(value, str) or not _HEX.match(value):
        return None
    colour = value.upper()
    return colour if theme.contrast_with_background(colour) >= MIN_CONTRAST else None


class Preferences(QObject):
    language_changed = pyqtSignal(str)
    accent_changed = pyqtSignal(str)
    motion_changed = pyqtSignal(bool)        # reduced motion, on or off

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        saved_language = settings.get(LANGUAGE_SETTING)
        self._language = saved_language if i18n.is_language(saved_language) else i18n.DEFAULT_LANGUAGE
        self._accent = normalise_accent(settings.get(ACCENT_SETTING)) or theme.DEFAULT_ACCENT
        theme.set_accent(self._accent)  # before any widget is built, so the first paint is right
        self._still = settings.get(MOTION_SETTING) is True
        theme.set_still(self._still)

    @property
    def language(self) -> str:
        return self._language

    @property
    def accent(self) -> str:
        return self._accent

    @property
    def reduced_motion(self) -> bool:
        return self._still

    def set_reduced_motion(self, still: bool) -> None:
        """Reduced motion: the moving rings and the nucleus stand still, and screens change without animating."""
        still = bool(still)
        if still != self._still:
            self._still = still
            theme.set_still(still)
            settings.put(MOTION_SETTING, still)
            self.motion_changed.emit(still)

    def set_language(self, code: str) -> bool:
        """True if `code` is a language we have (whether or not it changed anything)."""
        if not i18n.is_language(code):
            return False
        if code != self._language:
            self._language = code
            settings.put(LANGUAGE_SETTING, code)
            self.language_changed.emit(code)
        return True

    def set_accent(self, colour: str) -> bool:
        """True if `colour` is usable (whether or not it changed anything)."""
        normal = normalise_accent(colour)
        if normal is None:
            return False
        if normal != self._accent:
            self._accent = normal
            theme.set_accent(normal)
            settings.put(ACCENT_SETTING, normal)
            self.accent_changed.emit(normal)
        return True
