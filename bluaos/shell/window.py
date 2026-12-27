"""The shell window: fullscreen, frameless, and not something the user can leave.

What the app can do about it is done here: it refuses to close, puts itself back
if it is minimised or un-fullscreened, and takes focus back if it loses it.
Keys the window manager owns (Alt+Tab, Super, Ctrl+Alt+Fn) are outside any app's
reach; those belong to the session Blu AOS runs in.
"""

import dataclasses
import getpass
from datetime import datetime
import os
import platform
import shutil
import subprocess
from collections import deque
from pathlib import Path

from PyQt6.QtCore import QEvent, QFileSystemWatcher, QPoint, QRect, QSocketNotifier, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QKeySequence, QPalette, QShortcut, QWindow
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from bluaos import display, hardware, i18n, microphone, sensors, theme
from bluaos.avro import Avro
from bluaos.battery import BatterySource, NoBattery
from bluaos.bridge import (
    AreaBridge, BrowserBridge, ControlBridge, FilesBridge, LibraryBridge, MusicBridge, PerformanceBridge, SettingsBridge,
    MailBridge, MeetBridge, RndBridge, SecurityBridge, SetupBridge, TalkBridge, TasksBridge,
)
from bluaos import bluvault, testchannel
from bluaos.blulink import BluLink
from bluaos.bluplayer import BluPlayer
from bluaos.browser import HOME_URL, BrowserService
from bluaos.control import ControlService
from bluaos.controls import SIGN_IN_ADDRESS, ControlsService, ControlsSource
from bluaos.keyboard import KeyboardService, KeyboardSource
from bluaos.display import DisplayService, DisplaySource, FixedDisplaySource
from bluaos.filesystem import DownloadSink, FileService, StorageSource
from bluaos.library import LibraryService
from bluaos.meeting import MeetingService
from bluaos.brain import BrainService
from bluaos.mailbox import MailService
from bluaos import chrome
from bluaos.meetpage import MeetDriver
from bluaos.whatsapppage import WhatsAppDriver, digits
from bluaos.music import Library as MusicLibrary, MusicService, Root as MusicRoot
from bluaos.lock import LockService
from bluaos.repair import RepairService, RepairTools
from bluaos.power import PowerService, PowerSource
from bluaos.shell.app_window import AppWindow
from bluaos.shell.boot import BootAnimation
from bluaos.shell.browser_surface import BrowserSurface
from bluaos.shell.calendar_flyout import CalendarFlyout
from bluaos import metrics, settings
from bluaos.setup import OWNER_SETTING
from bluaos.shell.confirm import ConfirmDialog
from bluaos.shell.flyout import MenuFlyout, MenuItem
from bluaos.shell.level_hint import LevelHint
from bluaos.shell.notice import Notice
from bluaos.shell.lock import LockScreen
from bluaos.shell.repair import RepairScreen
from bluaos.shell.second_stage import SecondStage
from bluaos.shell.secret import SecretDialog
from bluaos.shell.notification_panel import NotificationPanel
from bluaos.shell.home import Home
from bluaos.shell.quick_panel import SCREENS, SCREENS_MENU, QuickPanel
from bluaos.shell.shutdown import ShutdownAnimation
from bluaos.shell.sidebar import APP_ICONS, APPS, POWER_ICONS, WINDOWS_ONLY, Sidebar
from bluaos.shell.sleep_watch import SleepWatch
from bluaos.shell.talk_panel import TalkPanel
from bluaos.shell.topbar import TopBar
from bluaos.shell.typing import Typing
from bluaos.shell.screen_host import ScreenHost
from bluaos.shell.windows import WindowLayer, WindowManager
from bluaos.preferences import Preferences
from bluaos.notifications import NotificationService
from bluaos.setup import SetupService
from bluaos import accounts as accounts_module
from bluaos.accounts import AccountsService
from bluaos.meeting import ID as MEETING_ID
from bluaos.agentcursor import AgentCursorService
from bluaos.appinstall import APPS as APPS_FOLDER
from bluaos.apphost import AppHost, AppLibrarySource, BluWork, GuiCall, ShellBackend
from bluaos.shell.appcard import AppAccessCard
from bluaos.shell.apppicker import AppFilePicker
from bluaos.shell.whatsapp_web import WhatsAppWeb
from bluaos.ready import ReadyListener
from bluaos.shell.agentcard import AgentsPanel, CursorCard, CursorLabel
from bluaos.talk import TalkService
from bluaos.state import BluState
from bluaos.stubs.browser import StubPolicySource, StubVaultSource
from bluaos.stubs.control import StubMachineSource
from bluaos.stubs.controls import StubControlsSource
from bluaos.stubs.notifications import StubNotificationSource
from bluaos.stubs.power import StubPowerSource
from bluaos.stubs.files import StubStorage, sample_home
from bluaos.stubs.keyboard import StubKeyboardSource
from bluaos.stubs.library import StubLibrarySource
from bluaos.stubs.setup import StubSetupSource
from bluaos.stubs.tasks import StubTaskSource
from bluaos.tasks import TaskService, TaskSource
from bluaos.timekeeper import TimeKeeper
from bluaos.updates import StubUpdateSource, UpdateService, mark_ready

RECLAIM_DELAY_MS = 150
FULL_HINT_MS = 3500         # how long "Esc  Leave full screen" stays as a page begins filling the screen
FIREWALL_MS = 60000         # how often the nucleus's envelope asks whether the firewall is on
READY_AFTER_MS = 5000       # shown and running this long: the shell is up (what keeps a new copy after an update)
CLAIM_MS = 200              # how often the shell asks for the keyboard after it is first shown, until it has it
CLAIM_TRIES = 25
VAULT_AFTER_MS = 1500     # after the owner is in, how soon the vault's passphrase is asked for
METRICS_MS = 2000
WHATSAPP_AFTER_MS = 8000    # Blu's WhatsApp Web is opened this long after the shell starts (the screen comes first)
WHATSAPP_SEEN = "whatsapp.seen"   # what was already in the admin's chat: {"admin": digits, "ids": [...]}
KEYBOARD_SETTLE_MS = 1500   # after a keyboard is plugged in, how long before it is given the layouts
WATCH_MS = 5000        # how often the shell looks for what changes by itself: a new notification, a dropped network
SETTLE_CHECK_MS = 2500  # how long after arranging the screens they are looked at again
SETTLE_TRIES = 3        # how many times they are arranged again when they did not take
GAP = 12
# Settings' sections, for the top bar's search (screens/settings/index.html: SECTIONS).
SETTINGS_SECTIONS = ("network", "bluetooth", "sound", "display", "timezone", "language", "appearance", "about")
DESIGN = (1920, 1080)       # the design's screen: everything is sized for it, times the scale
SCALES = (0.75, 1.4)        # the least and the most the frame is drawn at (1366 x 768: 0.75, the design's rail of 174)
EDGE = 3                    # how near the screen's left or top edge brings the rail or the top bar back over a maximised window
SETUP_SCREEN = "setup"
BROWSER_SCREEN = "browser"
AGENT_DESK = ":21"            # the hidden desk agents work on out of sight (Xvfb)
SHUTDOWN_KINDS = ("power_off", "reboot")   # these two get the shutdown screen first; sleep just sleeps
# What Super+P shows as it goes through what a second screen is for: the screens, as numbers.
SCREEN_MARKS = {"main": "1", "duplicate": "1 1", "extend": "1 2", "second": "2"}
# What puts the repair screen up, from anywhere: three keys held, so that it is never pressed by accident.
REPAIR_KEYS = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier
# The keys a keyboard has for these: which control each one moves, and which way (0: its mute key).
# There is no desktop underneath to act on them, so the shell does.
LEVEL_KEYS = {
    Qt.Key.Key_VolumeUp: ("sound", 1), Qt.Key.Key_VolumeDown: ("sound", -1), Qt.Key.Key_VolumeMute: ("sound", 0),
    Qt.Key.Key_MicMute: ("microphone", 0),
    Qt.Key.Key_MonBrightnessUp: ("brightness", 1), Qt.Key.Key_MonBrightnessDown: ("brightness", -1),
}
# A keyboard's media keys: what Music does with them, whatever has the keyboard (as the level keys).
MEDIA_KEYS = {
    Qt.Key.Key_MediaPlay: "toggle", Qt.Key.Key_MediaTogglePlayPause: "toggle", Qt.Key.Key_MediaPause: "pause",
    Qt.Key.Key_MediaStop: "stop", Qt.Key.Key_MediaNext: "next", Qt.Key.Key_MediaPrevious: "previous",
}


def uptime_text(sampler, day: str = "d") -> str:
    """How long the machine has been running, "03:12:45" (and "2 d 03:12" past a day, the day's word as `day`)."""
    try:
        with open(getattr(sampler, "_proc", "/proc") + "/uptime", encoding="ascii") as handle:
            seconds = int(float(handle.read().split()[0]))
    except (OSError, ValueError, IndexError):
        return ""
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{days} {day} {hours:02d}:{minutes:02d}" if days else f"{hours:02d}:{minutes:02d}:{seconds:02d}"


APP_WINDOW = "app:"          # an installed app's window: "app:<its id>" (open_installed_app)
CHROME_WINDOW = "chrome:"    # Google Chrome's window: "chrome:admin" (the Browser) or "chrome:blu" (Blu's, its meetings)
SIGN_IN_URL = "https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fmeet.google.com%2F"

class ShellWindow(QWidget):
    power_done = pyqtSignal(str)   # the machine accepted "sleep", "power_off" or "reboot"
    machine_changed = pyqtSignal() # something about the machine changed by itself (said from another thread, heard on this one)

    def __init__(self, dev: bool = False, first_boot: bool = False, power_source: PowerSource | None = None,
                 controls_source: ControlsSource | None = None, display_source: DisplaySource | None = None,
                 battery_source: BatterySource | None = None, task_source: TaskSource | None = None,
                 storage_source: StorageSource | None = None, machine_source=None, notification_source=None,
                 library_source=None, setup_source=None, policy_source=None, vault_source=None,
                 watch_sleep: bool = False, lock_at_start: bool = False,
                 keyboard_source: KeyboardSource | None = None, repair_source: RepairTools | None = None,
                 avro: Avro | None = None, firewall_source=None, update_source=None, blu_link: BluLink | None = None):
        flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.setWindowTitle("Blu")
        self._leaving = False  # set only by leave()
        self._in_setup = first_boot  # until setup finishes the shell offers nothing but the wizard
        self.second_stage: SecondStage | None = None     # the sheet on a second screen, while it has room of its own

        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(theme.BACKGROUND))
        self.setPalette(palette)
        self.setAutoFillBackground(True)

        self.preferences = Preferences(self)  # first: it applies the saved accent before anything paints
        self.timekeeper = TimeKeeper(self)
        # Each bridge reaches its own screen only (`_bridges`: screen -> its channel name and object).
        # Every source is the machine's own when the shell is started for real (bluaos/__main__.py
        # hands them in). A shell built anywhere else, in a test or a script, is given stand-ins
        # (bluaos/stubs/) that cannot touch the machine and show the same thing every time.
        self.controls = ControlsService(controls_source if controls_source is not None else StubControlsSource())
        self.battery = battery_source if battery_source is not None else NoBattery()
        self._battery_seen: dict = {}
        if hasattr(self.controls._source, "on_change"):      # a real machine reads itself on a thread of its own
            self.controls._source.on_change = self.machine_changed.emit
        self.machine_changed.connect(self.controls.announce)
        self.display = DisplayService(display_source if display_source is not None
                                      else FixedDisplaySource(self._screen_size))
        self.keyboard = KeyboardService(keyboard_source if keyboard_source is not None else StubKeyboardSource())
        # Updates: the update server's offer, an install, the copy waiting for the next start (bluaos/updates.py; the
        # updater itself runs as root, bluaos/update.py). A shell built anywhere but the machine gets a stand-in.
        # A TEST-key build comes set to OceanBlu's own test servers (bluaos/testchannel.py); a server typed is kept.
        testchannel.apply_defaults()
        self.updates = UpdateService(update_source if update_source is not None else StubUpdateSource(), self)
        self.bridge = SettingsBridge(self.timekeeper, self.preferences, self, self.controls, self.display,
                                     self.keyboard, self.updates)
        # Settings › Accounts: Blu's own accounts and who the admin is (secrets only in Blu's vault). Blu is told which
        # accounts there are, never an address or a secret (bluaos/accounts.py).
        self.accounts = AccountsService()
        self.bridge.use_accounts(self.accounts, told=self._accounts_changed)
        # Settings › Blu's brain: which model does which job (local, or OpenRouter), its key in Blu's vault.
        self.brain = BrainService()
        self.bridge.use_brain(self.brain, told=lambda: self.blu.send(self.brain.for_blu()))
        user = getpass.getuser()
        self.files_sink = DownloadSink()
        self._storage = storage_source if storage_source is not None else StubStorage(sample_home())
        self.files = FileService(self._storage, self.files_sink)
        self.files_bridge = FilesBridge(self.files, self.timekeeper, self.preferences, self)
        # Music: the person's own, from Home's Music folder and the SSD's BLU_FILES/Music. The shell keeps it, so what
        # plays goes on when the Music app's window is closed; it is played by a process of its own (bluaos/sound.py).
        self.music = MusicService(MusicLibrary(self._music_roots), parent=self)
        self.music_bridge = MusicBridge(self.music, self.timekeeper, self.preferences, self)
        self.bridge.hear_with(self.music)                  # Settings › Sound shows what is heard, live
        self.tasks = TaskService(task_source if task_source is not None else StubTaskSource())
        self.tasks_bridge = TasksBridge(self.tasks, self.timekeeper, self.preferences, self)
        # Control Panel: the machine's state. It shares the Task Manager's service for scheduled jobs.
        self.control = ControlService(machine_source if machine_source is not None else StubMachineSource(),
                                      self.tasks, user.capitalize())
        self.control_bridge = ControlBridge(self.control, self.timekeeper, self.preferences, self,
                                            facts=self.machine_facts, live=self.performance)
        if notification_source is not None and hasattr(notification_source, "language"):
            notification_source.language = lambda: self.preferences.language    # it words what it has to say itself
        # Not an app: the bell's panel shows them.
        self.notifications = NotificationService(notification_source if notification_source is not None
                                                 else StubNotificationSource())
        # Apps (docs/contract/): on a machine, the App Library lists the app server's apps, installs them through the
        # system's installer and runs each in its sandbox with its broker (bluaos/apphost.py).
        self.app_gui = GuiCall(self)
        if library_source is None and APPS_FOLDER.is_dir():
            library_source = AppLibrarySource(notify=lambda title, body: self.app_gui(
                self._app_notice, i18n.tr("library.title", self._lang()), title, body))
        self.library = LibraryService(library_source if library_source is not None else StubLibrarySource())
        self.library_bridge = LibraryBridge(self.library, self.timekeeper, self.preferences, self)
        owners = setup_source if setup_source is not None else StubSetupSource()
        self.setup = SetupService(owners)
        self.locking = LockService(owners)        # the owner made in setup is whose passphrase unlocks the screen
        self.setup_bridge = SetupBridge(self.setup, self.timekeeper, self.preferences, self)
        self.setup_bridge.use_accounts(self.accounts, told=self._accounts_changed)
        # The Browser's pages are native views laid under its chrome, inside its window; they end when the window
        # closes, as every app does. Downloads go to the folder Files uses.
        self.browser = BrowserService(policy_source if policy_source is not None else StubPolicySource(),
                                      vault_source if vault_source is not None else StubVaultSource())
        self.browser_surface = BrowserSurface(self.browser, self.files_sink)
        self.browser_surface.language = self.preferences.language
        self.browser_bridge = BrowserBridge(self.browser, self.browser_surface, self.timekeeper, self.preferences, self)
        self.browser_surface.full_screen_changed.connect(self._browser_full_screen)
        # Blu's areas that are connected later (Organization, the Voice Assistant) have their words and nothing else;
        # Performance has what the shell samples for the home screen's meters (`performance()`).
        self.area_bridge = AreaBridge(self.timekeeper, self.preferences, self)
        self.performance_bridge = PerformanceBridge(self.performance, self.timekeeper, self.preferences, self)
        self._bridges = {
            "settings": ("bluaos", self.bridge), "files": ("files", self.files_bridge), "music": ("music", self.music_bridge),
            "organization": ("area", self.area_bridge),
            "performance": ("performance", self.performance_bridge),
            "task_manager": ("tasks", self.tasks_bridge), "control_panel": ("control", self.control_bridge),
            "library": ("library", self.library_bridge),
            BROWSER_SCREEN: ("browser", self.browser_bridge), SETUP_SCREEN: ("setup", self.setup_bridge),
        }
        # The App Library is offered only where there is a catalogue service to fill it.
        self.apps = [entry for entry in APPS if entry.id != "library" or self.library.available()] + WINDOWS_ONLY
        self._apps = {entry.id: entry for entry in self.apps}
        rail_apps = [entry for entry in self.apps if entry not in WINDOWS_ONLY]

        # --- the frame, as the design has it: the rail on the left, the top bar over the home screen -----------
        owner = settings.get(OWNER_SETTING) or user.capitalize()
        self.topbar = TopBar(owner)
        self.sidebar = Sidebar(language=self.preferences.language, apps=rail_apps)
        self.sidebar.set_owner(owner)
        self.stage = Home(self.preferences.language)        # the home screen (the dashboard), under the windows
        self.presence = self.stage.presence                 # its moving centre: the nucleus
        # The nucleus moves with the computer's sound (heard only while it is on the screen), and its envelope says
        # whether the firewall is on.
        self.music.sound.connect(self.presence.set_sound)
        self.bridge.count_frames_with(self.presence.frames_shown)     # Settings › Sound says how it is drawn here
        self._firewall = firewall_source
        self._firewall_timer = QTimer(self)
        self._firewall_timer.setInterval(FIREWALL_MS)
        self._firewall_timer.timeout.connect(self._check_firewall)
        self._firewall_timer.start()
        self._check_firewall()
        self.stage.voice_asked.connect(lambda: self.toggle_talk())
        self.stage.areas["music"].open_asked.connect(lambda: self.launch("music"))
        self.stage.areas["music"].control.connect(self.music_control)
        self.music.changed.connect(self._music_changed)
        self._music_changed()
        # Blu: the link to it (Blu's docs/LINK.md), real when the shell is started for real (bluaos/__main__.py); a link
        # with no path, which never connects, anywhere else. And meeting mode, the dock's Meeting button.
        self.blu = blu_link if blu_link is not None else BluLink(None)
        self.blu.setParent(self)
        self.blu.hello = self._blu_hello
        self.meeting = MeetingService(lambda: self._storage.home(), parent=self)
        self._microphone_before: bool | None = None    # the switch as it was before meeting mode turned it on
        self.meeting.changed.connect(self._meeting_changed)
        self.meeting.failed.connect(self._meeting_failed)
        meeting_area = self.stage.areas["meeting"]
        meeting_area.toggle_asked.connect(self.toggle_meeting)
        meeting_area.language_asked.connect(self.meeting.set_language)
        meeting_area.open_asked.connect(lambda: self.launch("meet"))
        self.blu.state.connect(self._blu_state)
        self.blu.notice.connect(self._blu_notice)
        self.blu.microphone.connect(self._blu_microphone)
        self.blu.meeting_state.connect(self.meeting.take_blu_state)
        self.blu.connected.connect(self._blu_connected)
        self._meeting_changed()
        # Talking to Blu: a toggle on the dashboard (the HUD's "Talk to Blu", and the Voice Assistant, open it), and
        # Blu's voice and chime on the speakers.
        self.talk = TalkService(self.blu, parent=self, language=lambda: self.preferences.language)
        # Blu always ready: with the microphone switch on and no meeting, Blu listens for its name (bluaos/ready.py).
        self.ready = ReadyListener(
            self.blu, microphone_on=lambda: bool(getattr(self.controls.control("microphone"), "on", False)),
            meeting_on=lambda: self.meeting.on, talking=lambda: self.talk.recording,
            language=lambda: "bn" if self.preferences.language == "bn" else "en", parent=self)
        self.controls.subscribe(self.ready.update)
        self.talk.changed.connect(self.ready.update)
        self.meeting.changed.connect(self.ready.update)
        self.talk_bridge = TalkBridge(self.talk, self.timekeeper, self.preferences, self, hold=self.talk_hold,
                                      open_approvals=lambda: self.launch("rnd"))
        self._bridges["voice"] = ("talk", self.talk_bridge)
        self._talk_microphone: bool | None = None
        self.talk_panel = TalkPanel(lambda parent: self._make_host("voice", parent), self.stage)
        self.stage.talk = self.talk_panel
        self.player = BluPlayer(lambda: self._storage.home(), parent=self)
        self.player.finished.connect(lambda play_id: self.blu.send({"type": "played", "id": play_id}))
        self.blu.play.connect(lambda message: self.player.play(message["path"], str(message.get("id") or "")))
        self.blu.chime.connect(self.player.chime)
        self.rnd_bridge = RndBridge(self.talk, self.blu, self.timekeeper, self.preferences, self)
        self.security_bridge = SecurityBridge(self.timekeeper, self.preferences, self)
        self.meet_bridge = MeetBridge(self.meeting, self.player, self.blu, self.timekeeper, self.preferences, self)
        # Blu's mail: the dock's tile and the Mail window say what Blu's messenger says (bluaos/mailbox.py).
        self.mail = MailService(parent=self)
        self.mail_bridge = MailBridge(self.mail, self.timekeeper, self.preferences, self)
        self.mail_bridge.accountsAsked.connect(lambda: self.open_settings("accounts"))
        mail_area = self.stage.areas["mail"]
        self.mail.changed.connect(lambda: mail_area.show_status(self.mail.tile(), self.mail.status["address"],
                                                                self.mail.last_sent()))
        mail_area.open_asked.connect(lambda: self.launch("mail"))
        self._bridges.update({"rnd": ("rnd", self.rnd_bridge), "security": ("security", self.security_bridge),
                              "meet": ("meet", self.meet_bridge), "mail": ("mail", self.mail_bridge)})
        # The meeting passcode Blu asks for, and Blu's vault: typed on this screen only, checked by the vault.
        self.secret = SecretDialog(self)
        self.secret.answered.connect(self._secret_answered)
        self.secret.cancelled.connect(self._secret_cancelled)
        self._passcode_meeting = ""
        self._meeting_passcode = None         # the meeting started now: its id, and whether the admin gave a passcode
        self._vault_asked = False             # the unlock prompt after start-up, once
        self.vault = bluvault                 # (a test hands in its own: ask, status, check_passcode)
        self.blu.passcode.connect(self.ask_passcode)
        # Online meetings: joined in the Browser's Agent mode, Blu's fixed steps on the meeting's page.
        # Since 8 Nov (Google refuses to sign in from Blu AOS's own browser), in Blu's own Google Chrome when the image
        # has it: the same fixed steps, run over Chrome's DevTools pipe (bluaos/chrome.py).
        self.chrome_agent = chrome.ChromeAgent(self)
        self._chrome_admin = None                 # the admin's Chrome (the Browser): its process, while it runs
        if chrome.present():
            self.meet_driver = MeetDriver(self._chrome_open_meeting, self.chrome_agent.run, self,
                                          credentials=self._google_credentials)
        else:
            self.meet_driver = MeetDriver(self._agent_open_meeting, self.browser_surface.agent_run, self,
                                          credentials=self._google_credentials)
        self.meet_driver.needs_you.connect(self._meet_needs_you)
        self.meet_driver.joined.connect(self._meet_joined)
        self._join_id = ""                    # the join Blu asked for: what happened is told back with its id
        self.browser_bridge.meetingAsked.connect(self.join_online_meeting)
        self.blu.browser.connect(self._blu_browser)
        self.blu.join.connect(self._blu_join)             # a meeting the admin sent Blu is starting
        # WhatsApp: Blu's number, linked in WhatsApp Web, a page of the shell's own (bluaos/whatsapppage.py). The shell is
        # Blu's messenger's hands there, in the admin's chat only.
        self.whatsapp_web = WhatsAppWeb(self._lang, parent=self)
        self.whatsapp = WhatsAppDriver(self.whatsapp_web.open, self.whatsapp_web.run, self.accounts.whatsapp_numbers,
                                       seen=(self._whatsapp_seen, self._whatsapp_keep_seen),
                                       paused=self.whatsapp_web.card_shown, parent=self)
        self.whatsapp_web.card_closed.connect(self.whatsapp.reopen)
        self.accounts.use_whatsapp(lambda: self.whatsapp.state, self._link_whatsapp, self._forget_whatsapp)
        if chrome.present():
            self.accounts.use_google_sign_in(self.sign_blu_in_to_google)
        QTimer.singleShot(WHATSAPP_AFTER_MS, self.whatsapp.start)
        self.app_card = AppAccessCard(self._lang)
        self.app_picker = AppFilePicker(self._lang)
        self.blu_work = BluWork(self.blu, self.app_gui, self)
        self.app_host = AppHost(self._app_backend, parent=self)
        self._app_names: dict[str, str] = {}
        self.library_bridge.use_open(self.open_installed_app)
        self.bridge.use_apps(self.app_host)
        self._app_watch = QTimer(self)
        self._app_watch.setInterval(2000)
        self._app_watch.timeout.connect(self.app_host.look)
        self._app_watch.start()
        # The agent cursor (docs/contract/AGENT-CURSOR.md): Blu's own pointer, labelled, and the person always wins.
        self.agent_cursor = AgentCursorService(lambda label: self._make_agent_pointers(label), desk=self._agent_desk,
                                               person_pointer=lambda: (QCursor.pos().x(), QCursor.pos().y()), parent=self)
        self.agent_card = CursorCard(self.agent_cursor.choose, self._lang)
        self.agents_panel = AgentsPanel(self.agent_cursor.choose, self._lang)
        self._agent_labels: dict[str, CursorLabel] = {}
        self._agent_watch: dict[str, QSocketNotifier] = {}
        self.agent_cursor.card_wanted.connect(self._agent_card)
        self.agent_cursor.card_done.connect(self.agent_card.done_with)
        self.agent_cursor.panel_wanted.connect(
            lambda: self.agents_panel.show_at([a for a in self.agent_cursor.snapshot() if a["state"] != "screen"],
                                              QCursor.pos()))
        self.agent_cursor.changed.connect(self._agent_cursor_changed)
        self.blu.cursor.connect(lambda message: self._agent_message("blu", "Blu", message))
        self._passcode_alias: dict[str, str] = {}         # meeting id -> the vault name the messenger kept its passcode as
        self.security_bridge.vaultAsked.connect(self.open_vault)

        # Apps open as windows inside the frame, over the home screen. One window an app; the rail opens them,
        # brings them forward and brings them back. A maximised one has the whole screen (`full`), the rail and
        # the top bar coming back over it at the left and top edges.
        self.full = WindowLayer(self)
        self.full.hide()
        self.windows = WindowManager(self.stage.windows, self._populate_window, self._dispose_window,
                                     self.preferences.language, anchor=self._tile_rect, full=self.full,
                                     room=self.stage.content_rect)
        self.windows.changed.connect(self._windows_changed)
        self.wizard: ScreenHost | None = None    # the first-boot wizard's screen, while it runs

        self.body = QHBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        self.body.addWidget(self.stage, 1)
        workspace = QVBoxLayout()
        workspace.setContentsMargins(0, 0, 0, 0)
        workspace.setSpacing(0)
        workspace.addWidget(self.topbar)
        workspace.addLayout(self.body, 1)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.sidebar)
        root.addLayout(workspace, 1)
        self.scale = 1.0

        # The calendar floats over the home screen, under the date; it is not part of the layout.
        self.calendar = CalendarFlyout(self.timekeeper, self)
        self.topbar.clock_clicked.connect(self._toggle_calendar)
        self.topbar.settings_clicked.connect(lambda: self.open_settings())
        self.topbar.launcher_clicked.connect(self.open_launcher)
        self.topbar.search_changed.connect(self._search)
        self.topbar.search_done.connect(self._search_go)
        self.launcher_menu: MenuFlyout | None = None
        self.search_menu: MenuFlyout | None = None
        self.timekeeper.ticked.connect(self._tick_clock)
        self._tick_clock()

        self.sidebar.app_selected.connect(self.launch)
        self.sidebar.home_selected.connect(self.show_home)

        # The two panels the top bar opens: quick settings from the status area on the left, and
        # notifications from the bell on the right. Both float over everything else.
        self.quick = QuickPanel(self)
        self.quick.anchor = self.topbar.status
        self.quick.toggled.connect(self._quick_toggled)
        self.quick.level_changed.connect(self.controls.set_level)
        self.quick.more.connect(self._quick_more)
        self.quick.opened.connect(lambda: self.topbar.status.set_lit(True))
        self.quick.closed.connect(lambda: self.topbar.status.set_lit(False))
        self.topbar.status.clicked.connect(self.toggle_quick_settings)
        self.topbar.microphone_clicked.connect(lambda: self.controls.toggle("microphone"))
        self.controls.subscribe(self._controls_changed)
        self._controls_seen: dict = {}
        self.level_hint = LevelHint(self)         # what a volume or brightness key just did
        self.notice = Notice(self)                # what the machine says for a moment: a second screen connected
        self.notice.acted.connect(self._notice_acted)
        self.screens_menu: MenuFlyout | None = None
        # A second screen: noticed as it comes (from the kernel's list of what is plugged in), arranged as its mode
        # says, and looked at again a moment later in case the arrangement did not take (setup 01's stayed dark).
        self._second_seen = self.display.has_second()
        self._settle_tries = 0
        self._settle_check = QTimer(self)
        self._settle_check.setSingleShot(True)
        self._settle_check.setInterval(SETTLE_CHECK_MS)
        self._settle_check.timeout.connect(self._check_screens)

        self.notification_panel = NotificationPanel(self)
        self.notification_panel.anchor = self.topbar.bell
        self.notification_panel.acted.connect(self._act_on_notification)
        self.notification_panel.opened.connect(lambda: self.topbar.bell.set_lit(True))
        self.notification_panel.closed.connect(lambda: self.topbar.bell.set_lit(False))
        self.topbar.bell.clicked.connect(self.toggle_notifications)

        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(WATCH_MS)   # notifications arrive, and networks drop, on their own
        self._watch_timer.timeout.connect(self._watch)
        self._watch_timer.start()
        self._refresh_notifications()
        self._controls_changed()
        self._battery_changed()

        self.metrics = metrics.Metrics()
        # Beside the four the metrics keep: the processor's heat, the network each way, a graphics card's load, and
        # the latest of the readings a machine may not have at all (None where it has not).
        self.sensed = {name: deque(maxlen=metrics.HISTORY) for name in ("temperatures", "down", "up", "gpu", "ghz")}
        self.sensed_now: dict = {"ghz": None, "temperature": None, "fan": None, "power": None, "gpu": None}
        self._metrics_timer = QTimer(self)
        self._metrics_timer.setInterval(METRICS_MS)
        self._metrics_timer.timeout.connect(self._sample_metrics)
        self._metrics_timer.start()
        self._sample_metrics()
        self._sample_metrics()  # the second sample is the first with a rate in it

        # Power: the sidebar asks, the dialog confirms, and only then does the service act. Like every
        # other source here the default is a stand-in, so a shell built in a test or a script cannot
        # switch the machine off; the entry point passes the real one (bluaos.power.SystemPowerSource).
        # Above everything sit the two full-screen pictures, each alone on screen while it plays.
        self.power = PowerService(power_source if power_source is not None else StubPowerSource())
        self.confirm = ConfirmDialog(self)
        self.shutdown = ShutdownAnimation(self, self.preferences.language)
        self.boot = BootAnimation(self)
        # A machine that has been asleep wakes locked, however it was put to sleep (the power menu, a closed
        # lid, an idle timer): the locked screen goes up before it sleeps, and only the device password
        # takes it down. Only a shell started for real listens to the machine for this (`watch_sleep`),
        # and only one started for real starts locked (`lock_at_start`, below).
        self.lock_screen = LockScreen(self, self.locking, self.timekeeper, self.preferences.language)
        self.lock_screen.set_owner(owner)
        self.lock_screen.unlocked.connect(self._rest_or_wake_presence)
        self.lock_screen.unlocked.connect(lambda: QTimer.singleShot(VAULT_AFTER_MS, self._vault_after_start))
        self.lock_screen.unlocked.connect(self._cover_second_screen)
        self.sleep_watch = SleepWatch(self, bus=watch_sleep, interval_ms=1000 if watch_sleep else 0)
        self.sleep_watch.sleeping.connect(self.lock)
        self.sleep_watch.woke.connect(self.lock)
        QShortcut(QKeySequence("Meta+L"), self).activated.connect(self.lock)
        # The repair unlock: over everything, the locked screen included, and reached from it. It takes the
        # customer's device security key and our developer's repair code together (bluaos.repair). What a
        # session reaches is the machine's when the shell is started for real; built anywhere else it reaches
        # nothing, so no test or script can start a shell on the machine.
        self.repairing = RepairService(tools=repair_source)
        self.repair_screen = RepairScreen(self, self.repairing, self.preferences.language)
        self.lock_screen.above = self.repair_screen
        self.lock_screen.repair_asked.connect(self.open_repair)
        self.repair_screen.closed.connect(self._repair_closed)
        # The keyboard's layout: English and whatever else is switched on, one in use at a time. Super+Space
        # switches between English and the other one (the event filter below: whatever has the keyboard), and
        # so does the top bar, which lists them when there are more than two.
        self.bridge.restartRequested.connect(self.leave)     # only ever asked where something starts the shell again
        self.bridge.signInRequested.connect(self.open_sign_in)
        self.bridge.updateRestartRequested.connect(lambda: self.ask_power("reboot"))
        self.keyboard.subscribe(self._layout_changed)
        self.layout_menu: MenuFlyout | None = None            # made when first asked for
        self.topbar.layout_button.clicked.connect(self._layout_pressed)
        self.keyboard.start()
        self._layout_changed()
        # A keyboard plugged in later arrives with the machine's plain layout, and the others go the moment
        # it is typed on: when one appears, the keyboard is handed its layouts again.
        self._keyboards: QFileSystemWatcher | None = None
        self._keyboards_settle = QTimer(self)
        self._keyboards_settle.setSingleShot(True)
        self._keyboards_settle.setInterval(KEYBOARD_SETTLE_MS)
        self._keyboards_settle.timeout.connect(self.keyboard.refresh)
        devices = getattr(keyboard_source, "devices", None)
        if devices is not None and Path(devices).is_dir():
            self._keyboards = QFileSystemWatcher([str(devices)], self)
            # A slot of the window's own, not a function that holds the window: the kernel says a folder changed
            # whenever it likes, and what it reaches must go when the window goes.
            self._keyboards.directoryChanged.connect(self._keyboard_plugged)
        self.sidebar.power_chosen.connect(self.ask_power)
        self.confirm.confirmed.connect(self._power_confirmed)
        self.shutdown.finished.connect(self._shutdown_finished)
        self.boot.finished.connect(self._rest_or_wake_presence)

        self.preferences.accent_changed.connect(self._accent_changed)
        self.preferences.motion_changed.connect(self._motion_changed)
        self.preferences.language_changed.connect(self._language_changed)
        self._language_changed(self.preferences.language)
        QApplication.instance().installEventFilter(self)
        # Typing that a layout does not do by itself: Bangla by sound (Avro), and English in password boxes
        # (bluaos/shell/typing.py). It is put on after the window's own filter, so a key reaches it first.
        self.typing = Typing(self.keyboard, avro, self)
        QApplication.instance().installEventFilter(self.typing)

        # The screen can change size under the shell (another monitor, a VNC viewer resizing the
        # desktop to its window); the shell goes with it. And a screen watched over a network is
        # sent fewer frames of Blu.
        screen = QGuiApplication.primaryScreen()
        self.remote = display.is_remote(screen.name() if screen is not None else "")
        self.presence.set_remote(self.remote)
        if screen is not None:
            screen.geometryChanged.connect(self._screen_changed)
        QGuiApplication.instance().primaryScreenChanged.connect(self._screen_changed)
        # A second screen with room of its own gets a sheet for app windows (bluaos/shell/second_stage.py).
        QGuiApplication.instance().screenAdded.connect(self._screen_added)
        QGuiApplication.instance().screenRemoved.connect(self._screen_changed)

        # The first web view a process makes takes a moment (the web engine starting up). Make it now,
        # unseen, rather than when the first app is asked for; that app's window then takes it over.
        self._spare: ScreenHost | None = None if first_boot else ScreenHost(self)
        if self._spare is not None:
            self._spare.hide()

        self._reclaim_timer = QTimer(self)
        self._reclaim_timer.setSingleShot(True)
        self._reclaim_timer.setInterval(RECLAIM_DELAY_MS)
        self._reclaim_timer.timeout.connect(self._reclaim)
        QApplication.instance().applicationStateChanged.connect(self._on_application_state)
        # On the machine's own screen there is no window manager to give the shell the keyboard, and the X
        # server's own way (the keys go to the window under the pointer) is one Qt does not count: the boxes
        # still get the keys, but Qt says no window is active, and then input methods (Avro) cannot reach a web
        # page. So once it is on the screen the shell asks for the keyboard itself, as it does when it loses it.
        self._said_ready = False
        self._claims = 0
        self._claim_timer = QTimer(self)
        self._claim_timer.setInterval(CLAIM_MS)
        self._claim_timer.timeout.connect(self._claim_keyboard)

        self.setup_bridge.completed.connect(self._setup_finished)
        if first_boot:
            self._set_setup_layout(True)

        if dev:
            self._install_dev_shortcuts()

        # A machine that has an owner never starts open: it is locked before its first frame, the boot
        # animation plays over the locked screen and ends on it, and nothing beneath is shown or answers
        # until the device password is given. That holds whatever is beneath, the wizard included.
        if lock_at_start:
            self.lock(starting=True)
        self._sync_second_screen()

    def set_state(self, state: BluState | str) -> None:
        self.stage.set_state(state)
        if self.second_stage is not None:
            self.second_stage.set_state(state)

    def leave(self) -> None:
        """The one sanctioned way out. closeEvent vetoes everything else, QApplication.quit() included."""
        self._leaving = True
        self.meeting.close()                 # a meeting on is ended properly: the recorder finishes its files
        self.ready.close()                   # Blu stops listening for its name
        self.agent_cursor.close()            # an agent's pointer goes with the shell
        self.app_host.quit_all()             # and the apps with it
        self.whatsapp.stop()                 # Blu's WhatsApp is read only while the shell runs
        if getattr(self, "_desk_process", None) is not None:
            self._desk_process.terminate()
        self.blu.close()
        self.music.close()                   # the sound process goes with the shell
        self.repairing.close()               # a developer's terminal does not outlast the shell that opened it
        if self.second_stage is not None:
            self.second_stage.leaving = True
        QApplication.quit()

    # --- Settings › Accounts, and Blu's WhatsApp ----------------------------------------

    def _accounts_changed(self) -> None:
        """An account was saved or removed: Blu is told which there are; WhatsApp follows the numbers set."""
        self.blu.send(self.accounts.for_blu())
        if getattr(self, "whatsapp", None) is not None:
            self.whatsapp.start()

    def _link_whatsapp(self) -> dict:
        self.whatsapp.start()
        self.whatsapp_web.show_card()
        return {"ok": True}

    def _forget_whatsapp(self) -> None:
        self.whatsapp.stop()
        self.whatsapp_web.forget()
        settings.put(WHATSAPP_SEEN, None)

    def _whatsapp_seen(self):
        kept = settings.get(WHATSAPP_SEEN) or {}
        return kept.get("ids") if isinstance(kept, dict) and kept.get("admin") == self.whatsapp.admin else None

    def _whatsapp_keep_seen(self, ids: list) -> None:
        settings.put(WHATSAPP_SEEN, {"admin": digits(self.whatsapp.admin), "ids": list(ids)})

    # --- Blu, and meeting mode -----------------------------------------------------

    def _blu_hello(self) -> dict:
        """What the shell says each time the link to Blu comes up."""
        return {"language": self.preferences.language, "version": self._version_text()}

    @staticmethod
    def _version_text() -> str:
        from bluaos import version
        return version.current().number     # "" in a development copy

    def _blu_connected(self, up: bool) -> None:
        """Blu came (back): it is told what is going on now, a meeting first; and which accounts it has. Blu gone: its
        agent cursor goes too."""
        if not up:
            self.agent_cursor.agent_gone("blu")
        if up:
            self.blu.send(self.accounts.for_blu())
            self.blu.send(self.brain.for_blu())
        if up and self.meeting.on:
            self.blu.send(self._meeting_message(self.meeting.current, True))
            if self._meeting_passcode and self._meeting_passcode[0] == self.meeting.current["id"]:
                self.blu.send({"type": "meeting-passcode", "meeting": self._meeting_passcode[0],
                               "set": self._meeting_passcode[1]})
        if not up:
            self.set_state(BluState.LISTENING if self.meeting.on else BluState.IDLE)

    @staticmethod
    def _meeting_message(meeting: dict, on: bool) -> dict:
        return {"type": "meeting", "on": on, "id": meeting["id"], "kind": meeting["kind"],
                "language": meeting["language"], "link": meeting.get("link")}

    def toggle_meeting(self) -> dict:
        """The Meeting button: meeting mode on (an offline meeting, in the room), or off."""
        return self.end_meeting() if self.meeting.on else self.start_meeting()

    def start_meeting(self, kind: str = "offline", link: str | None = None, language: str | None = None,
                      passcode_ref: str = "") -> dict:
        """Meeting mode on: recording at once, the consent notice, the microphone switch on (the top bar shows it), the
        nucleus listening, and Blu told. A meeting the admin sent with its passcode (`passcode_ref`: the messenger kept
        it in the vault) is not asked for one."""
        result = self.meeting.start(kind, language, link)
        if not result["ok"]:
            return result
        control = self.controls.control("microphone")
        self._microphone_before = bool(control.on) if control is not None else microphone.chosen()
        self.controls.set_on("microphone", True)
        self.set_state(BluState.LISTENING)
        language_now = self._lang()
        self.notice.say("meeting", "microphone", i18n.tr("meeting.consent.title", language_now),
                        i18n.tr("meeting.consent.body", language_now))
        self.notice.place(self.topbar.geometry().bottom() + 1)
        self.blu.send(self._meeting_message(result, True))
        if passcode_ref:
            self._passcode_alias[result["id"]] = passcode_ref
            self._meeting_passcode = (result["id"], True)
            self.blu.send({"type": "meeting-passcode", "meeting": result["id"], "set": True})
            return result
        # Recording has started already; now the admin gives this meeting its own passcode, or none.
        self._meeting_passcode = (result["id"], False)
        self.secret.ask("meeting", language_now)
        return result

    def end_meeting(self) -> dict:
        """Meeting mode off: the recorder finishes its files, the switch goes back as it was, Blu is told."""
        result = self.meeting.stop()
        if not result["ok"]:
            return result
        if self.secret.is_up() and self.secret.mode in ("meeting", "passcode"):
            self.secret.close_card()
        self.vault.remove_passcode(result["id"])           # the meeting's passcode lasts as long as the meeting
        if result["id"] in self._passcode_alias:
            self.vault.remove_passcode(self._passcode_alias.pop(result["id"]))
        self._meeting_passcode = None
        if result.get("kind") == "online" and self.meet_driver.stage in ("waiting", "in"):
            self.meet_driver.act("leave")
            self.meet_driver.stop()
            self.browser_surface.take_over()
        if self._microphone_before is not None:
            self.controls.set_on("microphone", self._microphone_before)
        self._microphone_before = None
        self.set_state(BluState.IDLE)
        language_now = self._lang()
        self.notice.say("meeting-ended", "microphone", i18n.tr("meeting.ended.title", language_now),
                        i18n.tr("meeting.ended.body", language_now), i18n.tr("meeting.open", language_now))
        self.notice.place(self.topbar.geometry().bottom() + 1)
        self.blu.send(self._meeting_message(result, False))
        return result

    def _meeting_changed(self) -> None:
        current = self.meeting.current
        elapsed = ""
        if current is not None:
            try:
                seconds = int((self.meeting._clock() - datetime.fromisoformat(current["started"])).total_seconds())
                hours, rest = divmod(max(seconds, 0), 3600)
                elapsed = f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60:02d}:{rest % 60:02d}"
            except (TypeError, ValueError):
                elapsed = ""
        self.stage.areas["meeting"].set_meeting(current, self.meeting.language, elapsed)

    def _meeting_failed(self, _meeting_id: str) -> None:
        language = self._lang()
        self.notice.say("meeting", "microphone", i18n.tr("meeting.failed", language),
                        i18n.tr("meeting.failed.body", language))
        self.notice.place(self.topbar.geometry().bottom() + 1)

    def _notice_acted(self, about: str) -> None:
        if about == "screens":
            self.open_settings("display")
        elif about.startswith("meeting"):
            self.launch("meet")

    def _blu_state(self, state: str) -> None:
        try:
            self.set_state(BluState(state))
        except ValueError:
            pass

    def _blu_notice(self, message: dict) -> None:
        title, body = str(message.get("title") or ""), str(message.get("body") or "")
        if not title:
            return
        self.notice.say("blu", "notifications", title[:120], body[:300])
        self.notice.place(self.topbar.geometry().bottom() + 1)

    # --- the passcode page, and Blu's vault ------------------------------------------

    def ask_passcode(self, message: dict) -> None:
        """Blu was asked something sensitive in a meeting: the passcode page, on this screen."""
        self._passcode_meeting = str(message.get("meeting") or "")
        question = str(message.get("question") or "")[:160]
        self.secret.ask("passcode", self._lang(), question)

    def open_vault(self) -> dict:
        """The Vault app: set it up the first time, unlock it, or say it is open."""
        status = self.vault.status()
        language = self._lang()
        if not status.get("ok"):
            self.notice.say("vault", "notifications", i18n.tr("vault.none.title", language), i18n.tr("vault.none.body", language))
            self.notice.place(self.topbar.geometry().bottom() + 1)
        elif not status.get("set_up"):
            self.secret.ask("setup", language)
        elif not status.get("unlocked"):
            self.secret.ask("unlock", language)
        else:
            count = i18n.digits(str(len(status.get("names") or [])), language)
            self.notice.say("vault", "notifications", i18n.tr("vault.open.title", language),
                            i18n.tr("vault.open.body", language).replace("{count}", count))
            self.notice.place(self.topbar.geometry().bottom() + 1)
        return status

    def _vault_after_start(self) -> None:
        """After each start, once the owner is in: the vault's own passphrase, if it is set up and still locked."""
        if self._vault_asked or self._in_setup or self.lock_screen.is_locked():
            return
        self._vault_asked = True
        status = self.vault.status()
        if status.get("ok") and status.get("set_up") and not status.get("unlocked"):
            self.secret.ask("unlock", self._lang())
        elif status.get("unlocked"):
            self._forget_old_passcodes(status)

    def _forget_old_passcodes(self, status: dict | None = None) -> None:
        """A meeting's passcode lasts as long as its meeting: any left in the vault while no meeting is on (the shell
        stopped during one) goes."""
        if self.meeting.on:
            return
        status = status if status is not None else self.vault.status()
        for name in status.get("names") or []:
            # Only a meeting's own (named by when it began): those the messenger keeps for meetings still to come stay.
            if str(name).startswith(bluvault.PASSCODE + ":") and MEETING_ID.match(str(name).split(":", 1)[1]):
                self.vault.remove_passcode(str(name).split(":", 1)[1])

    def _secret_answered(self, mode: str, values: dict) -> None:
        language = self._lang()
        if mode == "meeting":
            meeting_id = self._meeting_passcode[0] if self._meeting_passcode else ""
            given = bool(meeting_id) and self.vault.put_passcode(meeting_id, values.get("passcode", ""))
            values.clear()
            self.secret.close_card()
            if meeting_id:
                self._meeting_passcode = (meeting_id, given)
                self.blu.send({"type": "meeting-passcode", "meeting": meeting_id, "set": given})
            if given:
                self.notice.say("meeting-passcode", "microphone", i18n.tr("meeting.passcode.set", language), "")
            else:
                self.notice.say("meeting-passcode", "microphone", i18n.tr("meeting.passcode.none", language),
                                i18n.tr("meeting.passcode.vault", language))
            self.notice.place(self.topbar.geometry().bottom() + 1)
        elif mode == "passcode":
            result = self.vault.check_passcode(values.get("passcode", ""),
                                               self._passcode_alias.get(self._passcode_meeting, self._passcode_meeting))
            values.clear()
            self.secret.close_card()
            if result == "unavailable":
                self.notice.say("vault", "notifications", i18n.tr("passcode.unavailable", language), "")
                self.notice.place(self.topbar.geometry().bottom() + 1)
                result = "cancelled"
            self.blu.send({"type": "passcode", "meeting": self._passcode_meeting, "result": result})
        elif mode == "unlock":
            reply = self.vault.ask({"op": "unlock", "passphrase": values.get("passphrase", "")})
            values.clear()
            if reply.get("ok"):
                self.secret.close_card()
                self._forget_old_passcodes()
            else:
                self.secret.say("secret.wrong" if reply.get("error") == "wrong" else "vault.none.title")
        elif mode == "setup":
            reply = self.vault.ask({"op": "setup", "passphrase": values.get("passphrase", "")})
            values.clear()
            if reply.get("ok"):
                self.secret.close_card()
                self.notice.say("vault", "notifications", i18n.tr("vault.set.title", language), i18n.tr("vault.set.body", language))
                self.notice.place(self.topbar.geometry().bottom() + 1)
            else:
                self.secret.say("vault.none.title")

    def _secret_cancelled(self, mode: str) -> None:
        language = self._lang()
        if mode == "meeting":
            if self._meeting_passcode:
                self.blu.send({"type": "meeting-passcode", "meeting": self._meeting_passcode[0], "set": False})
            self.notice.say("meeting-passcode", "microphone", i18n.tr("meeting.passcode.none", language),
                            i18n.tr("meeting.passcode.none.body", language))
            self.notice.place(self.topbar.geometry().bottom() + 1)
        elif mode == "passcode":
            self.blu.send({"type": "passcode", "meeting": self._passcode_meeting, "result": "cancelled"})
        elif mode == "unlock":
            self.notice.say("vault", "notifications", i18n.tr("vault.locked.title", language), i18n.tr("vault.locked.body", language))
            self.notice.place(self.topbar.geometry().bottom() + 1)

    # --- online meetings ------------------------------------------------------------

    def _chrome_open_meeting(self, link: str) -> dict:
        """The meeting's page in Blu's own Chrome, its window shown in Blu AOS (so the admin sees Blu in the meeting)."""
        opened = self.chrome_agent.open(link)
        if opened.get("ok"):
            self._show_chrome("blu")
        return opened

    def sign_blu_in_to_google(self) -> dict:
        """Settings › Accounts: Blu's Chrome at Google's sign-in, for the admin to sign Blu in once by hand (Google asks
        a person, not a script, on a new device). Chrome keeps it signed in for its meetings after."""
        if not chrome.present():
            return {"ok": False, "error": "no_chrome"}
        opened = self.chrome_agent.open(SIGN_IN_URL)
        if opened.get("ok"):
            self._show_chrome("blu")
        return opened

    def _show_chrome(self, profile: str) -> None:
        key = CHROME_WINDOW + profile
        self._app_names[key] = i18n.tr("chrome.window." + profile, self._lang())
        self.windows.open(key)

    def _agent_open_meeting(self, link: str) -> dict:
        task = i18n.tr("browser.agent.meeting", self._lang()).replace("{link}", link)
        return self.browser_surface.agent_open(link, task)

    def join_online_meeting(self, link: str, language: str | None = None, passcode_ref: str = "") -> dict:
        """Join with Blu: meeting mode on (online: its screen and sound recorded), and the page joined in Agent mode,
        with Blu's own Google account."""
        if self.meeting.on:
            return {"ok": False, "error": "already_on"}
        joined = self.meet_driver.join(link, "en")
        if not joined.get("ok"):
            return joined
        return self.start_meeting("online", link, language=language, passcode_ref=passcode_ref)

    # --- apps -----------------------------------------------------------------------

    def _app_backend(self, app_id: str, name: str) -> ShellBackend:
        """What a running app's broker is answered with: the person's card, notices, the file picker, Blu (a file the
        app names goes to Blu as its text), the agent cursor."""
        return ShellBackend(
            app_id, name,
            ask_card=lambda _id, app_name, access, why: self.app_gui(self.app_card.ask, app_name, access, why) or "never",
            notice=lambda app_name, title, body, level: self.app_gui(self._app_notice, app_name, title, body),
            pick=lambda _id, title, kinds, write: self.app_gui(self._app_pick, app_id, name, title, kinds, write),
            work=self.blu_work,
            cursor=lambda agent, label, message, reply: self.app_gui(self.agent_cursor.handle, agent, label, message,
                                                                    reply, True),
            language=lambda: "bn" if self.preferences.language == "bn" else "en",
            blu_running=lambda: bool(self.blu.up),
            material=self.app_host.material)

    def _app_pick(self, app_id: str, name: str, title: str, kinds: list, write: bool) -> str | None:
        """The person picks a file for the app (or cancels); the app gets a copy in its /picked/ (bluaos/appfiles.py)."""
        chosen = self.app_picker.pick(name, title, kinds, write)
        return self.app_host.hand(app_id, chosen, write) if chosen is not None else None

    def _app_notice(self, source: str, title: str, body: str) -> None:
        self.notice.say("app", "library", f"{source}: {title}", body)
        self.notice.place(self.topbar.geometry().bottom() + 1)

    def _meet_joined(self, result: str, why: str) -> None:
        """What really happened on the meeting's page, told to Blu (it says only this: blu-theAGENT docs/LINK.md)."""
        if result == "needs-you":
            why = i18n.tr("meeting.sign_in." + why, "en")         # Blu says it in words, not a code
        if self._join_id:
            self.blu.send({"type": "meeting-join", "id": self._join_id, "result": result, "why": why})
        if result in ("failed", "needs-you", "left"):
            self._join_id = ""

    def _blu_join(self, message: dict) -> None:
        """A meeting the admin sent Blu (by mail, WhatsApp, Telegram, Discord, or in the talk panel) to join now, or
        one that is starting (blu-theAGENT blu/mind/acts.py, invites.py)."""
        language = message.get("language") if message.get("language") in ("bn", "en") else None
        self._join_id = str(message.get("id") or "")
        result = self.join_online_meeting(str(message.get("link") or ""), language,
                                          str(message.get("passcode") or ""))
        if not result.get("ok"):
            words = "en"
            self.blu.send({"type": "meeting-join", "id": self._join_id, "result": "failed",
                           "why": i18n.tr("meeting.join_failed." + str(result.get("error")), words)})
            self._join_id = ""
            words = self._lang()
            self.notice.say("meeting-join", "microphone", i18n.tr("meeting.join_failed", words),
                            i18n.tr("meeting.join_failed." + str(result.get("error")), words))
            self.notice.place(self.topbar.geometry().bottom() + 1)

    # --- the agent cursor -----------------------------------------------------------

    @staticmethod
    def _make_agent_pointers(label: str):
        from bluaos.system.pointers import X11Pointers
        return X11Pointers(label)

    def _agent_desk(self) -> str:
        """The hidden desk an agent works on out of sight: a virtual screen of its own (Xvfb), where Blu AOS has one."""
        if getattr(self, "_desk_process", None) is None and shutil.which("Xvfb"):
            screen = self.screen()
            size = screen.geometry() if screen is not None else None
            geometry = f"{size.width()}x{size.height()}x24" if size is not None else "1920x1080x24"
            try:
                self._desk_process = subprocess.Popen(["Xvfb", AGENT_DESK, "-screen", "0", geometry, "-nolisten", "tcp"],
                                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                      stderr=subprocess.DEVNULL)
            except OSError:
                self._desk_process = None
        process = getattr(self, "_desk_process", None)
        return AGENT_DESK if process is not None and process.poll() is None else ""

    def _agent_message(self, agent: str, label: str, message: dict) -> None:
        """A cursor message from an agent; the reply goes back the way it came (Blu's link here)."""
        def reply(answer: dict) -> None:
            if answer.get("type") == "cursor-granted":
                geometry = self.screen().virtualGeometry() if self.screen() is not None else None
                if geometry is not None:
                    answer["screens"] = [{"x": s.geometry().x(), "y": s.geometry().y(), "w": s.geometry().width(),
                                          "h": s.geometry().height(), "primary": s is self.screen()}
                                         for s in self.screen().virtualSiblings()]
            self.blu.send(answer)
        self.agent_cursor.handle(agent, label, message, reply)
        session = self.agent_cursor.sessions.get(str(message.get("session") or ""))
        if message.get("type") in ("cursor-move", "cursor-drag") and session is not None and session.state == "screen":
            x, y = (message["to"] if message.get("type") == "cursor-drag" else (message.get("x"), message.get("y")))
            label_widget = self._agent_labels.get(session.id)
            if label_widget is not None and isinstance(x, int) and isinstance(y, int):
                label_widget.follow(x, y)

    def _agent_card(self, session) -> None:
        label = self._agent_labels.get(session.id)
        near = label.pos() if label is not None and label.isVisible() else QCursor.pos()
        self.agent_card.ask(session, near)

    def _agent_cursor_changed(self) -> None:
        """A label and a watch on the person's input for every session; gone with the session."""
        sessions = self.agent_cursor.sessions
        for sid in list(self._agent_labels):
            if sid not in sessions:
                self._agent_labels.pop(sid).deleteLater()
                watch = self._agent_watch.pop(sid, None)
                if watch is not None:
                    watch.setEnabled(False)
                    watch.deleteLater()
        for sid, session in sessions.items():
            if sid not in self._agent_labels:
                self._agent_labels[sid] = CursorLabel(session.label)
                pointers = session.pointers
                if hasattr(pointers, "watch_person"):
                    watch = QSocketNotifier(pointers.watch_person(), QSocketNotifier.Type.Read, self)
                    # Every watch is read (so its connection never fills up); the first session's alone counts.
                    watch.activated.connect(lambda *_a, p=pointers: self.agent_cursor.person_events(p, p.read_events()))
                    self._agent_watch[sid] = watch
            if session.state != "screen":
                self._agent_labels[sid].hide()

    def _google_credentials(self) -> tuple[str, str]:
        """Blu's own Google account for Meet (Settings › Accounts): its address, and its password from the vault, where
        the shell's account is its one reader."""
        address = self.accounts.google_address()          # its own, or Blu's Gmail's: the same account (Siam, 7 Nov)
        reply = self.vault.ask({"op": "get", "name": accounts_module.secret_name("google", "password")})
        return address, (reply.get("value", "") if reply.get("ok") else "")

    def _meet_needs_you(self, why: str) -> None:
        words = self._lang()
        self.notice.say("meeting-sign-in", "microphone", i18n.tr("meeting.sign_in", words),
                        i18n.tr("meeting.sign_in." + why, words))
        self.notice.place(self.topbar.geometry().bottom() + 1)

    def _blu_browser(self, message: dict) -> None:
        """One of Blu's steps on the meeting page (raise or lower its hand, leave; the fixed chat line)."""
        action = message.get("action")
        if action == "join":
            self.join_online_meeting(str(message.get("link") or ""))
        else:
            self.meet_driver.act(action, str(message.get("text") or ""))

    def toggle_talk(self) -> None:
        self.close_talk() if self.talk_panel.is_open() else self.open_talk()

    def open_talk(self) -> None:
        self.calendar.hide()
        self.talk_panel.open()
        self.stage._place()

    def close_talk(self) -> None:
        self.talk_panel.close_panel()

    def talk_hold(self, down: bool, reply_to: str = "") -> dict:
        """Push-to-talk: the microphone switch on while it is held (the top bar shows it), back as it was after."""
        if down:
            if self.talk.recording:
                return {"ok": True}
            control = self.controls.control("microphone")
            self._talk_microphone = bool(control.on) if control is not None else microphone.chosen()
            self.controls.set_on("microphone", True)
            result = self.talk.hold()
            if not result["ok"]:
                self.controls.set_on("microphone", self._talk_microphone)
                self._talk_microphone = None
            return result
        result = self.talk.let_go(reply_to)
        if self._talk_microphone is not None and not self.meeting.on:
            self.controls.set_on("microphone", self._talk_microphone)
        self._talk_microphone = None
        return result

    def _blu_microphone(self, message: dict) -> None:
        """Blu asks for the microphone (or is done with it): through the one switch, so the top bar shows it."""
        want = message.get("want")
        if isinstance(want, bool):
            self.controls.set_on("microphone", want)

    # --- music -------------------------------------------------------------------

    def _music_roots(self) -> list:
        """Where music is played from: Home's Music folder, and the portable SSD's BLU_FILES/Music while it is there."""
        roots = [MusicRoot("home", "Home", Path(self._storage.home()) / "Music")]
        for volume in self._storage.volumes():
            if volume.label == "BLU_FILES" and volume.mount and volume.kind in ("own", "usb"):
                roots.append(MusicRoot("files", "BLU_FILES", Path(volume.mount) / "Music"))
                break
        return roots

    def music_control(self, what: str) -> dict:
        """The dock's buttons and the keyboard's media keys."""
        action = {"toggle": self.music.toggle, "pause": self.music.pause, "stop": self.music.stop,
                  "next": self.music.next, "previous": self.music.previous}.get(what)
        return action() if action is not None else {"ok": False, "error": "unknown"}

    def _music_changed(self) -> None:
        self.stage.areas["music"].set_music(self.music.state())

    def _check_firewall(self) -> None:
        state = self._firewall.state() if self._firewall is not None else "unknown"
        self.presence.set_security(state)

    # --- the sidebar and the apps' windows --------------------------------------

    def launch(self, screen: str) -> None:
        """Open an app's window, or bring it back and forward if it is already open. Everything
        that opens an app goes through here."""
        if self._in_setup:
            return  # first boot: nothing else is available until setup is done
        entry = next((e for e in self.apps if e.screen == screen), None)
        if entry is None:
            return
        if screen == "voice":                # the Voice Assistant is the dashboard's talk panel, not a window
            self.show_home()
            self.open_talk()
            return
        if screen == BROWSER_SCREEN and chrome.present():
            # The Browser is Google Chrome for now (Siam, 8 Nov: "use main chrome for now, will change later").
            self.calendar.hide()
            self.quick.close_flyout()
            self.notification_panel.close_flyout()
            self.sidebar.note_use(entry.id)
            if self._chrome_admin is None or self._chrome_admin.poll() is not None:
                self._chrome_admin = chrome.launch_window("admin")
            self._show_chrome("admin")
            return
        self.calendar.hide()
        self.quick.close_flyout()
        self.notification_panel.close_flyout()
        self.sidebar.note_use(entry.id)
        self.windows.open(entry.id)

    def show_home(self) -> None:
        """The Dashboard: the windows on the main screen are put away (minimised), and the home screen is seen."""
        for app_id in list(self.windows.open_apps()):
            if not self.windows.on_second(app_id):
                self.windows.minimise(app_id)

    def open_launcher(self) -> None:
        """The top bar's grid: every app, to open one."""
        if self.launcher_menu is not None and self.launcher_menu.is_open():
            self.launcher_menu.close_flyout()
            return
        if self.launcher_menu is None:
            self.launcher_menu = MenuFlyout(self)
            self.launcher_menu.chosen.connect(lambda app_id: self.launch(self._apps[app_id].screen))
            self.launcher_menu.opened.connect(lambda: self.topbar.launcher.set_lit(True))
            self.launcher_menu.closed.connect(lambda: self.topbar.launcher.set_lit(False))
        language = self._lang()
        self.launcher_menu.set_items([MenuItem(entry.id, i18n.tr(f"app.{entry.id}", language), APP_ICONS.get(entry.id, "app"))
                                      for entry in self.sidebar.list.order()], i18n.tr("top.launcher", language))
        button = self.topbar.launcher
        self.launcher_menu.anchor = button
        self.launcher_menu.place(QRect(button.mapTo(self, QPoint(0, 0)), button.size()), align="left")
        self.launcher_menu.open()

    def search_results(self, text: str) -> list[tuple[str, str, str]]:
        """What the top bar's search finds: apps by their names, and Settings' sections by theirs, in the language
        in use and in English. (key, words, icon): "app:files" or "settings:display"."""
        needle = text.strip().casefold()
        if not needle:
            return []
        language = self._lang()
        found = []
        for entry in self.sidebar.list.order():
            names = {i18n.tr(f"app.{entry.id}", language), i18n.tr(f"app.{entry.id}", "en")}
            if any(needle in name.casefold() for name in names):
                found.append((f"app:{entry.id}", i18n.tr(f"app.{entry.id}", language), APP_ICONS.get(entry.id, "app")))
        for section in SETTINGS_SECTIONS:
            names = {i18n.tr(f"settings.{section}", language), i18n.tr(f"settings.{section}", "en")}
            if any(needle in name.casefold() for name in names):
                found.append((f"settings:{section}", f"{i18n.tr('app.settings', language)} › {i18n.tr(f'settings.{section}', language)}",
                              "settings"))
        return found

    def _search(self, text: str) -> None:
        results = self.search_results(text)
        if not text.strip():
            if self.search_menu is not None:
                self.search_menu.close_flyout()
            return
        if self.search_menu is None:
            self.search_menu = MenuFlyout(self)
            self.search_menu.chosen.connect(self._search_open)
        language = self._lang()
        items = [MenuItem(key, words, icon) for key, words, icon in results] or [MenuItem("", i18n.tr("top.nothing", language))]
        self.search_menu.set_items(items, "")
        field = self.topbar.search
        self.search_menu.anchor = field
        self.search_menu.place(QRect(field.mapTo(self, QPoint(0, 0)), field.size()), align="left")
        if not self.search_menu.is_open():
            self.search_menu.open()
            field.setFocus()                  # typing goes on in the field, not in the list

    def _search_go(self, text: str) -> None:
        results = self.search_results(text)
        if results:
            self._search_open(results[0][0])

    def _search_open(self, key: str) -> None:
        if not key:
            return
        kind, _, name = key.partition(":")
        self.topbar.search.clear()
        if self.search_menu is not None:
            self.search_menu.close_flyout()
        if kind == "app" and name in self._apps:
            self.launch(self._apps[name].screen)
        elif kind == "settings":
            self.open_settings(name)

    def _tick_clock(self) -> None:
        self.topbar.set_clock(self.timekeeper.now())
        if self.meeting.on:
            self._meeting_changed()               # how long it has been recording, on the Meeting button

    def _rescale(self) -> None:
        """Everything in the frame is the design's size at 1920 x 1080 times one number, worked out from the screen."""
        scale = min(max(min(self.width() / DESIGN[0], self.height() / DESIGN[1]), SCALES[0]), SCALES[1])
        if abs(scale - self.scale) < 0.004 and self.sidebar.scale == scale:
            return
        self.scale = scale
        self.topbar.set_scale(scale)
        self.sidebar.set_scale(scale)
        self.stage.set_scale(scale)
        for host in self.findChildren(ScreenHost):
            host.setZoomFactor(scale)

    def open_settings(self, section: str = "") -> None:
        """Open the Settings app, at `section` if one is named ("network", "sound", ...)."""
        if section:
            self.bridge.request_section(section)
        self.launch("settings")

    def host(self, screen: str) -> ScreenHost | None:
        """The web view showing `screen`: an open app's, or the wizard's during first boot."""
        if screen == SETUP_SCREEN:
            return self.wizard
        window = next((self.windows.window(e.id) for e in self.apps if e.screen == screen), None)
        return window.host if window is not None else None

    def hosts(self) -> list[ScreenHost]:
        open_hosts = [self.windows.window(app_id).host for app_id in self.windows.open_apps()]
        return open_hosts + ([self.wizard] if self.wizard is not None else [])

    def _make_host(self, screen: str, parent: QWidget | None = None) -> ScreenHost:
        """A view on one screen, with that screen's bridge and no other."""
        host, self._spare = self._spare, None        # the one made ready at the start, if it is still unused
        if host is None:
            host = ScreenHost(parent, screen=None)
        else:
            host.setParent(parent)
            host.show()
        name, bridge = self._bridges[screen]
        host.expose(name, bridge, {screen})
        host.setZoomFactor(self.scale)                # an app's page is the design's size times the frame's scale
        host.load_screen(screen)
        return host

    # --- installed apps (the App Library's): their own window, held in a Blu AOS window ---------------------------

    def open_installed_app(self, app_id: str) -> dict:
        """Start an installed app in its sandbox and give it a Blu AOS window: its own X window is found by its class
        name (bluaos/system/xwindows.py) and held inside. Blu AOS has no window manager: on its own the app's window
        opened bare and went behind the shell at the first click (the VM test of 1.2.37.10, 7 Nov)."""
        started = self.app_host.launch(app_id)
        if not started.get("ok"):
            return started
        key = APP_WINDOW + app_id
        if started.get("already") and self.windows.status(key) != "closed":
            self.windows.open(key)
            return started
        self._app_names[key] = self.app_host.name(app_id, self._lang())
        self.windows.open(key)
        return started

    def _populate_chrome_window(self, window: AppWindow) -> None:
        from bluaos.system import xwindows
        profile = window.app_id[len(CHROME_WINDOW):]
        window.own_title = self._app_names.get(window.app_id, "Chrome")
        window.set_language(self._lang())
        if profile == "blu":
            alive = self.chrome_agent.running
        else:
            alive = lambda: self._chrome_admin is not None and self._chrome_admin.poll() is None
        self._hold_foreign(window, lambda: xwindows.find(klass=chrome.window_class(profile)), alive)

    def _populate_app_window(self, window: AppWindow) -> None:
        from bluaos.appsandbox import window_name
        from bluaos.system import xwindows
        app_id = window.app_id[len(APP_WINDOW):]
        window.own_title = self._app_names.get(window.app_id, app_id)
        window.set_language(self._lang())
        self._hold_foreign(window, lambda: xwindows.find(window_name(app_id)),
                           lambda: self.app_host.running.get(app_id) is not None
                           and self.app_host.running[app_id][0].poll() is None)

    def _hold_foreign(self, window: AppWindow, find_window, alive) -> None:
        """Another program's own X window (an app's, Chrome's), found and held inside a Blu AOS window; the window goes
        when the program ends."""
        inside = QVBoxLayout(window.content)
        inside.setContentsMargins(0, 0, 0, 0)
        waiting = QLabel(i18n.tr("library.opening", self._lang()), window.content)
        waiting.setAlignment(Qt.AlignmentFlag.AlignCenter)
        waiting.setStyleSheet("color: #9FB7CC; font-size: 14px;")
        inside.addWidget(waiting)
        tries = {"n": 0}
        look = QTimer(window)
        look.setInterval(300)

        def find() -> None:
            tries["n"] += 1
            if not alive():
                look.stop()
                self.windows.close(window.app_id)          # it ended (or never started): its window goes too
                return
            found = find_window()
            if not found:
                if tries["n"] > 100:                       # 30 s: say so, and leave the window open for it
                    waiting.setText(i18n.tr("library.no_window", self._lang()))
                return
            look.stop()
            foreign = QWindow.fromWinId(found[0])
            holder = QWidget.createWindowContainer(foreign, window.content)
            holder.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            inside.removeWidget(waiting)
            waiting.deleteLater()
            inside.addWidget(holder)
            window.focus_widget = holder
            holder.setFocus()
            watch = QTimer(window)
            watch.setInterval(1500)
            watch.timeout.connect(lambda: not alive() and (watch.stop(), self.windows.close(window.app_id)))
            watch.start()
        look.timeout.connect(find)
        look.start()

    def _populate_window(self, window: AppWindow) -> None:
        if window.app_id.startswith(APP_WINDOW):
            self._populate_app_window(window)
            return
        if window.app_id.startswith(CHROME_WINDOW):
            self._populate_chrome_window(window)
            return
        screen = self._apps[window.app_id].screen
        host = self._make_host(screen, window.content)
        inside = QVBoxLayout(window.content)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(host)
        window.host = host
        window.focus_widget = host
        if screen == BROWSER_SCREEN:
            self.browser_surface.attach(window.content)
            self.browser_surface.set_screen_active(True)

    def _dispose_window(self, window: AppWindow) -> None:
        # Closing an app's window ends the app: its view goes with the window (and with the view its page, its web
        # process and its web channel); the bridge stays, ready for the next window. The Browser ends its tabs too
        # (their pages are views of their own, under its chrome), and Settings stops watching the updater. Music is
        # the one that goes on: its sound process is the shell's, and the dashboard's Music plays and stops it.
        if window.app_id.startswith(APP_WINDOW):
            self.app_host.stop(window.app_id[len(APP_WINDOW):])     # closing its window ends the app
            return
        if window.app_id == CHROME_WINDOW + "admin":
            if self._chrome_admin is not None and self._chrome_admin.poll() is None:
                self._chrome_admin.terminate()                      # closing the Browser closes Chrome
            self._chrome_admin = None
            return
        if window.app_id == CHROME_WINDOW + "blu":
            if self.meet_driver.stage not in ("waiting", "in"):
                self.chrome_agent.stop()                            # not in a meeting: Blu's Chrome goes with it
            return
        screen = self._apps[window.app_id].screen
        if screen == BROWSER_SCREEN:
            self.browser_surface.set_screen_active(False)
            self.browser_surface.end()
            self.browser_surface.attach(None)
        elif screen == "settings":
            self.updates.watch(False)
            self.bridge.watchSound(False)

    def _tile_rect(self, app_id: str) -> QRect | None:
        """Where an app's icon is in the sidebar: where its window flies from, and back to."""
        tile = self.sidebar.tile(self._apps[app_id].screen) if app_id in self._apps else None
        if tile is None or not tile.isVisible():
            return None
        pane = self.sidebar.scroll
        if not pane.rect().intersects(QRect(tile.mapTo(pane, tile.rect().topLeft()), tile.size())):
            return None                 # scrolled out of sight: nowhere to fly from
        box = tile.icon_rect().toRect()
        return QRect(tile.mapTo(self, box.topLeft()), box.size())

    def _windows_changed(self) -> None:
        states = {self._apps[app_id].screen: self.windows.status(app_id) for app_id in self.windows.open_apps()
                  if app_id in self._apps}
        active = self.windows.active
        self.sidebar.set_states(states, self._apps[active].screen if active in self._apps else None)
        self._rest_or_wake_presence()
        self._stack_overlays()

    def _stack_overlays(self) -> None:
        """What is over a maximised window stays over it: the panels the frame opens, what it says for a moment,
        and the screens that cover everything (locked, repair, a question, the start and the end)."""
        if not self.full.isVisible():
            self._revealed = ""
            return
        for widget in (self.calendar, self.quick, self.notification_panel, self.launcher_menu, self.search_menu,
                       self.screens_menu, self.layout_menu, self.notice, self.level_hint, self.confirm,
                       self.lock_screen, self.repair_screen, self.boot, self.shutdown):
            if widget is not None and widget.isVisible():
                widget.raise_()

    def _reveal(self, which: str) -> None:
        """Over a maximised window, the rail ("rail") or the top bar ("top") comes back at the screen's edge,
        until the pointer leaves it; "" puts them back under the window."""
        if which == getattr(self, "_revealed", ""):
            return
        self._revealed = which
        if which == "rail":
            self.sidebar.raise_()
        elif which == "top":
            self.topbar.raise_()
        else:
            self.full.raise_()
        self._stack_overlays()

    def _rest_or_wake_presence(self) -> None:
        """Blu's stream is only drawn while some of it can be seen: not under a maximised window, and
        not under the pictures that have the whole screen to themselves."""
        hidden = (self.windows.covered() or self.boot.isVisible() or self.shutdown.isVisible()
                  or self.lock_screen.is_locked() or self.repair_screen.is_up())
        self.presence.set_running(not hidden)
        self.music.listen(self.presence.wants_sound(), "nucleus")   # heard only for a nucleus that shows it

    # --- the top bar's two panels -----------------------------------------------------

    def _anchor(self, widget: QWidget) -> QRect:
        return QRect(widget.mapTo(self, widget.rect().topLeft()), widget.size())

    def toggle_quick_settings(self) -> None:
        if self.quick.is_open():
            self.quick.close_flyout()
            return
        self.calendar.hide()
        self.notification_panel.close_flyout()
        self._show_quick()
        self.quick.place(self._anchor(self.topbar.status), align="right", gap=10)
        self.quick.open()

    def _toggle_control(self, control_id: str) -> None:
        result = self.controls.toggle(control_id)
        if not result["ok"]:
            key = f"quick.error.{result['error']}"
            self.quick.set_note(i18n.tr(key if key in i18n.STRINGS else "quick.error.failed", self._lang()))

    def _show_quick(self, snapshot: dict | None = None, language: str | None = None) -> None:
        self.quick.show_snapshot(snapshot if snapshot is not None else self.controls.snapshot(), language or self._lang(),
                                 self._battery_seen, screens=self.display.snapshot())

    def _quick_toggled(self, control_id: str) -> None:
        if control_id == SCREENS:            # the second screen's tile: the next of the four, as Super+P
            self.switch_screens()
            self._show_quick()
            return
        self._toggle_control(control_id)

    def _quick_more(self, section: str) -> None:
        if section == SCREENS_MENU:
            self.open_screens_menu()
            return
        self.open_settings(section)

    def open_screens_menu(self) -> None:
        """The four things a second screen can be for, to choose one: the second screen's tile's arrow."""
        if self.screens_menu is None:
            self.screens_menu = MenuFlyout(self)
            self.screens_menu.chosen.connect(self.choose_screen_mode)
        mode = self.display.second_mode()
        language = self._lang()
        self.screens_menu.set_items([MenuItem(m, i18n.tr(f"settings.display.mode.{m}", language), checked=m == mode)
                                     for m in display.SECOND_MODES], i18n.tr("quick.screens", language))
        tile = self.quick.tiles[SCREENS]
        self.screens_menu.anchor = tile
        self.screens_menu.place(QRect(tile.mapTo(self, QPoint(0, 0)), tile.size()), align="left")
        self.screens_menu.open()

    def choose_screen_mode(self, mode: str) -> None:
        if self.display.set_second(mode)["ok"]:
            self.level_hint.show_note(SCREEN_MARKS[mode], i18n.tr(f"settings.display.mode.{mode}", self._lang()))
            self._after_arranging()

    # --- a second screen comes or goes ----------------------------------------------------------

    def _screens_changed(self) -> None:
        """A monitor was plugged in or pulled out: arrange them as the mode says (a newly connected second screen
        as Settings says one is to be used), say so, and look again a moment later."""
        has = self.display.has_second()
        news = has and not self._second_seen
        self._second_seen = has
        if news:
            self.display.connected()
        self.display.settle()
        self._settle_tries = 0
        self._after_arranging()
        if news and not self.lock_screen.is_locked():
            self.say_screen_connected()

    def _after_arranging(self) -> None:
        self._settle_check.start()
        self.bridge.announce()
        if self.quick.is_open():
            self._show_quick()

    def _check_screens(self) -> None:
        """A moment after arranging the screens: if they are not as they should be (a monitor that came up a
        little late, say), arrange them again; a few tries, then they are left as they are."""
        if self.display.holds() or self._settle_tries >= SETTLE_TRIES:
            return
        self._settle_tries += 1
        self.display.settle()
        self._settle_check.start()

    def say_screen_connected(self) -> None:
        """The notice for a newly connected second screen: what it is, and what it is being used for."""
        language = self._lang()
        seen = self.display.snapshot()
        name = seen.get("second_name") or i18n.tr("notice.screen.unnamed", language)
        mode = i18n.tr(f"settings.display.mode.{seen['second']}", language)
        self.notice.say("screens", "screens", i18n.tr("notice.screen.title", language).replace("{name}", name),
                        i18n.tr("notice.screen.body", language).replace("{mode}", mode),
                        i18n.tr("notice.screen.change", language))
        self.notice.place(self.topbar.geometry().bottom() + 1)

    def press_level_key(self, control_id: str, steps: int) -> None:
        """A volume, mute or brightness key: a step up or down (`steps` 0 is the mute key), shown as it moves."""
        if steps == 0:
            self.controls.toggle(control_id)
        else:
            self.controls.nudge(control_id, steps)
        control = next((c for c in self.controls.snapshot()["controls"] if c["id"] == control_id), None)
        if control is not None and (control["available"] or control.get("missing")):
            self.level_hint.show_control(control, self._lang())

    def open_repair(self) -> None:
        """Put the repair screen up (Ctrl+Alt+Shift+R, or the locked screen's "Repair"). Whatever is beneath
        stays as it is: a locked machine is still locked when the repair screen is put away."""
        self.calendar.hide()
        self.quick.close_flyout(now=True)
        self.notification_panel.close_flyout(now=True)
        self.confirm.hide()
        self.level_hint.hide()
        self.repair_screen.open()
        self._cover_second_screen()
        self._rest_or_wake_presence()

    def _repair_closed(self) -> None:
        if self.lock_screen.is_locked():
            self.lock_screen.field.setFocus()
        self._cover_second_screen()
        self._rest_or_wake_presence()

    def open_sign_in(self, address: str = SIGN_IN_ADDRESS) -> None:
        """Open the page a network wants signing in to (a hotel's, a café's) in the Browser."""
        self.launch(BROWSER_SCREEN)
        self.browser_surface.new_tab(address)

    @pyqtSlot(str)
    def _keyboard_plugged(self, _folder: str) -> None:
        """Something came or went among the machine's input devices: once it has settled, hand the layouts over again."""
        self._keyboards_settle.start()

    def switch_screens(self) -> None:
        """What the second screen is for, the next of the four (Super+P), said on the screen as it changes.
        It is also the way back from an arrangement that left nothing to see."""
        mode = self.display.cycle_second()
        if mode is None:
            return
        self.level_hint.show_note(SCREEN_MARKS[mode], i18n.tr(f"settings.display.mode.{mode}", self._lang()))
        self._after_arranging()

    def switch_layout(self) -> None:
        """English, or the other layout (Super+Space, or the top bar's button), said on the screen as it changes."""
        if not self.keyboard.snapshot()["can_switch"]:
            return
        self.keyboard.switch()
        self.level_hint.show_layout(self.keyboard.snapshot())

    def choose_layout(self, layout_id: str) -> None:
        """Type in this layout from now on (the top bar's list), said on the screen as it changes."""
        if self.keyboard.choose(layout_id)["ok"]:
            self.level_hint.show_layout(self.keyboard.snapshot())

    def _layout_pressed(self) -> None:
        if self.keyboard.snapshot()["choose"]:
            self.open_layout_menu()
        else:
            self.switch_layout()

    def open_layout_menu(self) -> None:
        """The layouts that are on, to choose one from: the top bar's button, with more than two on."""
        if self.layout_menu is not None and self.layout_menu.is_open():
            self.layout_menu.close_flyout()
            return
        if self.layout_menu is None:
            self.layout_menu = MenuFlyout(self)
            self.layout_menu.chosen.connect(self.choose_layout)
            self.layout_menu.opened.connect(lambda: self.topbar.layout_button.set_lit(True))
            self.layout_menu.closed.connect(lambda: self.topbar.layout_button.set_lit(False))
        active = self.keyboard.active()
        self.layout_menu.set_items(
            [MenuItem(l.id, l.name if l.native == l.name else f"{l.native}  ·  {l.name}", checked=l == active)
             for l in self.keyboard.on()],
            i18n.tr("settings.keyboard", self._lang()))
        button = self.topbar.layout_button
        self.layout_menu.anchor = button
        self.layout_menu.place(QRect(button.mapTo(self, QPoint(0, 0)), button.size()), align="right")
        self.layout_menu.open()

    def _layout_changed(self) -> None:
        """The keyboard is in another layout, or other layouts are switched on."""
        keyboard = self.keyboard.snapshot()
        self.topbar.set_layout(keyboard)
        self.lock_screen.set_layout(keyboard)

    def _controls_changed(self) -> None:
        """Something about the quick controls changed (here, in Settings, or by itself)."""
        if self.controls.keep_microphone():      # the machine's input is not as the switch is: put right (and said)
            return
        snapshot = self.controls.snapshot()
        self._controls_seen = snapshot
        self.topbar.set_status(snapshot["status"])
        mic = next(c for c in snapshot["controls"] if c["id"] == "microphone")
        heard = mic["available"] and microphone.chosen()
        self.topbar.set_microphone("none" if not mic["available"] else "on" if heard or mic["on"] else "off")
        self.music.allow_microphone(heard)       # off: the sound process never opens its microphone ear
        if self.quick.is_open():
            self._show_quick(snapshot)

    def _battery_changed(self) -> None:
        self._battery_seen = self.battery.battery().as_dict()
        self.topbar.set_battery(self._battery_seen)
        if self.quick.is_open():
            self._show_quick()

    def toggle_notifications(self) -> None:
        if self.notification_panel.is_open():
            self.notification_panel.close_flyout()
            return
        self.calendar.hide()
        self.quick.close_flyout()
        self._show_notifications()
        self.notification_panel.open()

    def _show_notifications(self) -> None:
        panel = self.notification_panel
        anchor = self._anchor(self.topbar.bell)
        panel.limit = max(self.height() - anchor.bottom() - 10 - 2 * GAP, 240)
        panel.show_snapshot(self.notifications.snapshot(), self._lang())
        panel.place(anchor, align="left", gap=10)

    def _act_on_notification(self, notification_id: str, action: str) -> None:
        """Do what was asked of a notification. That is also what clears it."""
        result = self.notifications.act(notification_id, action)
        self._refresh_notifications()
        if result.get("ok") and result.get("screen"):
            self.launch(result["screen"])       # which also puts the panel away
            if result.get("address"):
                self.browser_surface.new_tab(result["address"])

    def _refresh_notifications(self) -> None:
        summary = self.notifications.summary()
        self.topbar.set_notification_counts(summary["count"], summary["security"])
        if self.notification_panel.is_open():
            self._show_notifications()

    def _watch(self) -> None:
        """What changes without anyone here changing it."""
        summary = self.notifications.summary()
        if (summary["count"], summary["security"]) != (self.topbar.bell.unread, self.topbar.bell.security):
            self._refresh_notifications()
        if self.controls.snapshot() != self._controls_seen:
            self._controls_changed()
            self.bridge.announce()
        if self.battery.battery().as_dict() != self._battery_seen:
            self._battery_changed()
        if self.display.plugged_changed():          # a monitor came or went
            self._screens_changed()

    def _sample_metrics(self) -> None:
        """The HUD's meters and the top bar's chips, from the machine itself; what it cannot say is not shown."""
        reading = self.metrics.sample()
        history = self.metrics.history
        language = self._lang()
        say = lambda text: i18n.digits(text, language)                  # noqa: E731
        of = lambda used, total: say(i18n.tr("home.of", language).replace("{used}", used).replace("{total}", total))  # noqa: E731
        cores = os.cpu_count() or 1
        ghz = sensors.cpu_ghz()
        now = self.sensed_now
        now.update(ghz=ghz, temperature=sensors.cpu_temperature(), fan=sensors.fan_rpm(), power=sensors.power_watts(),
                   gpu=sensors.gpu_busy())
        self.sensed["down"].append(reading.net_down)
        self.sensed["up"].append(reading.net_up)
        if now["temperature"] is not None:
            self.sensed["temperatures"].append(now["temperature"])
        if now["gpu"] is not None:
            self.sensed["gpu"].append(now["gpu"])
        if ghz is not None:
            self.sensed["ghz"].append(ghz)
        meters = self.stage.hud.meters
        meters["cpu"].set_reading(reading.cpu, say(f"{reading.cpu * 100:.0f}%"),
                                  say(f"{ghz} GHz") if ghz else say(i18n.tr("home.cores", language).replace("{n}", str(cores))),
                                  list(history["cpu"]))
        gpu = now["gpu"]
        corner = meters["top_right"]
        if gpu is not None:                     # a separate graphics card that says its load
            corner.key = "gpu"
            corner.set_reading(gpu, say(f"{gpu * 100:.0f}%"), "", list(self.sensed["gpu"]))
        else:                                    # every machine has a network: its speed, never a made-up GPU
            corner.key = "network"
            peak = max(max(history["net"], default=0.0), 64 * 1024)
            corner.set_reading(None, say(metrics.format_rate(reading.net_down + reading.net_up)),
                               say(f"↓ {metrics.format_rate(reading.net_down)}  ↑ {metrics.format_rate(reading.net_up)}"),
                               list(history["net"]), ceiling=peak)
        meters["ram"].set_reading(reading.memory, say(f"{reading.memory * 100:.0f}%"),
                                  of(metrics.format_bytes(reading.memory_used), metrics.format_bytes(reading.memory_total)),
                                  list(history["memory"]))
        meters["storage"].set_reading(reading.disk, say(f"{reading.disk * 100:.0f}%"),
                                      of(metrics.format_bytes(reading.disk_used), metrics.format_bytes(reading.disk_total)),
                                      list(history["disk"]))
        self.topbar.set_readings(metrics.format_rate(reading.net_down), metrics.format_rate(reading.net_up),
                                 now["temperature"], now["fan"], now["power"])
        self.stage.hud.uptime = say(uptime_text(self.metrics, i18n.tr("home.uptime.day", language)))
        self.stage.hud.update()
        self.presence.set_load(reading.cpu)
        if self.second_stage is not None:
            self.second_stage.set_load(reading.cpu)

    def machine_facts(self) -> dict:
        """What System Info says the machine is: bluaos.hardware's facts, its name, and its screen."""
        screen = self.screen()
        shown = self.display.snapshot()
        return {**hardware.snapshot(), "name": platform.node() or None,
                "display": {"resolution": shown["current"] or None, "screens": len(shown["screens"]) or 1,
                            "refresh": round(screen.refreshRate()) if screen is not None and screen.refreshRate() > 1 else None,
                            "scale": round((screen.devicePixelRatio() if screen is not None else 1.0) * 100),
                            "names": [s["name"] for s in shown["screens"] if s.get("name")]}}

    def performance(self) -> dict:
        """What the Performance screen shows: the latest reading, the last two minutes of each, and the readings a
        machine may not have at all, None where it has not."""
        reading, history = self.metrics.latest, self.metrics.history
        return {"now": dataclasses.asdict(reading) if reading is not None else {},
                "cpu": list(history["cpu"]), "memory": list(history["memory"]), "disk": list(history["disk"]),
                "net": list(history["net"]), "down": list(self.sensed["down"]), "up": list(self.sensed["up"]),
                "temperatures": list(self.sensed["temperatures"]), "gpu_history": list(self.sensed["gpu"]),
                "ghz_history": list(self.sensed["ghz"]),
                "cores": os.cpu_count() or 1, **self.sensed_now}

    def _lang(self) -> str:
        return self.preferences.language

    # --- first boot ----------------------------------------------------------------

    def _set_setup_layout(self, on: bool) -> None:
        """First boot: the wizard has the whole area below the top bar, and nothing else is shown."""
        for widget in (self.sidebar, self.stage, self.topbar.status, self.topbar.search, self.topbar.launcher,
                       self.topbar.settings_button):
            widget.setVisible(not on)
        self.topbar.bell.setEnabled(not on)
        if on:
            self.wizard = self._make_host(SETUP_SCREEN)
            self.body.insertWidget(0, self.wizard, 1)
        elif self.wizard is not None:
            self.body.removeWidget(self.wizard)
            self.wizard.hide()
            self.wizard.deleteLater()
            self.wizard = None

    def _setup_finished(self) -> None:
        self._in_setup = False
        self._set_setup_layout(False)
        owner = settings.get(OWNER_SETTING) or getpass.getuser().capitalize()
        self.topbar.set_owner(owner)
        self.sidebar.set_owner(owner)
        self.lock_screen.set_owner(owner)

    def _accent_changed(self, _colour: str) -> None:
        self.topbar.restyle()
        self.stage.restyle()
        self.lock_screen.restyle()
        self.repair_screen.restyle()
        for host in self.hosts():
            host.refresh_theme()
        for widget in (self.sidebar, self.stage, *self.sidebar.findChildren(QWidget)):
            widget.update()

    def _motion_changed(self, still: bool) -> None:
        """Reduced motion on or off: the web screens get it with the palette; the frame's own moving parts follow."""
        for host in self.hosts():
            host.refresh_theme()
        for widget in self.findChildren(QWidget):
            follow = getattr(widget, "set_still", None)
            if callable(follow):
                follow(still)
        self._rest_or_wake_presence()

    def _language_changed(self, language: str) -> None:
        self.sidebar.set_language(language)
        self.topbar.set_language(language)
        self.stage.set_language(language)
        self.windows.set_language(language)
        self.shutdown.language = language
        self.lock_screen.set_language(language)
        self.repair_screen.set_language(language)
        self.calendar.set_language(language)
        if self.second_stage is not None:
            self.second_stage.set_language(language)
        self.browser_surface.language = language
        if self.quick.is_open():
            self._show_quick(language=language)
        if self.notification_panel.is_open():
            self._show_notifications()
        self._tick_clock()
        self._sample_metrics()

    # --- power, and the pictures at either end of the day ---------------------------------

    def play_boot(self, skippable: bool = False, at: float = 0.0) -> None:
        """Show the boot animation over everything; the shell is underneath when it ends. `at`: where to
        carry on from (1.5 s right after the machine started: where the boot splash holds it)."""
        self.boot.skippable = skippable
        self.boot.start(at=at)
        self._rest_or_wake_presence()

    def ask_power(self, action: str) -> None:
        """Ask before sleeping, powering off or rebooting. Nothing happens until the answer is yes."""
        if action not in self.power.actions():
            return
        lang = self._lang()
        self.calendar.hide()
        self.quick.close_flyout()
        self.notification_panel.close_flyout()
        self.confirm.ask(action, POWER_ICONS[action],
                         i18n.tr(f"power.confirm.{action}.title", lang), i18n.tr(f"power.confirm.{action}.body", lang),
                         confirm=i18n.tr(f"power.{action}", lang), cancel=i18n.tr("power.cancel", lang),
                         danger=action in SHUTDOWN_KINDS)

    def _power_confirmed(self, action: str) -> None:
        if action in SHUTDOWN_KINDS:
            self.shutdown.start(action)      # the picture first; the machine goes when it ends
            self._rest_or_wake_presence()
        else:
            self.lock()                      # asleep is locked: the locked screen is what it wakes to
            self._perform_power(action)

    def _browser_full_screen(self, full: bool) -> None:
        """A page fills the screen: the way out is said at the foot of it for a few seconds ("Esc  Leave full screen")."""
        if full:
            self.level_hint.show_note("Esc", i18n.tr("browser.fullscreen.hint", self._lang()), FULL_HINT_MS)
        elif self.level_hint.control_id == "note" and self.level_hint.badge == "Esc":
            self.level_hint.hide()

    def lock(self, starting: bool = False) -> bool:
        """Lock the screen now: nothing of the shell is left showing or answering, and the device password
        opens it. False on a machine with no owner yet (there is nothing to lock with), and during first boot,
        unless the machine is only now `starting`: one that already has an owner is asked whatever follows."""
        if self.lock_screen.is_locked():
            return True
        if (self._in_setup and not starting) or not self.lock_screen.engage():
            return False
        self.repairing.close()               # a repair session does not outlast the machine being locked
        self.browser_surface.leave_full_screen()     # a video playing full screen does not stay over the locked screen
        if self.repair_screen.is_up():
            self.repair_screen.leave()
        self._cover_second_screen()          # a second screen is no way round the lock
        self.notice.dismiss()
        self.calendar.hide()
        self.quick.close_flyout(now=True)
        self.notification_panel.close_flyout(now=True)
        self.sidebar.power.set_expanded(False, now=True)
        self.confirm.hide()
        self.level_hint.hide()
        self.lock_screen.repaint()           # on the screen now, before the machine sleeps, not when it wakes
        self._rest_or_wake_presence()
        return True

    def _shutdown_finished(self, kind: str) -> None:
        if not self._perform_power(kind):
            self.shutdown.dismiss()          # it did not go down: come back, and say so
            self._rest_or_wake_presence()

    def _perform_power(self, action: str) -> bool:
        result = self.power.perform(action, confirm=True)
        if result["ok"]:
            self.power_done.emit(action)
            return True
        lang = self._lang()
        detail = result.get("detail", "")
        self.confirm.tell("warning", i18n.tr("power.error.title", lang),
                          i18n.tr("power.error.body", lang) + (f"\n{detail}" if detail else ""),
                          i18n.tr("power.error.dismiss", lang))
        return False

    # --- calendar ----------------------------------------------------------

    def _toggle_calendar(self) -> None:
        if self.calendar.isVisible():
            self.calendar.hide()
            return
        self.calendar.open()
        self._place_calendar()

    def _place_calendar(self) -> None:
        """Under the date and the time, its right edge with theirs, over the home screen and any window on it."""
        chip = self.topbar.time_chip
        corner = chip.mapTo(self, chip.rect().bottomRight())
        x = corner.x() - self.calendar.width()
        self.calendar.move(max(min(x, self.width() - self.calendar.width() - GAP), 0), corner.y() + 8)
        self.calendar.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()
        self.full.setGeometry(self.rect())
        if self.calendar.isVisible():
            self._place_calendar()
        self.quick.close_flyout(now=True)                 # what they hang from has moved
        self.notification_panel.close_flyout(now=True)
        if self.layout_menu is not None:
            self.layout_menu.close_flyout(now=True)

    def _window_keys(self, event) -> bool:
        """The keys that manage app windows, from anywhere in the shell: Alt+Tab the next window, Alt+F4 closes the
        one in front, Super+D the dashboard, Super+Up maximises or restores it, Super+Down minimises it,
        Super+Shift+Left or Right sends it to the other screen. True if one of them was pressed."""
        key, mods = event.key(), event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        alt, meta = Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.MetaModifier
        shift = Qt.KeyboardModifier.ShiftModifier
        wanted = {(Qt.Key.Key_Tab, alt): "next", (Qt.Key.Key_Backtab, alt | shift): "next", (Qt.Key.Key_F4, alt): "close",
                  (Qt.Key.Key_D, meta): "home", (Qt.Key.Key_Up, meta): "maximise", (Qt.Key.Key_Down, meta): "minimise",
                  (Qt.Key.Key_Left, meta | shift): "send", (Qt.Key.Key_Right, meta | shift): "send"}
        what = wanted.get((key, mods))
        if what is None:
            return False
        if event.isAutoRepeat() or self.lock_screen.is_locked() or self.repair_screen.is_up():
            return True
        active = self.windows.active
        if what == "next":
            apps = self.windows.open_apps()
            if apps:
                order = [app for app in self.windows._stack if app in apps]
                self.windows.open(order[0] if active is not None and len(order) > 1 else order[-1])
        elif what == "home":
            self.show_home()
        elif active is not None:
            {"close": self.windows.close, "maximise": self.windows.toggle_maximise,
             "minimise": self.windows.minimise, "send": self.windows.send}[what](active)
        return True

    def _search_keys(self, obj, event) -> bool:
        """In the search field, while its results show: Up and Down move through them, Enter opens the one the keyboard
        is on (else the first), Esc puts them away."""
        menu = self.search_menu
        if obj is not self.topbar.search or menu is None or not menu.is_open():
            return False
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            menu.step(1 if event.key() == Qt.Key.Key_Down else -1)
            return True
        if event.key() == Qt.Key.Key_Escape:
            menu.close_flyout()
            self.topbar.search.clear()
            return True
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and menu.current_key():
            self._search_open(menu.current_key())
            return True
        return False

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and isinstance(obj, QWidget) \
                and obj.window() in (self, self.second_stage) and (self._window_keys(event) or self._search_keys(obj, event)):
            return True
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_P \
                and event.modifiers() == Qt.KeyboardModifier.MetaModifier and self.display.has_second():
            if not event.isAutoRepeat():
                self.switch_screens()
            return True
        if event.type() == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget) \
                and self.second_stage is not None and not obj.window().isActiveWindow() \
                and obj.window() in (self, self.second_stage):
            obj.window().activateWindow()        # two screens and nothing but the shell to say which has the keyboard
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_R and event.modifiers() == REPAIR_KEYS:
            if not event.isAutoRepeat() and not self.repair_screen.is_up():
                self.open_repair()
            return True
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space \
                and event.modifiers() == Qt.KeyboardModifier.MetaModifier and self.keyboard.snapshot()["can_switch"]:
            if not event.isAutoRepeat():
                self.switch_layout()                             # whatever is being typed in: the layout is the machine's
            return True
        if event.type() == QEvent.Type.KeyPress and event.key() in MEDIA_KEYS:
            if not event.isAutoRepeat():
                self.music_control(MEDIA_KEYS[event.key()])      # whatever has the keyboard: these keys are Music's
            return True
        if event.type() == QEvent.Type.KeyPress and event.key() in LEVEL_KEYS:
            control, steps = LEVEL_KEYS[event.key()]
            if steps or not event.isAutoRepeat():                # a mute key held down is one press, not a flicker
                self.press_level_key(control, steps)             # whatever has the keyboard: these keys are the machine's
            return True
        if event.type() == QEvent.Type.MouseMove and self.full.isVisible() and isinstance(obj, QWidget) \
                and obj.window() is self:
            here = self.mapFromGlobal(event.globalPosition().toPoint())
            revealed = getattr(self, "_revealed", "")
            if here.x() <= EDGE and here.y() > self.topbar.height():
                self._reveal("rail")
            elif here.y() <= EDGE:
                self._reveal("top")
            elif revealed == "rail" and here.x() > self.sidebar.width() + 24:
                self._reveal("")
            elif revealed == "top" and here.y() > self.topbar.height() + 24:
                self._reveal("")
        if event.type() != QEvent.Type.MouseButtonPress or not isinstance(obj, QWidget):
            return False
        where = event.globalPosition().toPoint()
        inside = lambda w: w.rect().contains(w.mapFromGlobal(where))  # noqa: E731
        # A click anywhere outside the calendar and the clock puts the calendar away.
        if self.calendar.isVisible() and QApplication.activePopupWidget() is None:  # the timezone list is a popup
            if not inside(self.calendar) and not inside(self.topbar.date_chip) and not inside(self.topbar.time_chip):
                self.calendar.hide()
        # And one outside the power block closes it again.
        if self.sidebar.power.expanded and not inside(self.sidebar.power):
            self.sidebar.power.set_expanded(False)
        return False

    # --- lock-down ---------------------------------------------------------

    def closeEvent(self, event) -> None:
        if self._leaving:
            event.accept()
        else:
            event.ignore()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            # A minimised window keeps its fullscreen flag, so check both.
            if self.isMinimized() or not self.isFullScreen():
                self._reclaim_timer.start()  # put it back
        super().changeEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._said_ready:
            # The shell is up: after an update, this is what keeps the new system copy (bluaos/update.py).
            self._said_ready = True
            QTimer.singleShot(READY_AFTER_MS, mark_ready)
        if not self.isActiveWindow():
            self._claims = 0
            self._claim_timer.start()

    def _claim_keyboard(self) -> None:
        """Ask for the keyboard until the shell has it (the first ask can come before the window is up)."""
        self._claims += 1
        if self.isActiveWindow() or not self.isVisible() or self._claims > CLAIM_TRIES:
            self._claim_timer.stop()
            return
        self.activateWindow()

    def _on_application_state(self, state: Qt.ApplicationState) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            self._reclaim_timer.start()  # lost focus: take it back

    def fit_screen(self) -> None:
        """Fill the screen even where no window manager does it (a bare virtual display). With two screens
        the shell is on the main one, whichever that is now."""
        screen = QApplication.primaryScreen() or self.screen()
        if screen is not None and self.geometry() != screen.geometry():
            self.setGeometry(screen.geometry())

    # --- a second screen with room of its own ------------------------------------------------------

    def _screen_added(self, screen) -> None:
        screen.geometryChanged.connect(self._screen_changed)
        self._screen_changed()

    def _other_screen(self) -> QRect | None:
        """Where the second screen is, if it is beside the main one and not showing the same picture."""
        main = QGuiApplication.primaryScreen()
        if main is None:
            return None
        for screen in QGuiApplication.screens():
            if screen is not main and not screen.geometry().intersects(main.geometry()):
                return screen.geometry()
        return None

    def _sync_second_screen(self) -> None:
        """Put the sheet for app windows on the second screen while it has room of its own, and take it away
        (its windows coming back to the main screen) when it has not."""
        where = self._other_screen()
        if where is None:
            if self.second_stage is not None:
                self.windows.set_second(None)
                self.second_stage.leaving = True
                self.second_stage.close()
                self.second_stage.deleteLater()
                self.second_stage = None
            return
        if self.second_stage is None:
            self.second_stage = SecondStage(self._lang(), clock=self.lock_screen.clock_text)
            self.second_stage.set_state(self.stage.presence.state)
            self.windows.set_second(self.second_stage.layer)
        self.second_stage.place(where)
        self._cover_second_screen()

    def _cover_second_screen(self) -> None:
        if self.second_stage is not None:
            self.second_stage.set_covered(self.lock_screen.is_locked() or self.repair_screen.is_up())

    def _screen_size(self) -> tuple[int, int] | None:
        screen = QGuiApplication.primaryScreen()
        return (screen.geometry().width(), screen.geometry().height()) if screen is not None else None

    def _screen_changed(self, *_args) -> None:
        """The screen is a different size, or a different screen: fill it as it is now."""
        if self.isVisible():
            self.fit_screen()
        self._sync_second_screen()
        self.bridge.announce()      # Settings shows the size the screen has

    def _reclaim(self) -> None:
        self.showFullScreen()
        self.fit_screen()
        self.raise_()
        self.activateWindow()

    # --- development only (--dev) -----------------------------------------

    def _install_dev_shortcuts(self) -> None:
        for key, state in zip("12345", BluState):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda s=state: self.set_state(s))
        quit_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Q"), self)
        quit_shortcut.activated.connect(self.leave)
        # Until the agent runtime exists: hand the Browser to a stand-in Blu, to see the mode.
        agent_shortcut = QShortcut(QKeySequence("Ctrl+Shift+A"), self)
        agent_shortcut.activated.connect(self._demo_agent)

    def _demo_agent(self) -> None:
        self.launch(BROWSER_SCREEN)
        if self.browser_surface.agent_begin("Looking something up").get("ok"):
            self.set_state(BluState.WORKING)
            self.browser_surface.agent_navigate(HOME_URL)
