"""The installer's screens: Blu AOS from the boot splash on, no other name anywhere.

The window is the boot animation's sky. The animation itself carries on from where the boot splash
held it (BLUAOS_BOOT_FROM), leaves as it does in the shell, and the installer's panel comes up on the
sky. The panel is one page at a time:

    welcome    install, or (where Blu AOS is installed already) collect its logs
    check      how the computer starts, its disk, memory, Wi-Fi, graphics; the pendrive's own copy
    stop       what genuinely cannot work, and why; nothing is touched
    how        where there is a Blu AOS space: install in it and keep everything else, or erase a disk
    disk       which disk, when there is more than one
    confirm    the one question before anything is erased, naming exactly the disk
    keep       the one question before installing in a Blu AOS space, naming the disk and what stays
    install    progress, step by step
    done       remove the pendrive and restart
    error      where it stopped, that the disk (or the Blu AOS space) was left empty, where the log was saved
    collected  where the logs were saved

Long work (checking the pendrive, installing, collecting logs) runs on a thread of its own and reports
back through Qt signals, so the screen never freezes.
"""

import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QRadioButton,
                             QScrollArea, QVBoxLayout, QWidget)

from bluaos import i18n, version
from bluaos.installer import engine as engine_mod
from bluaos.installer import layout, logs
from bluaos.installer import power as power_mod
from bluaos.installer.machine import Disk, Finding, Machine, Space, blocking, disk_finding, size_text
from bluaos.shell.backdrop import paint_backdrop
from bluaos.shell.boot import BootAnimation

try:
    from PyQt6 import sip

    def sip_deleted(widget) -> bool:
        return sip.isdeleted(widget)
except ImportError:          # pragma: no cover
    def sip_deleted(widget) -> bool:
        return False

RUN = Path("/run/bluaos")
MARK = RUN / "installing"                    # names the disk (and the space) while an installation is under way
LEVEL_COLOURS = {"ok": "#37D5AA", "warn": "#F5BA5B", "stop": "#FB6980",        # the design's success, warning, danger
                 "busy": "#139BFF"}                                              # and its accent, for what is still going on
PANEL_WIDTH, PANEL_HEIGHT = 820, 520

# The design's language (it has no installer of its own): one of its panels, its type and its buttons.
STYLE = f"""
QFrame#panel {{ background: rgba(7, 22, 37, 238); border: 1px solid #22618E; border-radius: 12px; }}
QLabel {{ color: #F0F7FF; background: transparent; }}
QLabel#title {{ font-size: 22px; font-weight: 600; color: #F0F7FF; }}
QLabel#body {{ font-size: 15px; color: #A1B8CE; }}
QLabel#small {{ font-size: 13px; color: #6A859C; }}
QLabel#mark {{ font-size: 18px; font-weight: 600; color: #F0F7FF; }}
QLabel#rowname {{ font-size: 14px; color: #A1B8CE; }}
QLabel#rowvalue {{ font-size: 14px; color: #F0F7FF; }}
QLabel#rownote {{ font-size: 13px; color: #A1B8CE; }}
QLabel#disk {{ font-size: 19px; font-weight: 600; color: #FFFFFF; }}
QPushButton {{ font-size: 14px; padding: 10px 20px; border-radius: 8px; color: #F0F7FF;
              background: #0B2740; border: 1px solid #1F638D; }}
QPushButton:hover {{ background: #113D5B; }}
QPushButton:focus {{ border: 2px solid #139BFF; }}
QPushButton:disabled {{ color: rgba(240, 247, 255, 90); background: #071A2A; border: 1px solid #16344D; }}
QPushButton#primary {{ background: #0A63B4; border: 1px solid #199EFF; font-weight: 600; color: #FFFFFF; }}
QPushButton#primary:hover {{ background: #147CD3; }}
QPushButton#danger {{ background: #381322; border: 1px solid #A8324C; font-weight: 600; color: #FF9CAD; }}
QPushButton#danger:hover {{ background: #4A1A2D; }}
QPushButton#danger:disabled, QPushButton#primary:disabled {{ background: #071A2A; border: 1px solid #16344D; color: rgba(240, 247, 255, 90); }}
QPushButton#quiet {{ background: transparent; border: none; color: #65C5FF; padding: 8px 12px; }}
QPushButton#primary:focus, QPushButton#danger:focus, QPushButton#quiet:focus {{ border: 2px solid #65C5FF; }}
QRadioButton {{ color: #F0F7FF; font-size: 14px; spacing: 10px; padding: 8px; }}
QRadioButton:disabled {{ color: rgba(240, 247, 255, 90); }}
QRadioButton::indicator {{ width: 12px; height: 12px; border-radius: 8px; border: 2px solid #1F638D; background: #0B2740; }}
QRadioButton::indicator:checked {{ border: 2px solid #65C5FF; background: #139BFF; }}
QRadioButton::indicator:disabled {{ border: 2px solid #16344D; background: #071A2A; }}
QProgressBar {{ background: #0E2C40; border: none; border-radius: 5px; height: 10px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0865C0, stop:1 #37B6FF); border-radius: 5px; }}
QScrollArea#rows, QWidget#rowsinside {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #15547A; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
"""


def brand_mark(side: int) -> QPixmap:
    """Blu AOS's mark: four lit squares, `side` pixels across."""
    picture = QPixmap(side, side)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cell = side * 16 / 37
    for i in range(4):
        square = QRectF((i % 2) * (side - cell), (i // 2) * (side - cell), cell, cell)
        fill = QLinearGradient(square.topLeft(), square.bottomRight())
        fill.setColorAt(0.0, QColor("#38BAFF"))
        fill.setColorAt(1.0, QColor("#126BFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(square, cell / 4, cell / 4)
    p.end()
    return picture


# A size as size_text writes it ("107 GB", with the space) or a share ("29%"): not the 0 in "nvme0n1", nor a
# maker's "500GB" in a disk's model name.
FIGURE = re.compile(r"\d[\d.,]*(?= (?:TB|GB|GiB|MB|MiB)\b|%)")


def figures(text: str, language: str) -> str:
    """Sizes and shares in the language's own digits ("৩০ GiB" in Bangla, as its own sentences have them);
    names with figures in them (nvme0n1, virtio-pci) and Blu AOS's version stay as they are."""
    return FIGURE.sub(lambda found: i18n.digits(found.group(0), language), text) if language == "bn" else text


def tr(key: str, language: str, **params) -> str:
    text = i18n.tr(key, language)
    shown = {name: figures(value, language) if isinstance(value, str) else i18n.digits(str(value), language)
             for name, value in params.items()}                 # a bare number ("{percent}%") is a figure too
    return text.format(**shown) if params else text


def words(value: str, language: str) -> str:
    """A finding's value: an i18n key, or a name or size that stays as it is (in the language's digits)."""
    return tr(value, language) if value.startswith("installer.") else figures(value, language)


class Worker(QObject):
    """Runs one job on its own thread. The job is handed a function to report (step, 0..1) with."""
    progressed = pyqtSignal(str, float)
    finished = pyqtSignal(object)

    def start(self, job: Callable[[Callable[[str, float], None]], object]) -> None:
        def body() -> None:
            try:
                result = job(lambda step, done: self.progressed.emit(step, float(done)))
            except Exception as error:          # the job's own failure is its result
                result = error
            self.finished.emit(result)
        threading.Thread(target=body, name="blu-installer", daemon=True).start()


class InstallerWindow(QWidget):
    page_changed = pyqtSignal(str)

    def __init__(self, machine: Machine | None = None, make_engine: Callable[..., object] | None = None,
                 places: logs.LogPlace | None = None, power: Callable[[str], None] | None = None,
                 verify: Callable[[Callable[[str, float], None]], bool] | None = None,
                 collect: Callable[[Disk], dict] | None = None, boot_from: float | None = None,
                 language: str = "en", keep: Callable[[], int] | None = None):
        super().__init__()
        self.setWindowTitle("Blu AOS")
        self.machine = machine or Machine()
        self.make_engine = make_engine or self._real_engine
        self.places = places or logs.LogPlace()
        self.power = power or power_mod.power
        self.keep_for_restart = keep or power_mod.keep_for_restart
        self._kept_for_restart: set[str] = set()
        self.verify_job = verify or self._verify_pendrive
        self.collect_job = collect or self._collect_from
        self.language = language
        self.page = ""
        self.findings: list[Finding] = []
        self.disks: list[Disk] = []
        self.spaces: list[Space] = []
        self.chosen: Disk | None = None
        self.space: Space | None = None             # chosen: install in this Blu AOS space, keep the rest
        self.installed: Disk | None = None
        self.pendrive = {"state": "waiting", "percent": 0}      # waiting, checking, ok, bad
        self.step = ""
        self.fraction = 0.0
        self.outcome: dict = {}
        self.workers: list[Worker] = []
        self.setStyleSheet(STYLE)

        self.panel = QFrame(self)
        self.panel.setObjectName("panel")
        self.panel.hide()
        self.box = QVBoxLayout(self.panel)
        self.box.setContentsMargins(44, 36, 44, 36)
        self.box.setSpacing(14)

        self.animation = BootAnimation(self)
        self.animation.finished.connect(self._intro_done)
        self._boot_from = boot_from

        # The display server may change the screen's size after the installer has started (it settles on the
        # screen's own mode): the window goes with it, as the shell's does.
        app = QGuiApplication.instance()
        if app is not None:
            app.primaryScreenChanged.connect(self._fit_screen)
            if app.primaryScreen() is not None:
                app.primaryScreen().geometryChanged.connect(self._fit_screen)
        # ... and, in case the change is never announced, a look every two seconds for the first minute.
        self._fits = 0
        self._fit_timer = QTimer(self)
        self._fit_timer.setInterval(2000)
        self._fit_timer.timeout.connect(self._fit_now_and_then)
        self._fit_timer.start()

    # --- starting ---------------------------------------------------------------------------------------------

    def begin(self) -> None:
        """Look at the machine, then let the animation leave and the first page come up."""
        self.installed = self.machine.installed()
        unfinished = self._unfinished()
        if self._boot_from is None:
            self._intro_done()
        else:
            self.animation.start(at=self._boot_from)
        if unfinished:
            QTimer.singleShot(0, lambda: self._clean_unfinished(unfinished))

    def _intro_done(self) -> None:
        if not self.page:
            self.show_page("welcome")

    # --- pages ------------------------------------------------------------------------------------------------

    def show_page(self, page: str) -> None:
        self.page = page
        self.waiting = self.bar = self.step_label = self.pendrive_value = None   # what the last page had, gone with it
        self.rows_area = None
        self.buttons: dict[str, QPushButton] = {}
        while self.box.count():
            item = self.box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            elif item.layout() is not None:
                self._drop_layout(item.layout())
        getattr(self, f"_page_{page}")()
        self.panel.show()
        self.panel.raise_()
        self._place_panel()
        QTimer.singleShot(0, self._place_panel)     # again once the page's rows know their height
        self.page_changed.emit(page)

    def _drop_layout(self, inner) -> None:
        while inner.count():
            item = inner.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout() is not None:
                self._drop_layout(item.layout())

    def _t(self, key: str, **params) -> str:
        return tr(key, self.language, **params)

    def _label(self, text: str, name: str = "body") -> QLabel:
        label = QLabel(text)
        label.setObjectName(name)
        label.setWordWrap(True)
        self.box.addWidget(label)
        return label

    def _header(self, key: str) -> None:
        top = QHBoxLayout()
        squares = QLabel()                                                # the mark's four squares, as the rail has them
        squares.setPixmap(brand_mark(22))
        top.addWidget(squares)
        top.addSpacing(8)
        mark = QLabel('<span style="color:#139BFF">Blu</span> AOS')      # the product's name, as the frame writes it
        mark.setObjectName("mark")
        mark.setTextFormat(Qt.TextFormat.RichText)
        top.addWidget(mark)
        top.addStretch(1)
        other = "bn" if self.language == "en" else "en"
        switch = QPushButton(i18n.LANGUAGES[other])
        switch.setObjectName("quiet")
        switch.clicked.connect(lambda: self.set_language(other))
        top.addWidget(switch)
        self.box.addLayout(top)
        self._label(self._t(key), "title")

    def _buttons(self, *buttons: tuple[str, str, Callable[[], None], bool]) -> list[QPushButton]:
        """(text key, style, action, enabled) from left to right; the first one has the keyboard."""
        if getattr(self, "rows_area", None) is None:
            self.box.addStretch(1)                  # (a page with rows lets them have the room)
        row = QHBoxLayout()
        row.addStretch(1)
        made = []
        for key, style, action, enabled in buttons:
            button = QPushButton(self._t(key))
            button.setObjectName(style)
            button.setEnabled(enabled)
            button.clicked.connect(action)
            row.addWidget(button)
            made.append(button)
        self.box.addLayout(row)
        if made and made[0].isEnabled():
            self._focus_later(made[0])
        self.buttons = {key: button for (key, *_), button in zip(buttons, made)}
        return made

    def _version(self) -> None:
        """The first and the last screen say which Blu AOS this is (docs/VERSIONING.md)."""
        label = self._label(version.current().name, "small")
        label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.version_label = label

    def _focus_later(self, button: QPushButton) -> None:
        """A page's widgets show one turn of the event loop after it is built; the keyboard goes to `button` then."""
        QTimer.singleShot(0, lambda: button.setFocus() if not sip_deleted(button) and button.isVisible() else None)

    def _page_welcome(self) -> None:
        self._header("installer.title")
        self._label(self._t("installer.welcome.installed" if self.installed else "installer.welcome.body"))
        actions = [("installer.start", "primary", self.check, True)]
        if self.installed is not None:
            actions.append(("installer.collect", "", self.collect, True))
        actions.append(("installer.power_off", "", lambda: self.power("poweroff"), True))
        self._buttons(*actions)
        self._version()

    def _page_check(self) -> None:
        stopped = bool(blocking(self.findings)) or self.pendrive["state"] == "bad"
        self._header("installer.stop.title" if stopped else "installer.check.title")
        if stopped:
            self._label(self._t("installer.stop.body"))
        # The rows scroll when they are more than the screen holds (a small screen, a long note): the buttons
        # below them always keep their place and size.
        inside = QWidget()
        inside.setObjectName("rowsinside")
        rows = QVBoxLayout(inside)
        rows.setContentsMargins(0, 0, 6, 0)
        rows.setSpacing(self.box.spacing())
        for finding in self.findings:
            self._row(finding, rows)
        self.pendrive_value = self._row(self._pendrive_finding(), rows)
        rows.addStretch(1)
        area = QScrollArea()
        area.setObjectName("rows")
        area.setWidget(inside)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.box.addWidget(area, 1)
        self.rows_area = area
        if stopped:
            self._buttons(("installer.power_off", "primary", lambda: self.power("poweroff"), True),
                          ("installer.back", "", lambda: self.show_page("welcome"), True))
        else:
            self._buttons(("installer.continue", "primary", self.after_check, True),
                          ("installer.back", "", lambda: self.show_page("welcome"), True))

    def _row(self, finding: Finding, into: QVBoxLayout | None = None) -> QLabel:
        into = into if into is not None else self.box
        line = QHBoxLayout()
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {LEVEL_COLOURS.get(finding.level, '#FFFFFF')}; font-size: 14px;")
        dot.setFixedWidth(22)
        name = QLabel(self._t(f"installer.check.{finding.key}"))
        name.setObjectName("rowname")
        name.setFixedWidth(150)
        value = QLabel(words(finding.value, self.language))
        value.setObjectName("rowvalue")
        value.setWordWrap(True)
        line.addWidget(dot)
        line.addWidget(name)
        line.addWidget(value, 1)
        into.addLayout(line)
        if finding.note:
            note = QLabel(self._t(finding.note, **finding.params))
            note.setObjectName("rownote")
            note.setWordWrap(True)
            note.setContentsMargins(172, 0, 0, 4)
            into.addWidget(note)
        return value

    def _pendrive_finding(self) -> Finding:
        state = self.pendrive["state"]
        if state == "ok":
            return Finding("pendrive", "ok", "installer.check.pendrive_ok")
        if state == "bad":
            return Finding("pendrive", "stop", "installer.check.pendrive_bad")
        return Finding("pendrive", "busy", self._t("installer.check.pendrive_checking", percent=self.pendrive["percent"]))

    def _page_disk(self) -> None:
        self._header("installer.disk.title")
        self._label(self._t("installer.disk.body"))
        self.disk_choice = QButtonGroup(self)
        for index, disk in enumerate(self.disks):
            option = QRadioButton(f"{self._describe(disk)}\n{self._contents(disk)}")
            option.setChecked(disk is self.chosen or (self.chosen is None and index == 0))
            self.disk_choice.addButton(option, index)
            self.box.addWidget(option)
        if not self.disks:                          # said, not left blank
            self._label(self._t("installer.disk.none"), "small")
        self._buttons(("installer.continue", "primary", lambda: self.choose(self.disks[max(self.disk_choice.checkedId(), 0)]),
                       bool(self.disks)),
                      ("installer.back", "", lambda: self.show_page("how" if self.spaces else "check"), True))

    def _page_how(self) -> None:
        self._header("installer.how.title")
        self.how_choice = QButtonGroup(self)
        chosen = False
        for index, space in enumerate(self.spaces):
            usable = self._space_fits(space)
            lines = [self._t("installer.how.keep"), self._describe(space.disk), self._space_text(space)]
            if not usable:
                lines.append(self._t("installer.how.small", need=size_text(layout.least(
                    self.machine.memory() or 4 * layout.GIB, layout.fixed_models(space.disk.transport), self._carried()))))
            option = QRadioButton("\n".join(lines))
            option.setEnabled(usable)
            option.setChecked(usable and not chosen)
            chosen = chosen or usable
            self.how_choice.addButton(option, index)
            self.box.addWidget(option)
        erase = QRadioButton(f"{self._t('installer.confirm.erase')}\n{self._t('installer.disk.body')}")
        erase.setEnabled(bool(self.disks))
        erase.setChecked(not chosen and bool(self.disks))
        self.how_choice.addButton(erase, len(self.spaces))
        self.box.addWidget(erase)
        self._label(self._t("installer.how.keep_note"), "small")
        self._buttons(("installer.continue", "primary", self.after_how, chosen or bool(self.disks)),
                      ("installer.back", "", lambda: self.show_page("check"), True))

    def _carried(self) -> int:
        """The pendrive's models, as the check and the installation plan for them (a stand-in machine: none)."""
        return self.machine.carried() if hasattr(self.machine, "carried") else 0

    def _space_fits(self, space: Space) -> bool:
        try:
            layout.plan_space(space.start, space.end, self.machine.memory() or 4 * layout.GIB,
                              space.numbers(len(layout.HEAD) + 2), layout.fixed_models(space.disk.transport),
                              self._carried())
        except layout.TooSmall:
            return False
        return True

    def _space_text(self, space: Space) -> str:
        text = self._t("installer.how.space", size=size_text(space.size))
        if space.kept_names:
            text += " · " + self._t("installer.how.kept", what=", ".join(space.kept_names))
        return text

    def _describe(self, disk: Disk) -> str:
        return " · ".join(part for part in (disk.model, figures(size_text(disk.size), self.language), disk.path) if part)

    def _contents(self, disk: Disk) -> str:
        if not disk.contents:
            return self._t("installer.disk.empty")
        what = ", ".join(dict.fromkeys(self._t(f"installer.disk.has_{kind}") for kind in disk.contents))
        return self._t("installer.disk.has", what=what)

    def _page_confirm(self) -> None:
        self._header("installer.confirm.title")
        assert self.chosen is not None
        self._label(self._describe(self.chosen), "disk")
        self._label(self._contents(self.chosen), "rowvalue")
        finding = disk_finding(self.chosen, self.machine.memory(), self._carried())
        if finding.note:
            self._label(self._t(finding.note, **finding.params), "rownote")
        self._label(self._t("installer.confirm.body"))
        ready = self.pendrive["state"] == "ok"
        back = "disk" if len(self.disks) > 1 else "how" if self.spaces else "check"
        self._buttons(("installer.back", "", lambda: self.show_page(back), True),
                      ("installer.confirm.erase", "danger", self.install, ready))
        self._focus_later(self.buttons["installer.back"])    # Erase is never what Enter does by itself
        if not ready:
            self.waiting = self._label(self._t("installer.confirm.waiting", percent=self.pendrive["percent"]), "small")

    def _page_keep(self) -> None:
        self._header("installer.keep.title")
        space = self.space
        assert space is not None
        self._label(self._describe(space.disk), "disk")
        self._label(self._space_text(space), "rowvalue")
        if space.kind == "bluaos":
            self._label(self._t("installer.keep.replaces"), "rownote")
        self._label(self._t("installer.keep.body"))
        ready = self.pendrive["state"] == "ok"
        style = "danger" if space.kind == "bluaos" else "primary"      # an older Blu AOS in it is replaced
        self._buttons(("installer.back", "", lambda: self.show_page("how"), True),
                      ("installer.keep.install", style, self.install, ready))
        self._focus_later(self.buttons["installer.back"])    # as on the erase question: never Enter by itself
        if not ready:
            self.waiting = self._label(self._t("installer.confirm.waiting", percent=self.pendrive["percent"]), "small")

    def _page_install(self) -> None:
        self._header("installer.install.title")
        self._label(self._t("installer.install.body"))
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setValue(int(self.fraction * 1000))
        self.box.addWidget(self.bar)
        self.step_label = self._label(self._t(f"installer.step.{self.step}") if self.step else "", "small")
        self.box.addStretch(1)

    def _on_its_own_disk(self) -> bool:
        """Whether the installer started from the disk it installed on (the BOOT partition on blu2's SSD): then it
        never says "remove the pendrive", which would be that disk."""
        try:
            return self.chosen is not None and self.machine.medium_disk() == self.chosen.path
        except (AttributeError, OSError, ValueError):
            return False

    def _page_done(self) -> None:
        self._header("installer.done.title")
        self._label(self._t("installer.done.body_same_disk" if self._on_its_own_disk() else "installer.done.body"))
        code = self.outcome.get("key_code", "")
        if code:
            self._label(self._t("installer.done.key", code=f"{code[:4]} {code[4:]}"))
        # Installed: the disk is flushed and let go of, so the kernel restarts at once, pendrive in or out.
        self._buttons(("installer.restart", "primary", lambda: self.power("reboot", at_once=True), True),
                      ("installer.power_off", "", lambda: self.power("poweroff", at_once=True), True))
        self._version()
        # The pendrive comes out next: what pressing Restart will need from it is kept in memory (again: new since).
        self._keep_for_restart_now("done")

    def _keep_for_restart_now(self, moment: str) -> None:
        """Keep in memory what the running programs need from the pendrive (power.keep_for_restart), once at each
        moment ("install": it starts, the pendrive surely in; "done"), on a thread of its own."""
        if moment in self._kept_for_restart:
            return
        self._kept_for_restart.add(moment)

        def keep() -> None:
            kept = self.keep_for_restart()
            print(f"bluaos-installer: kept {kept // (1024 * 1024)} MiB more in memory for the restart ({moment})",
                  flush=True)
        threading.Thread(target=keep, name="blu-installer-keep", daemon=True).start()

    def _page_error(self) -> None:
        self._header("installer.error.title")
        step = self.outcome.get("step", "")
        if step in engine_mod.STEPS:
            self._label(self._t("installer.error.where", step=self._t(f"installer.step.{step}")))
        clean = self.outcome.get("clean", True)
        if self.outcome.get("space"):
            self._label(self._t("installer.error.clean_space" if clean else "installer.error.not_clean_space"))
        else:
            self._label(self._t("installer.error.clean" if clean else "installer.error.not_clean"))
        saved = self.outcome.get("saved", "")
        self._label(self._t("installer.logs.saved", file=saved) if saved else self._t("installer.logs.not_saved"), "rownote")
        self._buttons(("installer.try_again", "primary", lambda: self.show_page("welcome"), True),
                      ("installer.power_off", "", lambda: self.power("poweroff"), True))

    def _page_collect(self) -> None:
        self._header("installer.collect.title")
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)                              # no knowing how long: it moves
        self.box.addWidget(self.bar)
        self.box.addStretch(1)

    def _page_collected(self) -> None:
        self._header("installer.collect.done")
        if not self.outcome.get("machine", True):
            self._label(self._t("installer.collect.none"))
        saved = self.outcome.get("saved", "")
        self._label(self._t("installer.logs.saved", file=saved) if saved else self._t("installer.logs.not_saved"))
        self._buttons(("installer.power_off", "primary", lambda: self.power("poweroff"), True),
                      ("installer.back", "", lambda: self.show_page("welcome"), True))

    # --- what the buttons do ----------------------------------------------------------------------------------

    def set_language(self, language: str) -> None:
        if i18n.is_language(language):
            self.language = language
            self.show_page(self.page)

    def check(self) -> None:
        self.findings = self.machine.findings()
        self.disks = self.machine.disks()
        self.spaces = self.machine.spaces()
        if self.pendrive["state"] == "waiting":
            self.pendrive["state"] = "checking"
            worker = self._worker(self._pendrive_progress, self._pendrive_done)
            worker.start(self.verify_job)
        self.show_page("check")

    def after_check(self) -> None:
        if self.spaces:
            self.show_page("how")
        elif len(self.disks) == 1:
            self.choose(self.disks[0])
        else:
            self.show_page("disk")

    def after_how(self) -> None:
        picked = self.how_choice.checkedId()
        if 0 <= picked < len(self.spaces):
            self.choose_space(self.spaces[picked])
        elif len(self.disks) == 1:
            self.choose(self.disks[0])
        elif self.disks:
            self.show_page("disk")

    def choose_space(self, space: Space) -> None:
        if not self._space_fits(space):
            return
        self.chosen, self.space = space.disk, space
        self.show_page("keep")

    def choose(self, disk: Disk) -> None:
        self.chosen, self.space = disk, None
        finding = disk_finding(disk, self.machine.memory(), self._carried())
        if finding.level == "stop":
            self.findings = [f for f in self.findings if f.key != "disk"] + [finding]
            self.show_page("check")
            return
        self.show_page("confirm")

    def install(self) -> None:
        if self.chosen is None or self.pendrive["state"] != "ok" or self.page not in ("confirm", "keep"):
            return
        disk = self.chosen
        space = self.space if self.page == "keep" else None
        if space is None and getattr(self.machine, "space_only", lambda: False)():
            return                                  # the medium says a Blu AOS space only: never a whole disk
        self.step, self.fraction = "prepare", 0.0
        try:
            RUN.mkdir(parents=True, exist_ok=True)
            MARK.write_text(disk.path + "\n" + (f"space {space.start} {space.end} {disk.sector}\n" if space else ""))
        except OSError:
            pass
        self.show_page("install")
        self._keep_for_restart_now("install")       # before the models' copy pushes the running programs out of memory
        basic = any(f.key == "graphics" and f.level == "warn" for f in self.findings)
        job_engine = self.make_engine(disk, self.machine.memory(), self.machine.boot_mode(), basic, space=space)

        def job(report: Callable[[str, float], None]) -> dict:
            job_engine.progress = report
            try:
                job_engine.run()
            except engine_mod.InstallError as error:
                clean = job_engine.clean()
                return {"ok": False, "step": error.step, "detail": error.detail, "clean": clean,
                        "space": space is not None}
            return {"ok": True, "key_code": getattr(job_engine, "key_code", "")}
        worker = self._worker(self._install_progress, self._install_done)
        worker.start(job)

    def collect(self) -> None:
        self.show_page("collect")
        disk = self.installed
        worker = self._worker(lambda step, done: None, self._collect_done)
        worker.start(lambda report: self.collect_job(disk))

    # --- results from the threads ---------------------------------------------------------------------------

    def _worker(self, progressed, finished) -> Worker:
        worker = Worker(self)
        worker.progressed.connect(progressed)
        worker.finished.connect(finished)
        self.workers.append(worker)
        return worker

    def _pendrive_progress(self, step: str, done: float) -> None:
        percent = int(done * 100)
        if percent == self.pendrive["percent"]:
            return
        self.pendrive["percent"] = percent
        shown = getattr(self, "pendrive_value", None)
        if self.page == "check" and shown is not None and not sip_deleted(shown):
            shown.setText(words(self._pendrive_finding().value, self.language))   # the rest stays where it is
        elif self.page == "check":
            self.show_page("check")
        elif self.page in ("confirm", "keep") and getattr(self, "waiting", None) is not None:
            self.waiting.setText(self._t("installer.confirm.waiting", percent=percent))

    def _pendrive_done(self, result) -> None:
        self.pendrive["state"] = "ok" if result is True else "bad"
        if self.page in ("check", "confirm", "keep"):
            self.show_page("check" if self.pendrive["state"] == "bad" else self.page)

    def _install_progress(self, step: str, done: float) -> None:
        changed = step != self.step
        self.step, self.fraction = step, done
        if self.page == "install" and self.bar is not None:
            self.bar.setValue(int(done * 1000))
            if changed:
                self.step_label.setText(self._t(f"installer.step.{step}"))

    def _install_done(self, result) -> None:
        if isinstance(result, Exception):
            result = {"ok": False, "step": self.step, "detail": repr(result), "clean": False,
                      "space": self.space is not None}
        try:
            MARK.unlink()
        except OSError:
            pass
        kind = "install-done" if result.get("ok") else "install-failed"
        saved = self.places.save(kind, logs.session(extra={"result.txt": repr(result)}))
        self.outcome = {**result, "saved": saved}
        self.show_page("done" if result.get("ok") else "error")

    def _collect_done(self, result) -> None:
        if isinstance(result, Exception):
            result = {"machine": False, "files": {"collect-error.txt": repr(result).encode()}}
        files = {**logs.session(), **result.get("files", {})}
        saved = self.places.save("collected", files)
        self.outcome = {"machine": result.get("machine", False), "saved": saved}
        self.show_page("collected")

    # --- the real machine's jobs ------------------------------------------------------------------------------

    def _real_engine(self, disk: Disk, memory: int, boot_mode: str, basic: bool, space: Space | None = None):
        log = engine_mod.Log(str(RUN / "install.log"))
        return engine_mod.Engine(disk, memory, engine_mod.Source.from_medium(), log, boot_mode=boot_mode,
                                 basic_graphics=basic, driver_key=self.machine.driver_key(),
                                 driver_config=self.machine.driver_config(), space=space)

    @staticmethod
    def _verify_pendrive(report: Callable[[str, float], None]) -> bool:
        """Read the pendrive's whole system image through dm-verity: a block that fails its check fails here,
        before any disk is touched."""
        source = engine_mod.Source.from_medium()
        done = 0
        try:
            with open(source.image, "rb", buffering=0) as image:
                while done < source.image_size:
                    chunk = image.read(min(engine_mod.CHUNK, source.image_size - done))
                    if not chunk:
                        return False
                    done += len(chunk)
                    report("pendrive", done / source.image_size)
        except OSError:
            return False
        return True

    def _collect_from(self, disk: Disk | None) -> dict:
        if disk is None:
            return {"machine": False, "files": {}}
        from bluaos.installer.engine import VG, part_path
        plan_numbers = {p.name: p.number for p in layout.plan(max(disk.size, layout.MIN_DISK), 4 * layout.GIB).parts}
        # Found by their GPT names: in a Blu AOS space the parts have other numbers than on a whole disk.
        listing = subprocess.run(["lsblk", "-nrpo", "PATH,PARTLABEL", disk.path], capture_output=True, text=True,
                                 check=False).stdout
        named = dict(reversed(line.split(" ", 1)) for line in listing.splitlines() if " " in line)

        def part(name: str) -> str:
            return named.get(f"bluaos-{name}") or part_path(disk.path, plan_numbers[name])
        where = RUN / "collect"
        mounted = []

        def attach(device: str, name: str, *options: str) -> Path | None:
            folder = where / name
            folder.mkdir(parents=True, exist_ok=True)
            done = subprocess.run(["mount", "-o", ",".join(("ro",) + options), device, str(folder)],
                                  capture_output=True, check=False)
            if done.returncode != 0:
                return None
            mounted.append(folder)
            return folder

        # Its own volume group, by the pool it is on: each installation has a name of its own (older ones, "bluaos").
        named_vg = subprocess.run(["pvs", "--noheadings", "-o", "vg_name", part("pool")], capture_output=True,
                                  text=True, check=False).stdout.split()
        vg = named_vg[0] if named_vg else VG
        subprocess.run(["vgchange", "-ay", vg], capture_output=True, check=False)
        try:
            state = attach(part("state"), "state", "noload")
            data = attach(f"/dev/{vg}/data", "data", "noload")
            boot = attach(part("boot"), "boot")
            files = logs.collect(state, data, boot)
        finally:
            for folder in reversed(mounted):
                subprocess.run(["umount", str(folder)], capture_output=True, check=False)
            subprocess.run(["vgchange", "-an", vg], capture_output=True, check=False)
        return {"machine": True, "files": files}

    # --- an installation the previous run of the installer did not finish -----------------------------------

    @staticmethod
    def _unfinished() -> str:
        try:
            return MARK.read_text().strip()
        except OSError:
            return ""

    def _clean_unfinished(self, mark: str) -> None:
        """The installer stopped half way (it was restarted): empty that disk, or only its Blu AOS space when
        that was the choice, save the log, say so."""
        lines = mark.splitlines()
        path = lines[0].strip() if lines else ""
        space = next((line.split()[1:] for line in lines[1:] if line.startswith("space ")), None)
        if space is not None and len(space) == 3 and all(word.isdigit() for word in space):
            start, end, sector = (int(word) for word in space)
            clean = engine_mod.clean_space(engine_mod.Log(str(RUN / "install.log")), path, sector, start, end)
        elif space is not None:
            clean = False                       # the mark is damaged: nothing is erased on a guess
        else:
            clean = all(subprocess.run(argv, capture_output=True, check=False).returncode == 0
                        for argv in (["wipefs", "-a", "-f", path], ["sgdisk", "--zap-all", path]))
        try:
            MARK.unlink()
        except OSError:
            pass
        saved = self.places.save("install-failed", logs.session(extra={"result.txt": "the installer stopped half way"}))
        self.outcome = {"ok": False, "step": "", "clean": clean, "saved": saved, "space": space is not None}
        self.show_page("error")

    # --- the screen and the keyboard ----------------------------------------------------------------------------

    def _fit_now_and_then(self) -> None:
        self._fits += 1
        screen = QGuiApplication.primaryScreen()
        if screen is not None and self.isVisible() and self.geometry() != screen.geometry():
            self._fit_screen()
        if self._fits >= 30:
            self._fit_timer.stop()

    def _fit_screen(self, *_) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())

    def keyPressEvent(self, event) -> None:
        """Enter presses the button that has the keyboard (a plain window's buttons take only Space)."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            focused = self.focusWidget()
            if isinstance(focused, QPushButton) and focused.isEnabled() and focused.isVisible():
                focused.click()
                return
        super().keyPressEvent(event)

    # --- drawing ------------------------------------------------------------------------------------------------

    def _place_panel(self) -> None:
        width = min(PANEL_WIDTH, int(self.width() * 0.92))
        wanted = self.panel.sizeHint().height()
        area = getattr(self, "rows_area", None)
        if area is not None and not sip_deleted(area) and area.widget() is not None:
            # As tall as all its rows, when the screen has the room; they scroll only when it has not.
            wanted += area.widget().sizeHint().height() - area.sizeHint().height()
        height = min(max(PANEL_HEIGHT, wanted), int(self.height() * 0.92))
        self.panel.setGeometry((self.width() - width) // 2, (self.height() - height) // 2, width, height)

    def resizeEvent(self, event) -> None:
        self.animation.setGeometry(self.rect())
        self._place_panel()

    def paintEvent(self, event) -> None:
        """The design's backdrop (the dashboard's deep blue glow and its faint grid) under the installer's panel."""
        p = QPainter(self)
        paint_backdrop(p, self.width(), self.height(), mark=False)
        p.end()


def boot_from() -> float | None:
    """Where the boot animation carries on from: the splash's hold (BLUAOS_BOOT_FROM), or not at all."""
    value = os.environ.get("BLUAOS_BOOT_FROM", "")
    try:
        return float(value) if value else None
    except ValueError:
        return None

