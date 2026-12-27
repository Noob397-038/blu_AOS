"""Draw the pictures the machine shows before Blu AOS itself can: python3 image/render.py OUT_FOLDER

Everything is drawn by Blu AOS's own code (bluaos/shell/boot.py, the bundled fonts, bluaos/i18n.py), so
the boot loader's picture, the boot splash and the shell's boot animation are one picture, not three:

  OUT/grub/sky.png          the boot loader's background: the animation's sky, nothing on it yet
  OUT/plymouth/sky.png      the same sky, for the boot splash (a narrow strip it stretches to the screen)
  OUT/plymouth/card.png     the card with "blu AOS", as the animation holds it (the 1920x1080 design canvas)
  OUT/plymouth/big.png      the big ring, at its resting place
  OUT/plymouth/small.png    the small ring
  OUT/plymouth/label.png    "Blu AOS 1" under the card (the name and the generation, docs/VERSIONING.md)
  OUT/plymouth/msg-*.png    each message the boot screen can show (bluaos/i18n.py "boot.message.*"),
                            English over Bangla, white on the night at the bottom of the sky

Needs a Qt platform that draws off screen: QT_QPA_PLATFORM=offscreen.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from bluaos import fonts, i18n, theme  # noqa: E402
from bluaos.shell import boot  # noqa: E402
from bluaos.shell.cards import font  # noqa: E402

W, H = int(boot.DESIGN_W), int(boot.DESIGN_H)
MESSAGE_TOP = 952            # design canvas: just under the card (which ends at 930)
MESSAGE_HEIGHT = 128
# Messages that mean something is wrong with the machine also say how to send us its logs.
WITH_LOGS = ("disk-missing", "system-damaged", "state-damaged", "restarting", "display", "data-missing")


def messages() -> list[str]:
    prefix = "boot.message."
    return sorted(key[len(prefix):] for key in i18n.STRINGS if key.startswith(prefix) and key != prefix + "logs")


def sky(width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    p = QPainter(image)
    gradient = QLinearGradient(0, 0, 0, height)
    for stop, shade in theme.BOOT_SKY:
        gradient.setColorAt(stop, QColor(shade))
    p.fillRect(QRectF(0, 0, width, height), gradient)
    p.end()
    return image


def layers() -> dict[str, QImage]:
    """The animation's pieces where it holds them, each on a transparent canvas of the design size."""
    animation = boot.BootAnimation()
    animation.resize(W, H)
    animation._build_layers()
    pieces = animation._layers
    boxes = {
        "big": animation._ring_box(boot.BIG_RING),
        "card": boot.CARD.adjusted(-4, -4, 4, 4),
        "ink": boot.CARD,
        "plate": boot.CARD,
        "small": animation._ring_box(boot.SMALL_RING),
        "label": boot.LABEL,
    }
    out = {}
    for name, parts in (("big", ["big"]), ("card", ["card", "ink", "plate"]), ("small", ["small"]), ("label", ["label"])):
        image = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for part in parts:
            p.drawPixmap(QPointF(boxes[part].left(), boxes[part].top()), pieces[part])
        p.end()
        out[name] = image
    animation.deleteLater()
    return out


def message(code: str) -> QImage:
    """One message: English, then Bangla, then (for a fault) how to bring us the logs."""
    image = QImage(W, MESSAGE_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    lines = [(i18n.tr(f"boot.message.{code}", "en"), font(28, QFont.Weight.Medium), "#FFFFFF"),
             (i18n.tr(f"boot.message.{code}", "bn"), font(26, QFont.Weight.Medium), "#FFFFFF")]
    if code in WITH_LOGS:
        lines.append((f'{i18n.tr("boot.message.logs", "en")}  ·  {i18n.tr("boot.message.logs", "bn")}',
                      font(19), theme.BOOT_LABEL))
    y = 0.0
    for text, face, shade in lines:
        if face.family() != theme.FONT:
            face.setFamily(theme.FONT)
        p.setFont(face)
        p.setPen(QColor(shade))
        height = face.pixelSize() * 1.45
        p.drawText(QRectF(80, y, W - 160, height), Qt.AlignmentFlag.AlignCenter, text)
        y += height
    p.end()
    return image


def main(out: Path) -> int:
    app = QApplication.instance() or QApplication(["bluaos-render"])
    if not fonts.load():
        print("render.py: the bundled fonts did not load", file=sys.stderr)
        return 1
    (out / "grub").mkdir(parents=True, exist_ok=True)
    (out / "plymouth").mkdir(parents=True, exist_ok=True)
    sky(1280, 720).save(str(out / "grub" / "sky.png"))
    sky(8, H).save(str(out / "plymouth" / "sky.png"))
    for name, image in layers().items():
        image.save(str(out / "plymouth" / f"{name}.png"))
    for code in messages():
        message(code).save(str(out / "plymouth" / f"msg-{code}.png"))
    app.processEvents()
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1])))
