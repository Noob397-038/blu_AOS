"""The quick controls: Wi-Fi, the wired network, Bluetooth, sound, the microphone, airplane mode,
brightness and cellular.

`ControlsService` holds the rules, over a `ControlsSource` that is the machine itself (the radios,
the mixer, the backlight, the modem). The status area, the quick-settings panel and the Settings
app all go through the one service, so they cannot disagree.

Each control is on or off, and three of them (sound, the microphone and brightness) also have a
level. What "on" means, control by control:

    wifi        the radio is on            (shown in the status area once it is connected)
    wired       a cable is in and the network is up (nothing switches it: a cable connects by itself)
    bluetooth   the radio is on
    sound       not muted
    microphone  may be heard: the person's switch (bluaos/microphone.py), off until they turn it on and kept;
                the machine's input is muted while it is off
    airplane    every radio is off
    brightness  not dimmed
    cellular    the modem is on

The status area shows a control's icon while it is on and has something to say, the way a phone
does; a control the machine does not have (no modem) never appears there. The microphone has a
button of its own in the top bar, lit and marked while it is on (it is never on unseen); the status
area speaks of it only when the machine has none at all (`missing`), so that nobody talks to a
machine that cannot hear.

A control can also be there and not be the shell's to change (`can_change`): Wi-Fi that something
other than NetworkManager runs. It is shown as it is, and asking to switch it is refused.
"""

from dataclasses import asdict, dataclass
from typing import Callable, Protocol

from bluaos import microphone

CONTROLS = ("wifi", "wired", "bluetooth", "sound", "microphone", "airplane", "brightness", "cellular")
RADIOS = ("wifi", "bluetooth", "cellular")       # what airplane mode switches off
LEVELS = ("sound", "microphone", "brightness")   # the three that also have a level
LOWEST = {"sound": 0.0, "microphone": 0.0, "brightness": 0.05}      # a screen is never turned all the way down
DIM = 0.3                                        # the brightness "dimmed" means, at most
AUDIBLE = 0.3                                    # the level sound (or the microphone) comes back at if unmuted from nothing
STEP = 0.05                                      # what one press of a volume or brightness key changes
MAX_NETWORK_NAME = 32                            # bytes: as long as a Wi-Fi network's name can be
# Where a network's sign-in page is asked for. Plain http on purpose: a network that wants signing in to
# answers in its place, with its own page. It is the address NetworkManager itself tries, to tell.
SIGN_IN_ADDRESS = "http://connectivity-check.ubuntu.com/"
# What the status area can show, in its order: a control's own mark, and a machine with no microphone.
STATUS = ("wifi", "wired", "bluetooth", "sound", "microphone-none", "airplane", "brightness", "cellular")
# The part of the Settings app that has the rest of each one.
SECTIONS = {"wifi": "network", "wired": "network", "airplane": "network", "cellular": "network",
            "bluetooth": "bluetooth", "sound": "sound", "microphone": "sound", "brightness": "display"}


@dataclass(frozen=True)
class Control:
    id: str
    available: bool = True          # the machine has it at all
    on: bool = False
    level: float | None = None      # 0..1, for sound and brightness
    detail: str = ""                # what it is connected to: the network, the device, the carrier
    strength: float | None = None   # 0..1, where there is a signal
    can_change: bool = True         # False where something else runs it: it is shown, and not switched from here
    missing: bool = False           # not available, and that is worth saying: a machine with no microphone
    sign_in: bool = False           # Wi-Fi: connected, and the network lets nothing through until someone signs in to it


@dataclass(frozen=True)
class Network:
    id: str
    name: str
    strength: float                 # 0..1
    secured: bool = True
    known: bool = False             # joined before: no password needed again
    connected: bool = False
    enterprise: bool = False        # it asks for a username as well as a password (802.1X: an office's, a university's)


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    kind: str                       # "keyboard", "mouse", "audio", "phone"
    connected: bool = False
    paired: bool = True             # False: one found nearby that this machine has not been paired with yet
    strength: float | None = None   # 0..1, how near, while it is being looked for


@dataclass(frozen=True)
class Output:
    id: str
    name: str
    active: bool = False


@dataclass(frozen=True)
class Input:
    """Something to hear through. Which one is used is decided in this order: the machine's own
    microphone, else a Bluetooth headset, else anything else (USB, a webcam, a headset in the jack)."""
    id: str
    name: str
    kind: str = "other"             # "built-in", "bluetooth" or "other"
    active: bool = False


class ControlsError(Exception):
    """The machine would not do it. The message is a short code ("wrong_password")."""


class ControlsSource(Protocol):
    """What the real machine implements."""

    def controls(self) -> dict[str, Control]: ...
    def set_on(self, control_id: str, on: bool) -> None: ...
    def set_level(self, control_id: str, level: float) -> None: ...
    def networks(self) -> list[Network]: ...
    # Joining may take the machine a while: a source may do it in the background and report through
    # joining() ({"network": the one being joined or "", "error": why the last one failed or ""}).
    def join(self, network_id: str, password: str, username: str = "", hidden: bool = False) -> None: ...
    #   may raise ControlsError("wrong_password"). `username`: the network asks for one (802.1X). `hidden`: it does
    #   not announce its name, and `network_id` is the name as typed.
    def joining(self) -> dict: ...
    def leave(self, network_id: str) -> None: ...
    def remembered(self) -> list[str] | None: ...                      # the radios airplane mode took down
    def remember(self, radios: list[str] | None) -> None: ...
    def devices(self) -> list[Device]: ...
    def set_connected(self, device_id: str, connected: bool) -> None: ...
    def outputs(self) -> list[Output]: ...
    def choose_output(self, output_id: str) -> None: ...
    def inputs(self) -> list[Input]: ...
    def choose_input(self, input_id: str) -> None: ...                 # "" hands the choice back to the machine
    # Looking for Bluetooth devices takes a while, and so does pairing: both go on in the background.
    def nearby(self) -> list[Device]: ...                              # found, and not paired with
    def scanning(self) -> bool: ...
    def scan(self, on: bool) -> None: ...
    def pair(self, device_id: str) -> None: ...
    def pairing(self) -> dict: ...                                     # {"device": the one being paired or "", "error": ...}
    def forget(self, device_id: str) -> None: ...
    def roaming(self) -> bool: ...
    def set_roaming(self, on: bool) -> None: ...


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


class ControlsService:
    def __init__(self, source: ControlsSource):
        self._source = source
        self._listeners: list[Callable[[], None]] = []
        self._bright: float | None = None                 # the brightness to come back to from dimmed

    def subscribe(self, listener: Callable[[], None]) -> None:
        """Be told after anything here changes a control."""
        self._listeners.append(listener)

    def unsubscribe(self, listener: Callable[[], None]) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _changed(self) -> dict:
        for listener in list(self._listeners):
            listener()
        return {"ok": True}

    def announce(self) -> None:
        """The machine changed something by itself (a network dropped, a join finished): tell whoever listens."""
        self._changed()

    # --- reading -------------------------------------------------------------------------------------

    def control(self, control_id: str) -> Control | None:
        return self._source.controls().get(control_id)

    @staticmethod
    def mark(control: Control) -> str:
        """What the status area shows for it now: one of STATUS, or "" for nothing."""
        if control.id == "microphone":            # on or off, the top bar's microphone button says which
            return "microphone-none" if control.missing else ""
        if not control.available or not control.on:
            return ""
        if control.id == "wifi" and not control.detail:
            return ""                                                     # Wi-Fi: once it is connected
        return control.id

    @classmethod
    def shown(cls, control: Control) -> bool:
        """Whether the status area has anything to say about it."""
        return bool(cls.mark(control))

    def status(self) -> list[str]:
        """What the status area shows now, in its order."""
        found = self._source.controls()
        marks = {self.mark(found[c]) for c in CONTROLS if c in found}
        return [m for m in STATUS if m in marks]

    def snapshot(self) -> dict:
        found = self._source.controls()
        rows = []
        for control_id in CONTROLS:
            control = found.get(control_id, Control(control_id, available=False))
            mark = self.mark(control)
            rows.append({**asdict(control), "shown": bool(mark), "mark": mark, "section": SECTIONS[control_id]})
        marks = {r["mark"] for r in rows}
        return {"controls": rows, "status": [m for m in STATUS if m in marks]}

    def details(self) -> dict:
        """Everything the Settings app shows beyond the switches."""
        return {
            **self.snapshot(),
            # Every network in range, the strongest first.
            "networks": [asdict(n) for n in sorted(self._source.networks(),
                                                   key=lambda n: (-n.strength, not n.connected, n.name.lower()))],
            "devices": [asdict(d) for d in sorted(self._source.devices(), key=lambda d: (not d.connected, d.name.lower()))],
            "nearby": [asdict(d) for d in sorted(self._source.nearby(), key=lambda d: (-(d.strength or 0.0), d.name.lower()))],
            "scanning": self._source.scanning(),
            "pairing": self._source.pairing(),
            "outputs": [asdict(o) for o in self._source.outputs()],
            "inputs": [asdict(i) for i in self._source.inputs()],
            "roaming": self._source.roaming(),
            "joining": self._source.joining(),
        }

    # --- the switches ---------------------------------------------------------------------------------

    def _usable(self, control_id: str) -> Control | dict:
        if control_id not in CONTROLS:
            return _fail("unknown_control")
        control = self.control(control_id)
        if control is not None and control.missing:
            return _fail("no_microphone")
        if control is None or not control.available:
            return _fail("unavailable")
        if not control.can_change:           # a cable is plugged in or pulled out, and that is all there is to it
            return _fail("wired" if control_id == "wired" else "managed_elsewhere")
        return control

    def set_on(self, control_id: str, on: bool) -> dict:
        control = self._usable(control_id)
        if isinstance(control, dict):
            return control
        on = bool(on)
        if control.on == on:
            return {"ok": True}
        found = self._source.controls()
        airplane = found.get("airplane")
        if control_id == "airplane":
            if on:      # every radio goes down, and which ones were up is remembered (by the machine: it outlasts a restart)
                up = [r for r in RADIOS if r in found and found[r].available and found[r].on]
                self._source.remember(up)
                for radio in up:
                    self._source.set_on(radio, False)
            else:
                for radio in self._source.remembered() or []:
                    if radio in found and found[radio].available:
                        self._source.set_on(radio, True)
                self._source.remember(None)
        elif control_id == "cellular" and on and airplane is not None and airplane.on:
            return _fail("airplane_mode")      # Wi-Fi and Bluetooth may be put back on in the air; the modem may not
        elif control_id == "brightness":
            level = control.level if control.level is not None else 1.0
            if on:
                self._source.set_level("brightness", self._bright if self._bright is not None else max(level, 0.8))
                self._bright = None
            else:
                self._bright = level
                self._source.set_level("brightness", min(level, DIM))
        elif control_id in ("sound", "microphone") and on and (control.level or 0.0) < 0.05:
            self._source.set_level(control_id, AUDIBLE)    # unmuting to silence would look broken
        if control_id == "microphone":
            microphone.choose(on)                          # kept: a restart, and an update, leave it as it is
        self._source.set_on(control_id, on)
        return self._changed()

    def keep_microphone(self) -> bool:
        """Have the machine follow the microphone switch: when the shell starts (the sound system may have come up with
        its input on), and whenever the machine is read again (a microphone plugged in comes unmuted). True if it had
        to be changed."""
        control = self.control("microphone")
        if control is None or not control.available or not control.can_change or control.on == microphone.chosen():
            return False
        if microphone.chosen() and (control.level or 0.0) < 0.05:
            self._source.set_level("microphone", AUDIBLE)
        self._source.set_on("microphone", microphone.chosen())
        self._changed()
        return True

    def toggle(self, control_id: str) -> dict:
        control = self._usable(control_id)
        return control if isinstance(control, dict) else self.set_on(control_id, not control.on)

    def set_level(self, control_id: str, level: float) -> dict:
        if control_id not in LEVELS:
            return _fail("no_level")
        control = self._usable(control_id)
        if isinstance(control, dict):
            return control
        try:
            level = min(max(float(level), LOWEST[control_id]), 1.0)
        except (TypeError, ValueError):
            return _fail("bad_level")
        self._source.set_level(control_id, level)
        if control_id == "sound":
            self._source.set_on(control_id, level > 0.0)    # all the way down is muted; any sound is not
        elif control_id == "brightness":
            self._bright = None                               # a level chosen by hand is not "dimmed"
            self._source.set_on("brightness", True)
        # (The microphone's level is only its level: its switch alone turns it on or off.)
        return self._changed()

    def nudge(self, control_id: str, steps: int) -> dict:
        """One press of a key on the keyboard: a step louder or quieter, brighter or darker."""
        control = self._usable(control_id) if control_id in LEVELS else _fail("no_level")
        if isinstance(control, dict):
            return control
        return self.set_level(control_id, round((control.level or 0.0) + STEP * steps, 3))

    # --- what the Settings app has beyond the switches -------------------------------------------------

    def join(self, network_id: str, password: str = "", username: str = "") -> dict:
        wifi = self._usable("wifi")
        if isinstance(wifi, dict):
            return wifi
        if not wifi.on:
            return _fail("wifi_off")
        network = next((n for n in self._source.networks() if n.id == network_id), None)
        if network is None:
            return _fail("not_found")
        if network.connected:
            return {"ok": True}
        if network.enterprise and not network.known and not (username.strip() and password):
            return _fail("username_required")
        if network.secured and not network.known and not password:
            return _fail("password_required")
        try:
            if network.enterprise and not network.known:
                self._source.join(network_id, password, username.strip())
            else:
                self._source.join(network_id, password)
        except ControlsError as error:
            return _fail(str(error) or "failed")
        return self._changed()

    def join_hidden(self, name: str, password: str = "", username: str = "") -> dict:
        """Join a network that does not announce its name. The name is typed; what the network asks for is
        told by what is given: a username and a password, a password alone, or nothing (an open one)."""
        wifi = self._usable("wifi")
        if isinstance(wifi, dict):
            return wifi
        if not wifi.on:
            return _fail("wifi_off")
        name, username = (name or "").strip(), (username or "").strip()
        if not name:
            return _fail("name_required")
        if len(name.encode("utf-8")) > MAX_NETWORK_NAME:
            return _fail("name_too_long")
        if username and not password:
            return _fail("username_required")
        try:
            self._source.join(name, password, username, True)
        except ControlsError as error:
            return _fail(str(error) or "failed")
        return self._changed()

    def disconnect(self, network_id: str) -> dict:
        """Leave the Wi-Fi network the machine is on."""
        wifi = self._usable("wifi")
        if isinstance(wifi, dict):
            return wifi
        network = next((n for n in self._source.networks() if n.id == network_id), None)
        if network is None:
            return _fail("not_found")
        if not network.connected:
            return _fail("not_connected")
        self._source.leave(network_id)
        return self._changed()

    def set_device(self, device_id: str, connected: bool) -> dict:
        bluetooth = self._usable("bluetooth")
        if isinstance(bluetooth, dict):
            return bluetooth
        if not bluetooth.on:
            return _fail("bluetooth_off")
        if not any(d.id == device_id for d in self._source.devices()):
            return _fail("not_found")
        self._source.set_connected(device_id, bool(connected))
        return self._changed()

    def choose_output(self, output_id: str) -> dict:
        if not any(o.id == output_id for o in self._source.outputs()):
            return _fail("not_found")
        self._source.choose_output(output_id)
        return self._changed()

    def choose_input(self, input_id: str) -> dict:
        """Hear through this one from now on. "" goes back to the machine's own choice."""
        if input_id and not any(i.id == input_id for i in self._source.inputs()):
            return _fail("not_found")
        self._source.choose_input(input_id)
        return self._changed()

    # --- Bluetooth: finding a device and pairing with it -----------------------------------------------

    def _bluetooth_on(self) -> dict | None:
        bluetooth = self._usable("bluetooth")
        if isinstance(bluetooth, dict):
            return bluetooth
        return None if bluetooth.on else _fail("bluetooth_off")

    def scan(self, on: bool = True) -> dict:
        """Start looking for devices nearby (it stops by itself after a while), or stop."""
        refused = self._bluetooth_on() if on else None
        if refused is not None:
            return refused
        self._source.scan(bool(on))
        return self._changed()

    def pair(self, device_id: str) -> dict:
        refused = self._bluetooth_on()
        if refused is not None:
            return refused
        if self._source.pairing().get("device"):
            return _fail("busy")
        if not any(d.id == device_id for d in self._source.nearby()):
            return _fail("not_found")
        self._source.pair(device_id)
        return self._changed()

    def forget(self, device_id: str) -> dict:
        """Undo a pairing: the device is no longer this machine's."""
        refused = self._usable("bluetooth")
        if isinstance(refused, dict):
            return refused
        if not any(d.id == device_id for d in self._source.devices()):
            return _fail("not_found")
        self._source.forget(device_id)
        return self._changed()

    def set_roaming(self, on: bool) -> dict:
        cellular = self._usable("cellular")
        if isinstance(cellular, dict):
            return cellular
        self._source.set_roaming(bool(on))
        return self._changed()
