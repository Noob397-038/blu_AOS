"""The shell-to-web bridge: what web screens can ask of the shell and be told by it.

Exposed to every screen as `bluaos` through QWebChannel. Everything crosses as JSON text
or plain scalars, so the web side needs nothing but JSON.parse. The class holds no UI,
which keeps it testable without a web view.
"""

import json
from functools import cache
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal, pyqtSlot

from bluaos import i18n, icons, regions, reserved, settings, sysinfo
from bluaos.controls import CONTROLS, SIGN_IN_ADDRESS
from bluaos.display import can_restart
from bluaos.preferences import ACCENT_PRESETS, Preferences
from bluaos.timekeeper import TimeKeeper


HEARD_MS = 50                            # Settings › Sound's levels: twenty readings a second


class SettingsBridge(QObject):
    stateChanged = pyqtSignal(str)       # JSON of state(), whenever any of it changes
    sectionRequested = pyqtSignal(str)   # show this section (asked for from outside: quick settings' arrows)
    restartRequested = pyqtSignal()      # stop the shell, to be started again (a new scale is only taken at the start)
    signInRequested = pyqtSignal(str)    # open this address in the Browser: the page a network wants signing in to
    updatesChanged = pyqtSignal(str)     # JSON of the update service's state (its progress: not the whole page's)
    updateRestartRequested = pyqtSignal()    # restart into an update waiting for the next start (asked first)
    soundHeard = pyqtSignal(str)         # JSON of what is heard (Settings › Sound's levels), 10 a second while they show

    def __init__(self, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None,
                 controls=None, display=None, keyboard=None, updates=None):
        super().__init__(parent)
        self._keeper = keeper
        self._preferences = preferences
        self._controls = controls        # bluaos.controls.ControlsService: Wi-Fi, Bluetooth, sound and the rest
        self._display = display          # bluaos.display.DisplayService: the screen's size
        self._keyboard = keyboard        # bluaos.keyboard.KeyboardService: the keyboard's layouts
        self._updates = updates          # bluaos.updates.UpdateService: Settings > Updates
        self._section = ""               # the section to open at, until the screen has taken it
        self._music = None               # bluaos.music.MusicService: what the computer and its microphone are heard at
        self._frames = None              # () -> dict: how the nucleus is drawn here (bluaos.shell.nucleus.frames_shown)
        self._heard = ""
        self._hearing = QTimer(self)
        self._hearing.setInterval(HEARD_MS)
        self._hearing.timeout.connect(self._tell_heard)
        if updates is not None:
            updates.changed.connect(lambda: self.updatesChanged.emit(self.updates()))
        keeper.changed.connect(self._announce)
        preferences.language_changed.connect(self._announce)
        preferences.accent_changed.connect(self._announce)
        preferences.motion_changed.connect(self._announce)
        if controls is not None:
            controls.subscribe(self._announce)
        if keyboard is not None:
            keyboard.subscribe(self._announce)

    def state_dict(self) -> dict:
        language = self._preferences.language
        return {
            "language": language,
            "languages": [{"id": code, "name": name} for code, name in i18n.LANGUAGES.items()],
            "timezone": self._keeper.tz_id,
            "accent": self._preferences.accent,
            "accents": list(ACCENT_PRESETS),
            "reduced_motion": self._preferences.reduced_motion,
            "connectivity": self._controls.details() if self._controls is not None else None,
            "tones": {control: icons.tone(control) for control in CONTROLS},   # each control is lit in its icon's colour
            "display": self._display.snapshot() if self._display is not None else None,
            "keyboard": self._keyboard.snapshot() if self._keyboard is not None else None,
            "reserved": reserved.state(),       # the area Blu AOS lives in: shown, never changed
            "strings": i18n.catalog("settings.", language),
        }

    def _announce(self, *_args) -> None:
        self.stateChanged.emit(json.dumps(self.state_dict()))

    def announce(self) -> None:
        """Something the screen shows changed outside it (the screen's size, a network that dropped)."""
        self._announce()

    def request_section(self, section: str) -> None:
        """Ask the Settings screen to show `section`, now if it is open or when it next opens."""
        self._section = section
        self.sectionRequested.emit(section)

    @pyqtSlot(result=str)
    def state(self) -> str:
        return json.dumps(self.state_dict())

    @pyqtSlot(result=str)
    def takeSection(self) -> str:
        """The section the screen was asked to open at, once."""
        section, self._section = self._section, ""
        return section

    @pyqtSlot(result=str)
    def zones(self) -> str:
        return json.dumps([{"id": z.tz_id, "label": regions.zone_label(z)} for z in regions.zones()])

    @pyqtSlot(result=str)
    def about(self) -> str:
        return json.dumps(sysinfo.about())

    # --- Settings > Updates (bluaos/updates.py) ---------------------------------------------------------------

    @pyqtSlot(result=str)
    def credits(self) -> str:
        """Settings › About's credits: whose Blu AOS is, and who made it (bluaos/credits.py)."""
        from bluaos import credits
        return json.dumps(credits.snapshot())

    @pyqtSlot(result=str)
    def updates(self) -> str:
        return json.dumps(self._updates.state() if self._updates is not None else {"version": "", "machine": False})

    def _update_call(self, call) -> str:
        if self._updates is None:
            return json.dumps({"ok": False, "error": "failed"})
        return json.dumps(call(self._updates))

    # --- Settings › Sound's levels: what is heard, live --------------------------------------------------------

    def hear_with(self, music) -> None:
        self._music = music

    def count_frames_with(self, frames) -> None:
        """Where Settings › Sound reads how many frames a second the nucleus is drawn at."""
        self._frames = frames

    @pyqtSlot(result=str)
    def heard(self) -> str:
        found = self._music.heard() if self._music is not None else {"listening": False, "levels": {}}
        if self._frames is not None:
            found = {**found, "nucleus": {**found.get("nucleus", {}), **self._frames()}}
        return json.dumps(found)

    @pyqtSlot(bool)
    def watchSound(self, on: bool) -> None:
        """The levels show (or not): hear the computer and its microphone for them, and say what is heard."""
        if self._music is None:
            return
        self._music.listen(bool(on), "settings")
        if on:
            self._heard = ""
            self._hearing.start()
            self._tell_heard()
        else:
            self._hearing.stop()

    def _tell_heard(self) -> None:
        heard = self.heard()
        if heard != self._heard:
            self._heard = heard
            self.soundHeard.emit(heard)

    @pyqtSlot(bool)
    def watchUpdates(self, on: bool) -> None:
        if self._updates is not None:
            self._updates.watch(on)

    # --- Settings › Apps (docs/contract/CATALOGUE-API.md, "Finding the server"; bluaos/apphost.py) ----------------

    def use_apps(self, host) -> None:
        """The running apps' host, for the grants each app has (and taking one back)."""
        self._app_host = host

    @pyqtSlot(result=str)
    def apps(self) -> str:
        from bluaos import appinstall
        from bluaos.apphost import SERVER_SETTING
        host = getattr(self, "_app_host", None)
        installed = []
        for app_id, entry in appinstall.read_record().items():
            grants = host.grants(app_id) if host is not None else {}
            installed.append({"id": app_id, "name": (entry.get("name") or {}).get(self._preferences.language)
                              or (entry.get("name") or {}).get("en", app_id), "version": entry.get("version", ""),
                              "access": entry.get("access", []), "always": sorted(a for a, v in grants.items() if v == "always")})
        return json.dumps({"server": settings.get(SERVER_SETTING, "") or "", "installed": installed})

    @pyqtSlot(str, result=str)
    def setAppsServer(self, address: str) -> str:
        from bluaos import appcatalogue
        from bluaos.apphost import SERVER_SETTING
        address = (address or "").strip()
        if address:
            try:
                appcatalogue.base_url(address)
            except appcatalogue.CatalogueError as error:
                return json.dumps({"ok": False, "error": error.code})
        settings.put(SERVER_SETTING, address)
        return json.dumps({"ok": True, "server": address})

    @pyqtSlot(result=str)
    def checkAppsServer(self) -> str:
        from bluaos import appcatalogue
        from bluaos.apphost import SERVER_SETTING
        try:
            found = appcatalogue.Catalogue(settings.get(SERVER_SETTING, "") or "").server()
        except appcatalogue.CatalogueError as error:
            return json.dumps({"ok": False, "error": error.code})
        return json.dumps({"ok": True, "name": str(found.get("name", ""))[:80]})

    @pyqtSlot(str, str, result=str)
    def takeBackGrant(self, app_id: str, access: str) -> str:
        host = getattr(self, "_app_host", None)
        if host is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        host.take_back(app_id, access)
        return json.dumps({"ok": True})

    # --- Settings › Accounts (bluaos/accounts.py) -------------------------------------------------------------------

    def use_accounts(self, accounts, told=None) -> None:
        """The accounts service; `told` is called after every change (the shell tells Blu which accounts there are)."""
        self._accounts = accounts
        self._accounts_told = told or (lambda: None)

    def _accounts_call(self, call) -> str:
        if getattr(self, "_accounts", None) is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        result = call(self._accounts)
        if result.get("ok"):
            self._accounts_told()
        return json.dumps(result)

    @pyqtSlot(result=str)
    def accounts(self) -> str:
        if getattr(self, "_accounts", None) is None:
            return json.dumps({"ok": False, "vault": "none", "admin_name": "", "services": []})
        return json.dumps(self._accounts.snapshot())

    @pyqtSlot(str, str, result=str)
    def saveAccount(self, service: str, values: str) -> str:
        try:
            parsed = json.loads(values)
        except ValueError:
            parsed = None
        return self._accounts_call(lambda a: a.save(service, parsed if isinstance(parsed, dict) else {}))

    @pyqtSlot(str, result=str)
    def saveAccountsAdmin(self, name: str) -> str:
        return self._accounts_call(lambda a: a.save_admin(name))

    # --- Settings › Blu's brain (bluaos/brain.py) ------------------------------------------------------------------

    def use_brain(self, brain, told=None) -> None:
        self._brain = brain
        self._brain_told = told or (lambda: None)

    def _brain_call(self, call) -> str:
        if getattr(self, "_brain", None) is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(call(self._brain))

    @pyqtSlot(result=str)
    def brain(self) -> str:
        return self._brain_call(lambda b: b.snapshot())

    @pyqtSlot(str, result=str)
    def saveBrain(self, choices: str) -> str:
        try:
            parsed = json.loads(choices)
        except ValueError:
            parsed = None
        return self._brain_call(lambda b: b.save(parsed))

    @pyqtSlot(str, result=str)
    def setCloudKey(self, key: str) -> str:
        return self._brain_call(lambda b: b.set_key(key))

    @pyqtSlot(result=str)
    def removeCloudKey(self) -> str:
        return self._brain_call(lambda b: b.remove_key())

    @pyqtSlot(result=str)
    def checkCloud(self) -> str:
        return self._brain_call(lambda b: b.check())

    @pyqtSlot(bool, result=str)
    def cloudModels(self, speech: bool) -> str:
        return self._brain_call(lambda b: b.models(speech))

    @pyqtSlot(str, result=str)
    def setMeetingMail(self, mode: str) -> str:
        result = self._brain_call(lambda b: b.set_meeting_mail(mode))
        if json.loads(result).get("ok"):
            self._brain_told()
        return result

    @pyqtSlot(str, result=str)
    def savePeople(self, people: str) -> str:
        try:
            parsed = json.loads(people)
        except ValueError:
            parsed = None
        return self._accounts_call(lambda a: a.save_people(parsed))

    @pyqtSlot(str, result=str)
    def removeAccount(self, service: str) -> str:
        return self._accounts_call(lambda a: a.remove(service))

    @pyqtSlot(result=str)
    def signInGoogle(self) -> str:
        """Google's sign-in in Blu's own Chrome, for the admin to sign Blu in by hand once."""
        if getattr(self, "_accounts", None) is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(self._accounts.sign_in_google())

    @pyqtSlot(result=str)
    def linkWhatsApp(self) -> str:
        """The card with Blu's WhatsApp Web, to scan its QR code with the phone that has Blu's number."""
        if getattr(self, "_accounts", None) is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(self._accounts.link_whatsapp())

    @pyqtSlot(str, result=str)
    def setUpdateServer(self, address: str) -> str:
        return self._update_call(lambda u: u.set_server(address))

    @pyqtSlot(result=str)
    def checkUpdates(self) -> str:
        return self._update_call(lambda u: u.check())

    @pyqtSlot(str, result=str)
    def installUpdate(self, version: str) -> str:
        return self._update_call(lambda u: u.install(version))

    @pyqtSlot(result=str)
    def cancelUpdate(self) -> str:
        return self._update_call(lambda u: u.cancel())

    @pyqtSlot()
    def restartForUpdate(self) -> None:
        if self._updates is not None and self._updates.state().get("ready"):
            self.updateRestartRequested.emit()

    @pyqtSlot(str, result=bool)
    def setTimezone(self, tz_id: str) -> bool:
        if not regions.is_valid(tz_id):
            return False
        self._keeper.set_timezone(tz_id)
        return True

    @pyqtSlot(str, result=bool)
    def setLanguage(self, code: str) -> bool:
        return self._preferences.set_language(code)

    @pyqtSlot(str, result=bool)
    def setAccent(self, colour: str) -> bool:
        return self._preferences.set_accent(colour)

    @pyqtSlot(bool, result=bool)
    def setReducedMotion(self, still: bool) -> bool:
        self._preferences.set_reduced_motion(still)
        return True

    # --- the quick controls, in full ---------------------------------------------------------

    def _controls_result(self, call) -> str:
        if self._controls is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(call(self._controls))

    @pyqtSlot(str, bool, result=str)
    def setControl(self, control_id: str, on: bool) -> str:
        return self._controls_result(lambda c: c.set_on(control_id, on))

    @pyqtSlot(str, float, result=str)
    def setLevel(self, control_id: str, level: float) -> str:
        return self._controls_result(lambda c: c.set_level(control_id, level))

    @pyqtSlot(str, str, result=str)
    def joinNetwork(self, network_id: str, password: str) -> str:
        return self._controls_result(lambda c: c.join(network_id, password))

    @pyqtSlot(str, str, str, result=str)
    def joinNetworkAs(self, network_id: str, username: str, password: str) -> str:
        """Join a network that asks for a username as well as a password."""
        return self._controls_result(lambda c: c.join(network_id, password, username))

    @pyqtSlot(str, str, str, result=str)
    def joinHiddenNetwork(self, name: str, username: str, password: str) -> str:
        """Join a network that does not announce its name; the username and the password are given if it asks for them."""
        return self._controls_result(lambda c: c.join_hidden(name, password, username))

    @pyqtSlot(result=str)
    def openSignIn(self) -> str:
        """Open the page the Wi-Fi network wants signing in to. Only while it does."""
        if self._controls is None or not self._controls.control("wifi").sign_in:
            return json.dumps({"ok": False, "error": "not_needed"})
        self.signInRequested.emit(SIGN_IN_ADDRESS)
        return json.dumps({"ok": True})

    @pyqtSlot(str, result=str)
    def leaveNetwork(self, network_id: str) -> str:
        return self._controls_result(lambda c: c.disconnect(network_id))

    @pyqtSlot(str, bool, result=str)
    def setDevice(self, device_id: str, connected: bool) -> str:
        return self._controls_result(lambda c: c.set_device(device_id, connected))

    @pyqtSlot(str, result=str)
    def chooseOutput(self, output_id: str) -> str:
        return self._controls_result(lambda c: c.choose_output(output_id))

    @pyqtSlot(str, result=str)
    def chooseInput(self, input_id: str) -> str:
        return self._controls_result(lambda c: c.choose_input(input_id))

    @pyqtSlot(bool, result=str)
    def scanDevices(self, on: bool) -> str:
        return self._controls_result(lambda c: c.scan(on))

    @pyqtSlot(str, result=str)
    def pairDevice(self, device_id: str) -> str:
        return self._controls_result(lambda c: c.pair(device_id))

    @pyqtSlot(str, result=str)
    def forgetDevice(self, device_id: str) -> str:
        return self._controls_result(lambda c: c.forget(device_id))

    @pyqtSlot(bool, result=str)
    def setRoaming(self, on: bool) -> str:
        return self._controls_result(lambda c: c.set_roaming(on))

    @pyqtSlot(str, result=str)
    def setResolution(self, size_id: str) -> str:
        """Put the screen at "1600x900". The shell follows the screen, so nothing else is needed here."""
        if self._display is None:
            return json.dumps({"ok": False, "error": "fixed"})
        result = self._display.choose(size_id)
        self._announce()
        return json.dumps(result)

    def _display_result(self, call) -> str:
        if self._display is None:
            return json.dumps({"ok": False, "error": "fixed"})
        result = call(self._display)
        self._announce()
        return json.dumps(result)

    @pyqtSlot(str, result=str)
    def setMainScreen(self, monitor_id: str) -> str:
        """Lay the shell out for this monitor; the other one shows the same picture, or is off."""
        return self._display_result(lambda d: d.choose_main(monitor_id))

    @pyqtSlot(str, result=str)
    def setSecondScreen(self, mode: str) -> str:
        """What the second monitor is for now: one of display.SECOND_MODES."""
        return self._display_result(lambda d: d.set_second(mode))

    @pyqtSlot(str, result=str)
    def setScreenOnConnect(self, choice: str) -> str:
        """What a second screen is for when it is connected: "last" (as it was last used), or one of the modes."""
        return self._display_result(lambda d: d.set_on_connect(choice))

    @pyqtSlot(str, result=str)
    def setExtendSide(self, side: str) -> str:
        """Where an extended second screen stands: "left" or "right" of the main one."""
        return self._display_result(lambda d: d.set_extend_side(side))

    @pyqtSlot(str, result=str)
    def setScale(self, scale_id: str) -> str:
        """How large everything is drawn: "auto", or a factor such as "1.5". Seen the next time the shell starts."""
        return self._display_result(lambda d: d.choose_scale(scale_id))

    @pyqtSlot(result=str)
    def restartShell(self) -> str:
        """Stop the shell so that it starts again with the new scale. Refused where nothing would start it again."""
        if not can_restart():
            return json.dumps({"ok": False, "error": "unavailable"})
        self.restartRequested.emit()
        return json.dumps({"ok": True})

    # --- the keyboard's layouts ----------------------------------------------------------------

    def _keyboard_result(self, call) -> str:
        if self._keyboard is None or not self._keyboard.available():
            return json.dumps({"ok": False, "error": "unavailable"})
        result = call(self._keyboard)
        self._announce()
        return json.dumps(result)

    @pyqtSlot(str, result=str)
    def chooseLayout(self, layout_id: str) -> str:
        """Type in this layout from now on (it has to be one that is switched on)."""
        return self._keyboard_result(lambda k: k.choose(layout_id))

    @pyqtSlot(str, bool, result=str)
    def setLayoutOn(self, layout_id: str, on: bool) -> str:
        """Add a layout to the ones Super+Space goes between, or take it out."""
        return self._keyboard_result(lambda k: k.set_on(layout_id, on))


@cache
def globe_dots() -> list:
    """The land the globe is drawn from: Natural Earth's outline as [latitude, longitude] dots (bluaos/data/globe/)."""
    return json.loads((Path(__file__).resolve().parent / "data" / "globe" / "land-dots.json").read_text())["dots"]


class _AppBridge(QObject):
    """Shared shape of the app bridges: JSON in and out, and the user's language and timezone
    (which decide how a screen words and dates things) pushed whenever they change."""

    stateChanged = pyqtSignal(str)

    def __init__(self, keeper: TimeKeeper, preferences: Preferences, prefix: str, parent: QObject | None = None):
        super().__init__(parent)
        self._keeper = keeper
        self._preferences = preferences
        self._prefix = prefix
        keeper.changed.connect(self._announce)
        preferences.language_changed.connect(self._announce)

    def _base_state(self) -> dict:
        language = self._preferences.language
        return {"language": language, "timezone": self._keeper.tz_id,
                "strings": i18n.catalog(self._prefix, language)}

    def state_dict(self) -> dict:
        return self._base_state()

    def _announce(self, *_args) -> None:
        self.stateChanged.emit(json.dumps(self.state_dict()))

    @pyqtSlot(result=str)
    def state(self) -> str:
        return json.dumps(self.state_dict())


class AreaBridge(_AppBridge):
    """For the pages of Blu's areas that are to be connected later (Organization, the Voice Assistant): their words."""

    def __init__(self, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "area.", parent)


class TalkBridge(_AppBridge):
    """Talking to Blu (the dashboard's talk panel, and the Voice Assistant): the conversation, Blu's "what next", the
    approvals waiting; a message to send; push-to-talk held and let go (bluaos/talk.py)."""

    def __init__(self, talk, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None,
                 hold=None, open_approvals=None):
        super().__init__(keeper, preferences, "talk.", parent)
        self._talk = talk
        self._hold = hold or (lambda down, line_id="": talk.hold() if down else talk.let_go(line_id))
        self._open_approvals = open_approvals or (lambda: None)
        talk.changed.connect(self._announce)

    def state_dict(self) -> dict:
        return {**self._base_state(), **self._talk.snapshot()}

    @pyqtSlot(str, result=str)
    def send(self, text: str) -> str:
        return json.dumps(self._talk.send(text))

    @pyqtSlot(str, result=str)
    def tick(self, item_id: str) -> str:
        """One of Upcoming done."""
        return json.dumps(self._talk.tick(item_id))

    @pyqtSlot(str, str, result=str)
    def reply(self, text: str, line_id: str) -> str:
        """A message replying to one line of the chat (WhatsApp-style: Siam, 8 Nov)."""
        return json.dumps(self._talk.send(text, line_id))

    @pyqtSlot(bool, result=str)
    def hold(self, down: bool) -> str:
        return json.dumps(self._hold(bool(down)))

    @pyqtSlot(bool, str, result=str)
    def holdReplying(self, down: bool, line_id: str) -> str:
        return json.dumps(self._hold(bool(down), line_id))

    @pyqtSlot()
    def openApprovals(self) -> None:
        self._open_approvals()


class RndBridge(_AppBridge):
    """R&D: the approval cards Blu sends (`approvals`), and the owner's decision on each, sent back as `decision`.
    Blu keeps each decision in its Audit; the shell keeps only that it sent it, until Blu's list changes."""

    def __init__(self, talk, link, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "rnd.", parent)
        self._talk = talk                 # bluaos.talk.TalkService: it keeps the cards
        self._link = link
        self._sent: dict[str, str] = {}
        talk.changed.connect(self._announce)

    def state_dict(self) -> dict:
        ids = {card.get("id") for card in self._talk.cards}
        self._sent = {key: value for key, value in self._sent.items() if key in ids}
        return {**self._base_state(), "up": self._link.up, "cards": self._talk.cards, "sent": self._sent}

    @pyqtSlot(str, str, str, result=str)
    def decide(self, card_id: str, decision: str, note: str) -> str:
        if decision not in ("approve", "reject", "changes") or not any(c.get("id") == card_id for c in self._talk.cards):
            return json.dumps({"ok": False, "error": "unknown"})
        if not self._link.send({"type": "decision", "id": card_id, "decision": decision, "note": (note or "")[:1000]}):
            return json.dumps({"ok": False, "error": "blu_down"})
        self._sent[card_id] = decision
        self._announce()
        return json.dumps({"ok": True})


class SecurityBridge(_AppBridge):
    """Security: Blu's circuit breakers, which only watch for now (bluaos/breakers.py reads what Blu's gate writes)."""

    def __init__(self, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None, reader=None):
        super().__init__(keeper, preferences, "security.", parent)
        from bluaos import breakers
        self._read = reader or breakers.read

    @pyqtSlot(result=str)
    def circuits(self) -> str:
        return json.dumps(self._read())

    vaultAsked = pyqtSignal()            # "Blu's vault": set it up, or unlock it (a card on the screen, never a page)

    @pyqtSlot()
    def openVault(self) -> None:
        self.vaultAsked.emit()


class MailBridge(_AppBridge):
    """Blu's mail (bluaos/mailbox.py): connected or not and why, every mail Blu sent (to whom, when, why, sent or not),
    and the mails waiting for their time, each of which the admin may cancel. Settings › Accounts connects it."""

    accountsAsked = pyqtSignal()

    def __init__(self, mail, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "mail.", parent)
        self._mail = mail
        mail.changed.connect(self._announce)

    def state_dict(self) -> dict:
        return {**self._base_state(), **self._mail.status}

    @pyqtSlot(str, result=str)
    def cancel(self, ref: str) -> str:
        return json.dumps(self._mail.cancel(ref))

    @pyqtSlot()
    def refresh(self) -> None:
        self._mail.read()

    @pyqtSlot()
    def openAccounts(self) -> None:
        self.accountsAsked.emit()


class MeetBridge(_AppBridge):
    """Blu Meet: the meetings kept in Home's Meetings, what Blu says of each, its notes; playing a recording, and
    deleting one (the owner's to do: Blu is told)."""

    def __init__(self, meeting, player, link, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "meet.", parent)
        self._meeting = meeting           # bluaos.meeting.MeetingService
        self._player = player             # bluaos.bluplayer.BluPlayer
        self._link = link

    @pyqtSlot(result=str)
    def meetings(self) -> str:
        return json.dumps(self._meeting.meetings())

    @pyqtSlot(str, result=str)
    def play(self, meeting_id: str) -> str:
        row = next((r for r in self._meeting.meetings() if r["id"] == meeting_id), None)
        if row is None or not row.get("audio"):
            return json.dumps({"ok": False, "error": "unknown"})
        self._player.stop()
        return json.dumps(self._player.play(row["audio"]))

    @pyqtSlot()
    def stopPlaying(self) -> None:
        self._player.stop()

    @pyqtSlot(str, result=str)
    def remove(self, meeting_id: str) -> str:
        result = self._meeting.delete(meeting_id)
        if result.get("ok"):
            self._link.send({"type": "delete-recording", "id": meeting_id})
        return json.dumps(result)


class PerformanceBridge(_AppBridge):
    """Performance: the machine's own readings, the last two minutes of each, as the home screen's meters have them."""

    def __init__(self, readings, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "performance.", parent)
        self._readings = readings        # () -> dict: what the shell has sampled (ShellWindow.performance())
        preferences.motion_changed.connect(self._announce)

    def state_dict(self) -> dict:
        state = self._base_state()
        state["strings"].update({f"home.{k}": v for k, v in i18n.catalog("home.", state["language"]).items()})
        state["reduced_motion"] = self._preferences.reduced_motion
        return state

    @pyqtSlot(result=str)
    def readings(self) -> str:
        return json.dumps(self._readings())

    @pyqtSlot(result=str)
    def globe(self) -> str:
        """The land the globe is drawn from: [latitude, longitude] dots, as the home screen's globe has them."""
        return json.dumps(globe_dots())


class FilesBridge(_AppBridge):
    """What the Files screen may ask. The service behind it decides what is allowed. There is
    nothing here that formats, partitions or mounts: Files has no such thing to ask for."""

    def __init__(self, service, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "files.", parent)
        self._service = service

    def state_dict(self) -> dict:
        return {**self._base_state(), **self._service.meta()}

    @pyqtSlot(result=str)
    def storage(self) -> str:
        """The drives and the places, as they are now (a drive may have been plugged in or pulled out)."""
        return json.dumps(self._service.meta())

    @pyqtSlot(str, str, result=str)
    def list(self, place: str, path: str) -> str:
        return json.dumps(self._service.list(place, path))

    @pyqtSlot(str, result=str)
    def preview(self, file_id: str) -> str:
        return json.dumps(self._service.preview(file_id))

    @pyqtSlot(str, result=str)
    def download(self, file_id: str) -> str:
        return json.dumps(self._service.download(file_id))

    @pyqtSlot(str, str, result=str)
    def rename(self, file_id: str, new_name: str) -> str:
        return json.dumps(self._service.rename(file_id, new_name))

    @pyqtSlot(str, bool, result=str)
    def remove(self, file_id: str, confirm: bool) -> str:
        return json.dumps(self._service.delete(file_id, confirm))

    @pyqtSlot(str, result=str)
    def restore(self, file_id: str) -> str:
        return json.dumps(self._service.restore(file_id))

    @pyqtSlot(bool, result=str)
    def emptyBin(self, confirm: bool) -> str:
        return json.dumps(self._service.empty_bin(confirm))


class MusicBridge(_AppBridge):
    """Music: the person's own music and what is playing (bluaos/music.py). The service is the shell's, so what plays
    goes on when the screen goes; this only asks it, and says what it says."""

    def __init__(self, service, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "music.", parent)
        self._service = service
        service.changed.connect(self._announce)

    def state_dict(self) -> dict:
        return {**self._base_state(), "music": self._service.state()}

    @pyqtSlot(str, str, result=str)
    def list(self, root: str, path: str) -> str:
        return json.dumps(self._service.library.list(root, path))

    @pyqtSlot(str, result=str)
    def play(self, track_id: str) -> str:
        return json.dumps(self._service.play_track(track_id))

    @pyqtSlot(str, str, bool, result=str)
    def playFolder(self, root: str, path: str, shuffle: bool) -> str:
        return json.dumps(self._service.play_folder(root, path, shuffle))

    @pyqtSlot(result=str)
    def toggle(self) -> str:
        return json.dumps(self._service.toggle())

    @pyqtSlot(result=str)
    def next(self) -> str:
        return json.dumps(self._service.next())

    @pyqtSlot(result=str)
    def previous(self) -> str:
        return json.dumps(self._service.previous())

    @pyqtSlot(float, result=str)
    def seek(self, seconds: float) -> str:
        return json.dumps(self._service.seek(seconds))

    @pyqtSlot(float, result=str)
    def setVolume(self, value: float) -> str:
        return json.dumps(self._service.set_volume(value))

    @pyqtSlot(bool, result=str)
    def setShuffle(self, on: bool) -> str:
        return json.dumps(self._service.set_shuffle(on))

    @pyqtSlot(str, result=str)
    def setRepeat(self, mode: str) -> str:
        return json.dumps(self._service.set_repeat(mode))


class TasksBridge(_AppBridge):
    def __init__(self, service, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "tasks.", parent)
        self._service = service

    @pyqtSlot(result=str)
    def snapshot(self) -> str:
        return json.dumps(self._service.snapshot())

    @pyqtSlot(str, result=str)
    def stop(self, task_id: str) -> str:
        return json.dumps(self._service.stop(task_id))

    @pyqtSlot(str, result=str)
    def restart(self, task_id: str) -> str:
        return json.dumps(self._service.restart(task_id))

    @pyqtSlot(str, result=str)
    def enable(self, job_id: str) -> str:
        return json.dumps(self._service.enable(job_id))

    @pyqtSlot(str, result=str)
    def disable(self, job_id: str) -> str:
        return json.dumps(self._service.disable(job_id))


class ControlBridge(_AppBridge):
    """System Info: the machine's state and the changes that can be made to it. `facts` is what the machine is
    (bluaos.hardware, and its screen), `live` what it is doing now (ShellWindow.performance()): both read only."""

    def __init__(self, service, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None,
                 facts=None, live=None, parts=None):
        super().__init__(keeper, preferences, "control.", parent)
        self._service = service
        self._facts = facts or dict
        self._live = live or dict
        if parts is None:
            from bluaos import parts as machine_parts
            parts = machine_parts.snapshot
        self._parts = parts

    @pyqtSlot(result=str)
    def hardware(self) -> str:
        return json.dumps(self._facts())

    @pyqtSlot(result=str)
    def live(self) -> str:
        return json.dumps(self._live())

    @pyqtSlot(result=str)
    def parts(self) -> str:
        """Every part of the machine and its driver (bluaos.parts), for the Parts tab."""
        try:
            return json.dumps(self._parts())
        except Exception:                       # a /sys it cannot read is no reason to break the screen
            return json.dumps({"parts": [], "counts": {}, "secure_boot": None})

    def _json(self, value) -> str:
        return json.dumps(value)

    @pyqtSlot(result=str)
    def snapshot(self) -> str:
        return self._json(self._service.snapshot())

    @pyqtSlot(str, bool, result=str)
    def setAgentEnabled(self, agent_id: str, enabled: bool) -> str:
        return self._json(self._service.set_agent_enabled(agent_id, enabled))

    @pyqtSlot(str, bool, result=str)
    def setDepartmentEnabled(self, name: str, enabled: bool) -> str:
        return self._json(self._service.set_department_enabled(name, enabled))

    @pyqtSlot(str, bool, result=str)
    def setJobEnabled(self, job_id: str, enabled: bool) -> str:
        return self._json(self._service.set_job_enabled(job_id, enabled))

    @pyqtSlot(str, result=str)
    def connect(self, connection_id: str) -> str:
        return self._json(self._service.connect(connection_id))

    @pyqtSlot(str, result=str)
    def revoke(self, connection_id: str) -> str:
        return self._json(self._service.revoke(connection_id))

    @pyqtSlot(result=str)
    def runBackup(self) -> str:
        return self._json(self._service.run_backup())

    @pyqtSlot(str, bool, result=str)
    def restoreBackup(self, backup_id: str, confirm: bool) -> str:
        return self._json(self._service.restore_backup(backup_id, confirm))

    @pyqtSlot(str, result=str)
    def applyUpdate(self, update_id: str) -> str:
        return self._json(self._service.apply_update(update_id))

    @pyqtSlot(str, result=str)
    def rollbackUpdate(self, update_id: str) -> str:
        return self._json(self._service.rollback_update(update_id))

    @pyqtSlot(str, result=str)
    def restore(self, audit_id: str) -> str:
        return self._json(self._service.restore(audit_id))


class LibraryBridge(_AppBridge):
    """App Library: browse, install, update and remove. The service decides what is allowed."""

    def __init__(self, service, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "library.", parent)
        self._service = service
        self._open = None

    def use_open(self, open_app) -> None:
        """(app id) -> {"ok"}: an installed app started in its sandbox (bluaos/apphost.py)."""
        self._open = open_app

    @pyqtSlot(str, result=str)
    def open(self, package_id: str) -> str:
        if self._open is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(self._open(package_id))

    @pyqtSlot(result=str)
    def snapshot(self) -> str:
        return json.dumps(self._service.snapshot())

    @pyqtSlot(str, bool, result=str)
    def install(self, package_id: str, confirm_price: bool) -> str:
        return json.dumps(self._service.install(package_id, confirm_price))

    @pyqtSlot(str, result=str)
    def update(self, package_id: str) -> str:
        return json.dumps(self._service.update(package_id))

    @pyqtSlot(result=str)
    def updateAll(self) -> str:
        return json.dumps(self._service.update_all())

    @pyqtSlot(str, result=str)
    def remove(self, package_id: str) -> str:
        return json.dumps(self._service.remove(package_id))

    @pyqtSlot(str, result=str)
    def rollback(self, package_id: str) -> str:
        return json.dumps(self._service.rollback(package_id))

    @pyqtSlot(result=str)
    def rollbackAll(self) -> str:
        return json.dumps(self._service.rollback_all())


class SetupBridge(_AppBridge):
    """The first-boot wizard. Language and region are the user's own preferences, so they are
    applied here (to Preferences and the TimeKeeper), not by the setup service."""

    completed = pyqtSignal()   # setup has been finished and its flag written

    def __init__(self, service, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "setup.", parent)
        self._service = service
        self._accounts = None
        self._accounts_told = lambda: None

    def state_dict(self) -> dict:
        state = {**self._base_state(),
                 "languages": [{"id": code, "name": name} for code, name in i18n.LANGUAGES.items()]}
        # The Accounts step's words are Settings › Accounts' own (screens/_shared/accounts.js).
        state["strings"].update({f"accounts.{k}": v for k, v in
                                 i18n.catalog("settings.accounts.", self._preferences.language).items()})
        return state

    # --- the Accounts step (bluaos/accounts.py), and Blu's vault set up from it ----------------------------------

    def use_accounts(self, accounts, told=None) -> None:
        self._accounts = accounts
        self._accounts_told = told or (lambda: None)

    def _accounts_call(self, call) -> str:
        if self._accounts is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        result = call(self._accounts)
        if result.get("ok"):
            self._accounts_told()
        return json.dumps(result)

    @pyqtSlot(result=str)
    def accounts(self) -> str:
        if self._accounts is None:
            return json.dumps({"ok": False, "vault": "none", "admin_name": "", "services": []})
        return json.dumps(self._accounts.snapshot())

    @pyqtSlot(str, str, result=str)
    def saveAccount(self, service: str, values: str) -> str:
        try:
            parsed = json.loads(values)
        except ValueError:
            parsed = None
        return self._accounts_call(lambda a: a.save(service, parsed if isinstance(parsed, dict) else {}))

    @pyqtSlot(str, result=str)
    def saveAccountsAdmin(self, name: str) -> str:
        return self._accounts_call(lambda a: a.save_admin(name))

    @pyqtSlot(str, result=str)
    def savePeople(self, people: str) -> str:
        try:
            parsed = json.loads(people)
        except ValueError:
            parsed = None
        return self._accounts_call(lambda a: a.save_people(parsed))

    @pyqtSlot(str, result=str)
    def removeAccount(self, service: str) -> str:
        return self._accounts_call(lambda a: a.remove(service))

    @pyqtSlot(result=str)
    def signInGoogle(self) -> str:
        """Google's sign-in in Blu's own Chrome, for the admin to sign Blu in by hand once."""
        if getattr(self, "_accounts", None) is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(self._accounts.sign_in_google())

    @pyqtSlot(result=str)
    def linkWhatsApp(self) -> str:
        """The card with Blu's WhatsApp Web, to scan its QR code with the phone that has Blu's number."""
        if getattr(self, "_accounts", None) is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(self._accounts.link_whatsapp())

    @pyqtSlot(str, str, result=str)
    def setUpVault(self, passphrase: str, confirm: str) -> str:
        """Blu's vault set up from the Accounts step: its own passphrase (not the device password), asked twice."""
        if self._accounts is None:
            return json.dumps({"ok": False, "error": "unavailable"})
        return json.dumps(self._accounts.set_up_vault(passphrase, confirm))

    def _json(self, result: dict) -> str:
        return json.dumps(result)

    @pyqtSlot(result=str)
    def snapshot(self) -> str:
        return self._json(self._service.snapshot())

    @pyqtSlot(result=str)
    def zones(self) -> str:
        return json.dumps([{"id": z.tz_id, "label": regions.zone_label(z)} for z in regions.zones()])

    @pyqtSlot(str, str, result=str)
    def setRegion(self, language: str, tz_id: str) -> str:
        # Both are checked before either is applied: a bad value changes nothing.
        if not i18n.is_language(language):
            return self._json({"ok": False, "error": "invalid_language"})
        if not regions.is_valid(tz_id):
            return self._json({"ok": False, "error": "invalid_timezone"})
        self._preferences.set_language(language)
        self._keeper.set_timezone(tz_id)
        return self._json(self._service.confirm("language"))

    @pyqtSlot(result=str)
    def next(self) -> str:
        return self._json(self._service.next())

    @pyqtSlot(result=str)
    def back(self) -> str:
        return self._json(self._service.back())

    @pyqtSlot(str, result=str)
    def confirm(self, step: str) -> str:
        return self._json(self._service.confirm(step))

    @pyqtSlot(str, str, result=str)
    def joinNetwork(self, network_id: str, password: str) -> str:
        return self._json(self._service.join_network(network_id, password))

    @pyqtSlot(result=str)
    def continueOffline(self) -> str:
        return self._json(self._service.continue_offline())

    @pyqtSlot(str, result=str)
    def activate(self, key: str) -> str:
        return self._json(self._service.activate(key))

    @pyqtSlot(result=str)
    def skipActivation(self) -> str:
        return self._json(self._service.skip_activation())

    @pyqtSlot(str, str, result=str)
    def setCompany(self, name: str, logo_data_url: str) -> str:
        return self._json(self._service.set_company(name, logo_data_url))

    @pyqtSlot(str, str, str, result=str)
    def createOwner(self, name: str, passphrase: str, confirm: str) -> str:
        return self._json(self._service.create_owner(name, passphrase, confirm))

    @pyqtSlot(int, result=str)
    def recordPhrase(self, index: int) -> str:
        return self._json(self._service.record_phrase(index))

    @pyqtSlot(result=str)
    def restartVoice(self) -> str:
        return self._json(self._service.restart_voice())

    @pyqtSlot(result=str)
    def skipVoice(self) -> str:
        return self._json(self._service.skip_voice())

    @pyqtSlot(str, result=str)
    def chooseModel(self, preset_id: str) -> str:
        return self._json(self._service.choose_model(preset_id))

    @pyqtSlot(str, result=str)
    def connect(self, connection_id: str) -> str:
        return self._json(self._service.connect(connection_id))

    @pyqtSlot(str, result=str)
    def chooseBackup(self, destination_id: str) -> str:
        return self._json(self._service.choose_backup(destination_id))

    @pyqtSlot(result=str)
    def finish(self) -> str:
        result = self._service.finish()
        if result.get("ok"):
            self.completed.emit()
        return self._json(result)


class BrowserBridge(_AppBridge):
    """What the Browser's chrome (tabs, address bar, prompts) may ask. Page content has no bridge.

    There is deliberately no slot that returns a saved password: logins go in, and only
    `BrowserService.fill_login` ever takes one out, into the page it belongs to."""

    def __init__(self, service, surface, keeper: TimeKeeper, preferences: Preferences, parent: QObject | None = None):
        super().__init__(keeper, preferences, "browser.", parent)
        self._service = service
        self._surface = surface
        surface.changed.connect(self._announce)

    def state_dict(self) -> dict:
        # Asked while the Browser is not running (every app's bridge says when the language or the timezone changes):
        # it says so, and opens nothing. A tab is opened only for its screen.
        surface = self._surface.state() if self._surface.in_use() else self._surface.at_rest()
        return {**self._base_state(), **surface}

    @staticmethod
    def _json(value) -> str:
        return json.dumps(value)

    # --- the chrome, and where the page goes -----------------------------------

    @pyqtSlot(int)
    def setChromeHeight(self, height: int) -> None:
        self._surface.set_chrome_height(height)

    meetingAsked = pyqtSignal(str)       # "Join with Blu" on a meeting's page: the shell starts an online meeting

    @pyqtSlot(str)
    def joinMeeting(self, url: str) -> None:
        from bluaos.meetpage import is_meeting_link
        if is_meeting_link(url):
            self.meetingAsked.emit(url)

    # --- tabs and navigation ---------------------------------------------------

    @pyqtSlot(str, result=str)
    def newTab(self, text: str) -> str:
        return self._json(self._surface.new_tab(text))

    @pyqtSlot(str, result=str)
    def closeTab(self, tab_id: str) -> str:
        return self._json(self._surface.close_tab(tab_id))

    @pyqtSlot(str, result=str)
    def activate(self, tab_id: str) -> str:
        return self._json(self._surface.activate(tab_id))

    @pyqtSlot(str, result=str)
    def open(self, text: str) -> str:
        return self._json(self._surface.navigate(text))

    @pyqtSlot(result=str)
    def back(self) -> str:
        return self._json(self._surface.back())

    @pyqtSlot(result=str)
    def forward(self) -> str:
        return self._json(self._surface.forward())

    @pyqtSlot(result=str)
    def reload(self) -> str:
        return self._json(self._surface.reload())

    @pyqtSlot(result=str)
    def stop(self) -> str:
        return self._json(self._surface.stop())

    @pyqtSlot(result=str)
    def home(self) -> str:
        return self._json(self._surface.home())

    @pyqtSlot(result=str)
    def dismissNotice(self) -> str:
        return self._json(self._surface.dismiss_notice())

    # --- private window ---------------------------------------------------------

    @pyqtSlot(result=str)
    def openPrivate(self) -> str:
        return self._json(self._surface.open_private())

    @pyqtSlot(result=str)
    def closePrivate(self) -> str:
        return self._json(self._surface.close_private())

    # --- bookmarks, history, downloads -----------------------------------------------

    @pyqtSlot(result=str)
    def library(self) -> str:
        return self._json({
            "bookmarks": self._service.bookmarks(),
            "history": self._service.history(),
            "permissions": self._service.site_permissions(),
            "logins": self._service.logins(),
        })

    @pyqtSlot(str, result=str)
    def searchHistory(self, query: str) -> str:
        return self._json(self._service.history(query))

    @pyqtSlot(str, str, result=str)
    def addBookmark(self, url: str, title: str) -> str:
        self._surface.user_acted()
        result = self._service.add_bookmark(url, title)
        self._announce()
        return self._json(result)

    @pyqtSlot(str, result=str)
    def removeBookmark(self, bookmark_id: str) -> str:
        self._surface.user_acted()
        result = self._service.remove_bookmark(bookmark_id)
        self._announce()
        return self._json(result)

    @pyqtSlot(str, result=str)
    def removeHistory(self, entry_id: str) -> str:
        return self._json(self._service.remove_history(entry_id))

    # --- permissions -----------------------------------------------------------------

    @pyqtSlot(str, bool, bool, result=str)
    def answerPermission(self, prompt_id: str, allow: bool, remember: bool) -> str:
        return self._json(self._surface.answer_permission(prompt_id, allow, remember))

    @pyqtSlot(str, str, result=str)
    def resetPermission(self, origin: str, feature: str) -> str:
        return self._json(self._service.reset_permission(origin, feature))

    # --- saved logins (write-only) -------------------------------------------------------

    @pyqtSlot(str, str, str, result=str)
    def saveLogin(self, url: str, username: str, password: str) -> str:
        self._surface.user_acted()
        return self._json(self._service.save_login(url, username, password))

    @pyqtSlot(str, str, result=str)
    def forgetLogin(self, origin: str, username: str) -> str:
        return self._json(self._service.forget_login(origin, username))

    # --- clearing -----------------------------------------------------------------------

    @pyqtSlot(str, result=str)
    def clearData(self, kinds_json: str) -> str:
        try:
            kinds = json.loads(kinds_json)
        except ValueError:
            kinds = None
        return self._json(self._surface.clear(kinds))

    # --- Blu driving ----------------------------------------------------------------------

    @pyqtSlot(result=str)
    def takeOver(self) -> str:
        return self._json(self._surface.take_over())
