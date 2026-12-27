"""Entry point: python3 -m bluaos [--dev]"""

import argparse
import os
import signal
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

# Imported before QApplication exists: WebEngine requires it.
from bluaos import collector, display, fallback, fonts, repair, setup, webengine
from bluaos.blulink import BluLink, link_path
from bluaos.display import DisplayService, FixedDisplaySource, XrandrDisplaySource
from bluaos.power import SystemPowerSource
from bluaos.shell.window import ShellWindow
from bluaos.stubs.power import StubPowerSource

SOFTWARE_FLAG = "--disable-gpu"


def needs_setup(force: bool = False) -> bool:
    """First boot: the wizard has never finished. `force` is the --setup developer flag."""
    return force or not setup.is_complete()


def dev_power(window: ShellWindow, action: str) -> None:
    """--dev: the machine is left alone, so show what would have followed. "Power off" ends the
    shell, "Reboot" plays the boot animation again, "Sleep" only says so."""
    if action == "power_off":
        window.leave()
    elif action == "reboot":
        window.shutdown.dismiss()
        window.play_boot(skippable=True)
    else:
        print(f"bluaos --dev: {action} was confirmed; the machine was left as it is", file=sys.stderr)


def prepare_rendering(remote: bool) -> None:
    """Has to happen before the application exists. A screen served by a VNC server has no graphics
    card behind it that is any use: pictures drawn on one have to be fetched back and copied to the
    server, the whole window at a time. There the apps' pages are drawn in ordinary memory instead,
    which is several times quicker, and only what changed is sent. On a screen of the machine's own
    nothing is changed: the graphics card composes the pages."""
    if not remote:
        return
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if SOFTWARE_FLAG not in flags.split():
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"{flags} {SOFTWARE_FLAG}".strip()


def boot_from() -> float:
    """Where the boot animation begins: right after the machine started, the boot splash is still holding
    its card (scripts/session.sh says so in BLUAOS_BOOT_FROM), and the animation carries on from there."""
    try:
        return max(0.0, float(os.environ.get("BLUAOS_BOOT_FROM", "") or 0.0))
    except ValueError:
        return 0.0


def startup_scale() -> float:
    """How much larger than life to draw the shell this time: what Settings chose, or what suits the
    monitor. It is wanted before Qt exists, so the X server is asked directly; anywhere else, life-size."""
    if os.environ.get("QT_QPA_PLATFORM", "xcb") != "xcb" or not XrandrDisplaySource.usable():
        return 1.0
    return DisplayService(XrandrDisplaySource(fresh_for=2.0)).scale_wanted()


# Why a copy of Blu AOS must not be given to a customer, in words (bluaos.repair.release_blockers).
RELEASE_BLOCKERS = {
    "repair.placeholders": "the repair unlock's two secrets are development placeholders written in bluaos/repair.py",
    "repair.fixed_secrets": "the repair unlock checks fixed secrets that are the same on every machine",
}


def release_check() -> int:
    """What a release build runs first: 0 if this copy may be given to a customer, 1 (and why) if it may not."""
    found = repair.release_blockers()
    if not found:
        print("bluaos: nothing here blocks a release")
        return 0
    print("bluaos: NOT FIT FOR RELEASE:", file=sys.stderr)
    for blocker in found:
        print(f"  - {RELEASE_BLOCKERS.get(blocker, blocker)}", file=sys.stderr)
    return 1


def machine() -> dict:
    """The real machine, for every part of the shell that has one to talk to. This is the only place
    the shell is handed it: built anywhere else (a test, a script) it gets stand-ins that can touch
    nothing. Nothing here is invented: where the machine has no such thing yet (a catalogue of apps,
    an organisation's web policy), the shell is handed that fact, and shows nothing in its place."""
    from bluaos.battery import SystemBatterySource
    from bluaos.browser import MemoryVault, NoPolicy
    from bluaos.appinstall import APPS as APPS_FOLDER
    from bluaos.library import NoCatalogue
    from bluaos.system.alerts import SystemNotificationSource
    from bluaos.system.controls import SystemControlsSource
    from bluaos.system.firewall import SystemFirewall
    from bluaos.system.keyboard import XkbKeyboardSource
    from bluaos.system.machine import SystemMachineSource
    from bluaos.system.processes import SystemTaskSource
    from bluaos.system.repair import MachineTools
    from bluaos.system.setup import SystemSetupSource
    from bluaos.system.storage import SystemStorage
    from bluaos.updates import SystemUpdateSource
    controls, battery = SystemControlsSource(), SystemBatterySource()
    return {"controls_source": controls, "battery_source": battery,
            "task_source": SystemTaskSource(), "storage_source": SystemStorage(),
            "machine_source": SystemMachineSource(),
            "notification_source": SystemNotificationSource(battery, sign_in=controls.sign_in),
            # The App Library lists the app server's apps (bluaos/apphost.py) wherever the system can install them;
            # 1.2.31.7-1.2.33.7 passed NoCatalogue here, so on a real machine there was no App Library at all.
            "library_source": None if APPS_FOLDER.is_dir() else NoCatalogue(),
            "setup_source": SystemSetupSource(controls),
            "policy_source": NoPolicy(), "vault_source": MemoryVault(), "keyboard_source": XkbKeyboardSource(),
            "repair_source": MachineTools(), "firewall_source": SystemFirewall(),
            "update_source": SystemUpdateSource()}


def name_process(name: str = "bluaos") -> None:
    """Call this process what it is, so that a list of what is running says "bluaos" and not "python3"."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(15, name.encode(), 0, 0, 0)      # PR_SET_NAME
    except (OSError, AttributeError):
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bluaos", description="The Blu AOS shell.")
    parser.add_argument(
        "--dev",
        action="store_true",
        help="developer keys: 1-5 set Blu's state (idle, listening, thinking, speaking, "
        "working), Ctrl+Shift+Q quits; the power menu leaves the machine alone; a key or a click "
        "skips the boot animation",
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="run the first-boot setup wizard again, whether or not it has been completed",
    )
    parser.add_argument("--no-boot", action="store_true", help="start without the boot animation")
    parser.add_argument("--release-check", action="store_true",
                        help="say whether this copy may be given to a customer, and why not; starts nothing")
    args, qt_args = parser.parse_known_args(sys.argv[1:] if argv is None else argv)

    if args.release_check:
        return release_check()
    for blocker in repair.release_blockers():      # in the journal at every start, for as long as it is true
        print(f"bluaos: DEVELOPMENT BUILD, NEVER SHIP: {RELEASE_BLOCKERS.get(blocker, blocker)}", file=sys.stderr)

    # Ctrl+C in the terminal that launched us, and SIGTERM, still end the process.
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    name_process()
    prepare_rendering(display.is_remote())
    webengine.prepare()                            # the web engine's flags: sound in this process, none left behind
    display.apply_scale(startup_scale())
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("bluaos")               # what its folders are called
    app.setApplicationDisplayName("Blu AOS")
    collector.take_over(app)                       # garbage is collected between events, on this thread only
    fonts.load()

    # The screen is the machine's own, whoever is at it: the size chosen in Settings is really set.
    screen_source = XrandrDisplaySource(fresh_for=1.0) if XrandrDisplaySource.usable() and app.platformName() == "xcb" else None
    window = ShellWindow(dev=args.dev, first_boot=needs_setup(args.setup),
                         power_source=StubPowerSource() if args.dev else SystemPowerSource(),
                         display_source=screen_source, watch_sleep=True, lock_at_start=True,
                         blu_link=BluLink(link_path()), **machine())
    if args.dev:
        window.power_done.connect(lambda action: dev_power(window, action))
    window.display.start()                     # first run: the best fit for this monitor; after that, what was chosen
    if not args.no_boot:
        window.play_boot(skippable=args.dev, at=boot_from())   # over everything from the first frame
    window.showFullScreen()
    window.fit_screen()
    QTimer.singleShot(300, fallback.mark_shown)    # the holding picture (scripts/session.sh) can go now
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
