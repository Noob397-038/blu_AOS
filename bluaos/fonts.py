"""The shell's typefaces. Inter is bundled (bluaos/data/fonts, SIL Open Font License, see SOURCES), so the type is
the same on every machine instead of whatever the system happens to have. Inter has no Bangla, and
Bangla is one of the shell's two languages, so Noto Sans Bengali is bundled beside it (the same
licence) and is what Bangla is drawn in: a machine with no Bangla font of its own shows Bangla, not
boxes. IBM Plex Mono (the same licence) is for the figures that are read as figures. Any other script falls back
to the system's fonts.

Native widgets get it by family name once `load()` has run; web screens load the same files
through @font-face in screens/_shared/app.css.
"""

from pathlib import Path

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

from bluaos import theme

FONTS_DIR = Path(__file__).resolve().parent / "data" / "fonts"
WEIGHTS = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700}
BANGLA = "Noto Sans Bengali"        # what Bangla is drawn in; the files are NotoSansBengali-<weight>.ttf

_loaded = False


MONO_WEIGHTS = ("Regular", "Medium", "SemiBold")      # IBM Plex Mono: the technical figures


def files() -> list[Path]:
    """Every bundled face: the shell's own in each weight, then Bangla's, then the technical figures'."""
    return ([FONTS_DIR / f"{family}-{name}.ttf" for family in (theme.FONT, BANGLA.replace(" ", "")) for name in WEIGHTS]
            + [FONTS_DIR / f"IBMPlexMono-{name}.ttf" for name in MONO_WEIGHTS])


def load() -> bool:
    """Register the bundled faces and make the family the application's default. Needs a
    QApplication. Safe to call again; says whether the family is available."""
    global _loaded
    if not _loaded:
        _loaded = all(QFontDatabase.addApplicationFont(str(path)) != -1 for path in files())
        app = QApplication.instance()
        if _loaded and app is not None:
            QFont.insertSubstitution(theme.FONT, BANGLA)      # where Inter has no letter, look here before the system's fonts
            default = QFont(theme.FONT)
            default.setPixelSize(13)
            app.setFont(default)
    return _loaded
