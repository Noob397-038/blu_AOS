"""What the shell's painted parts share: its fonts and colours, the corner radius, and a value that glides.

All painted natively and read the palette when they paint, so a change of accent shows at once.
"""

from PyQt6.QtCore import QEasingCurve, QObject, QVariantAnimation
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QWidget

from bluaos import theme

RADIUS = 14


def font(px: int, weight: QFont.Weight = QFont.Weight.Normal, spacing: float = 0.0) -> QFont:
    f = QFont(theme.FONT)   # falls back to the system's font until bluaos.fonts.load() has run
    f.setPixelSize(px)
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


def colour(hex_colour: str, alpha: float = 1.0) -> QColor:
    c = QColor(hex_colour)
    c.setAlphaF(alpha)
    return c


def blend(a: str, b: str, amount: float, alpha: float = 1.0) -> QColor:
    """The colour `amount` of the way from `a` to `b`."""
    x, y = QColor(a), QColor(b)
    k = min(max(amount, 0.0), 1.0)
    mixed = QColor(round(x.red() + (y.red() - x.red()) * k), round(x.green() + (y.green() - x.green()) * k),
                   round(x.blue() + (y.blue() - x.blue()) * k))
    mixed.setAlphaF(alpha)
    return mixed


class Glide(QObject):
    """A number that glides to where it is sent instead of jumping there: how far a control is into
    being hovered, pressed or selected. The widget it belongs to repaints as it moves."""

    def __init__(self, widget: QWidget, ms: int = 140, value: float = 0.0, moved=None):
        super().__init__(widget)
        self.value = value
        self.target = value
        self.moved = moved            # called, if given, whenever the number moves (for what depends on it besides paint)
        self._widget = widget
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(ms)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._moved)

    def _moved(self, value) -> None:
        self.value = float(value)
        if self.moved is not None:
            self.moved()
        self._widget.update()

    def to(self, target: float, now: bool = False) -> None:
        if target == self.target and not now:
            return
        self.target = target
        self._animation.stop()
        if now or not self._widget.isVisible():     # nobody is watching: just be there
            self._moved(target)
            return
        self._animation.setStartValue(self.value)
        self._animation.setEndValue(target)
        self._animation.start()
