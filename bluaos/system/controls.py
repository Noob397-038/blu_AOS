"""The machine's radios, mixer, backlight and modem, for the quick controls (bluaos.controls.ControlsSource).

    Wi-Fi        NetworkManager, through nmcli; an adapter it does not run is read from the kernel
                 (/sys/class/net, /proc/net/wireless) and shown as it is, with nothing to change it by
    Wired        the kernel's own word on each port (/sys/class/net), and NetworkManager's where it runs it
    Bluetooth    BlueZ, over the system bus (busctl), and the kernel's radio switch (/dev/rfkill);
                 looking for new devices is bluetoothctl's, which stays on the bus while it looks
    Sound        PipeWire or PulseAudio, through pactl; plain ALSA (amixer) where neither runs
    Microphone   the same two. Which input is heard through is decided here (`_microphone`): the
                 machine's own, else a Bluetooth headset, else anything else that can hear
    Brightness   the backlight in /sys/class/backlight, or logind where that may not be written
    Cellular     a modem NetworkManager knows about; with no modem there is no cellular at all

Whatever is missing (the service, the tool, the hardware) makes that one control unavailable: it is
then not shown anywhere, and nothing else is affected. Reading all this takes the tools a moment,
so it is done on a thread of its own (`Watch`) and the shell is told when something has changed;
switching something shows at once and is carried out on that same thread.
"""

import array
import fcntl
import json
import os
import re
import socket
import struct
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

from bluaos import settings
from bluaos.controls import Control, ControlsError, Device, Input, Network, Output
from bluaos.system.run import Result, dbus_call, have, run, terse
from bluaos.system.run import session as run_session
from bluaos.system.watch import Watch

BLUEZ = "org.bluez"
BLUEZ_QUIET_S = 120          # BlueZ not answering and the kernel says nothing of Bluetooth: asked again after this
BLUEZ_RETRY_S = 10           # BlueZ not answering though the kernel has an adapter (it is starting): asked again soon
AIRPLANE_SETTING = "airplane"
RESTORE_SETTING = "airplane.restore"
JOIN_TIMEOUT = 40.0
DEVICE_KINDS = (("keyboard", "keyboard"), ("mouse", "mouse"), ("audio", "audio"), ("headset", "audio"),
                ("headphone", "audio"), ("phone", "phone"))
MIXERS = ("Master", "PCM", "Speaker", "Headphone")          # the ALSA control to drive, in order of preference
RFKILL_TYPES = {"wlan": 1, "bluetooth": 2, "wwan": 5}
SIOCGIWESSID = 0x8B1B                                       # asks the kernel which network an adapter is on
LINK_BEST = 70.0                                            # what /proc/net/wireless calls a perfect link
ETHERNET = "1"                                              # the kernel's number for an Ethernet port (ARPHRD_ETHER)
INPUT_SETTING = "microphone.input"                          # the input chosen by hand; absent, the machine chooses
# Which input is heard through, where there are several: a headset plugged into the machine's socket first (one
# plugged in is what the person means to talk through: 6 Nov, the ASUS heard its broken internal microphone, never the
# earphones' microphone), then the machine's own, a Bluetooth headset, anything else.
INPUT_ORDER = {"headset": 0, "built-in": 1, "bluetooth": 2, "other": 3}
OWN_WORDS = ("internal", "digital", "built-in", "builtin", "dmic")           # a port that is the machine's own microphone
JACK_WORDS = ("headset", "headphone", "rear", "front", "line", "external", "dock")   # one that is a socket for another
CAPTURE = ("Capture", "Mic", "Internal Mic")                # the ALSA control that records, in order of preference
SCAN_SECONDS = 20                                           # how long one look for Bluetooth devices lasts
SCAN_REFRESH = 2.0                                          # how often what it has found so far is read meanwhile
PAIR_TIMEOUT = 45.0
RSSI_NAMELESS = -75.0                                       # a device with no name yet is shown only if this near
RSSI_FAR, RSSI_NEAR = -90.0, -40.0                          # a Bluetooth signal, in dBm, at arm's length and across a house


@dataclass(frozen=True)
class _Heard:
    """An input, and what the sound system has to be asked for it to be the one heard through."""
    id: str
    name: str
    kind: str
    source: str = ""            # the source to make the default
    port: str = ""              # and the port of it to switch to, when it is on another
    card: str = ""              # a Bluetooth headset that is only playing: its card, and the profile with its microphone
    profile: str = ""
    muted: bool = False
    level: float | None = None


def _state(wifi=None, bluetooth=None, sound=None, brightness=None, cellular=None, airplane=False,
           networks=(), devices=(), outputs=(), roaming=False, wired=None, microphone=None, inputs=(), nearby=()) -> dict:
    missing = lambda name: Control(name, available=False)   # noqa: E731
    radios = [radio for radio in (wifi, bluetooth, cellular) if radio]
    return {
        "controls": {"wifi": wifi or missing("wifi"), "wired": wired or missing("wired"),
                     "bluetooth": bluetooth or missing("bluetooth"), "sound": sound or missing("sound"),
                     # A machine with nothing to hear through says so: it is the one control whose absence is shown.
                     "microphone": microphone or Control("microphone", available=False, missing=True),
                     # Airplane mode is about radios: a machine with none has no airplane mode either, and nor
                     # has one with a radio that cannot be switched off from here (it could not keep its word).
                     "airplane": Control("airplane", available=bool(radios) and all(r.can_change for r in radios), on=airplane),
                     "brightness": brightness or missing("brightness"), "cellular": cellular or missing("cellular")},
        "networks": list(networks), "devices": list(devices), "outputs": list(outputs), "roaming": roaming,
        "inputs": list(inputs), "nearby": list(nearby),
    }


def essid(adapter: str) -> str:
    """The name of the network a Wi-Fi adapter is on, as the kernel has it: "" on none, or if it will not say."""
    name = array.array("B", bytes(33))                      # a network's name is 32 bytes at most
    address, room = name.buffer_info()
    # struct iwreq: the adapter, then where the answer goes and how much room there is for it
    request = struct.pack("16sPHH", adapter.encode()[:15], address, room - 1, 0).ljust(32, b"\0")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as link:
            answer = fcntl.ioctl(link, SIOCGIWESSID, request)
    except OSError:
        return ""
    return name.tobytes()[:struct.unpack_from("16sPHH", answer)[2]].decode("utf-8", "replace")


class SystemControlsSource:
    def __init__(self, runner=run, sys_root: Path = Path("/sys"), rfkill: Path = Path("/dev/rfkill"),
                 background: bool = True, interval: float = 4.0, tools=have, proc_root: Path = Path("/proc"), essid=essid,
                 session=None):
        self._run = runner
        self._session = session or run_session
        self._sys = sys_root
        self._bluez_quiet_until = 0.0
        self._proc = proc_root
        self._rfkill = rfkill
        self._have = tools
        self._essid = essid
        self.on_change = None                    # called, from the watch's thread, when anything here changes
        self._dimmed = False                     # brightness has no "off" of its own on the machine
        self._joining = ""                       # the network being joined now
        self._join_error = ""                    # why the last join failed
        self._background = background
        self._scanning = False                   # Bluetooth devices are being looked for
        self._pairing = ""                       # the Bluetooth device being paired with now
        self._pair_error = ""                    # why the last pairing failed
        self._input_asked: list | None = None    # what the sound system was last asked, to hear through the right input
        self._watch = Watch(self._read, interval, self._changed, background, "blu-controls")

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def close(self) -> None:
        self._watch.close()

    # --- reading (bluaos.controls.ControlsSource) -----------------------------------------------------

    def controls(self) -> dict[str, Control]:
        return self._watch.get()["controls"]

    def networks(self) -> list[Network]:
        return self._watch.get()["networks"]

    def devices(self) -> list[Device]:
        return self._watch.get()["devices"]

    def outputs(self) -> list[Output]:
        return self._watch.get()["outputs"]

    def inputs(self) -> list[Input]:
        return self._watch.get()["inputs"]

    def nearby(self) -> list[Device]:
        return self._watch.get()["nearby"]

    def scanning(self) -> bool:
        return self._scanning

    def pairing(self) -> dict:
        return {"device": self._pairing, "error": self._pair_error}

    def roaming(self) -> bool:
        return self._watch.get()["roaming"]

    def joining(self) -> dict:
        return {"network": self._joining, "error": self._join_error}

    def remembered(self) -> list[str] | None:
        saved = settings.get(RESTORE_SETTING)
        return [str(r) for r in saved] if isinstance(saved, list) else None

    def remember(self, radios: list[str] | None) -> None:
        settings.put(RESTORE_SETTING, radios)

    def _read(self) -> dict:
        nm = self._network_manager()
        wifi, networks = self._wifi(nm)
        cellular, roaming = self._cellular(nm)
        bluetooth, devices, nearby = self._bluetooth()
        sound, outputs = self._sound()
        microphone, inputs = self._microphone()
        return _state(wifi, bluetooth, sound, self._brightness(), cellular, bool(settings.get(AIRPLANE_SETTING, False)),
                      networks, devices, outputs, roaming, self._wired(nm), microphone, inputs, nearby)

    # --- changing ---------------------------------------------------------------------------------------

    def _now(self, control_id: str, **changes) -> None:
        """Show the change at once; the machine catches up on the watch's thread."""
        state = self._watch.get()
        control = state["controls"][control_id]
        self._watch.set({**state, "controls": {**state["controls"], control_id: replace(control, **changes)}})

    def set_on(self, control_id: str, on: bool) -> None:
        if control_id == "airplane":
            settings.put(AIRPLANE_SETTING, bool(on))
            self._now("airplane", on=on)
            self._watch.poke()
            return
        if control_id == "brightness":           # dimmed or not is the shell's idea; the level is the machine's
            self._dimmed = not on
            self._now("brightness", on=on)
            return
        heard = control_id in ("sound", "microphone")       # muted, they are still what they were connected to
        self._now(control_id, on=on, **({"detail": "", "strength": None} if not on and not heard else {}))
        action = {
            "wifi": lambda: self._run("nmcli", "radio", "wifi", "on" if on else "off"),
            "cellular": lambda: self._run("nmcli", "radio", "wwan", "on" if on else "off"),
            "bluetooth": lambda: self._power_bluetooth(on),
            "sound": lambda: self._mute(not on),
            "microphone": lambda: self._mute_input(not on),
        }.get(control_id)
        if action is not None:
            self._watch.do(action)

    def set_level(self, control_id: str, level: float) -> None:
        self._now(control_id, level=level)
        if control_id == "sound":
            self._watch.do(lambda: self._volume(level))
        elif control_id == "microphone":
            self._watch.do(lambda: self._input_volume(level))
        elif control_id == "brightness":
            self._watch.do(lambda: self._backlight(level))

    def join(self, network_id: str, password: str, username: str = "", hidden: bool = False) -> None:
        known = any(n.id == network_id and n.known for n in self.networks())
        self._joining, self._join_error = network_id, ""

        def connect() -> None:
            if username:
                done = self._join_with_username(network_id, username, password, hidden)
            else:
                done = self._run("nmcli", "--wait", "30", "device", "wifi", "connect", network_id,
                                 *(("password", password) if password else ()), *(("hidden", "yes") if hidden else ()),
                                 timeout=JOIN_TIMEOUT)
            if not done.ok:
                said = (done.err + done.out).lower()
                refused = "secrets were required" in said or "psk" in said or "password" in said or "802.1x" in said
                self._join_error = ("wrong_credentials" if refused and username else "wrong_password" if refused
                                    else "not_found" if "no network with ssid" in said else "failed")
                if not known:                    # NetworkManager keeps what it tried: do not leave a network "known" that never worked
                    self._run("nmcli", "connection", "delete", "id", network_id)
            self._joining = ""
        self._watch.do(connect)
        self._changed()

    def _join_with_username(self, name: str, username: str, password: str, hidden: bool) -> Result:
        """A network that asks for a username (802.1X). It is joined the way almost all of them are set
        up: PEAP, with MSCHAPv2 inside. NetworkManager has no one-line way to do that, so the connection
        is written down first and then brought up. The network's certificate is not checked: there is
        nowhere yet to say which authority an organisation's network should be signed by."""
        self._run("nmcli", "connection", "delete", "id", name)       # what an earlier try left would be used instead of this
        made = self._run("nmcli", "connection", "add", "type", "wifi", "ifname", "*", "con-name", name, "ssid", name,
                         *(("802-11-wireless.hidden", "yes") if hidden else ()),
                         "wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap", "802-1x.phase2-auth", "mschapv2",
                         "802-1x.identity", username, "802-1x.password", password, timeout=15)
        if not made.ok:
            return made
        return self._run("nmcli", "--wait", "30", "connection", "up", "id", name, timeout=JOIN_TIMEOUT)

    def sign_in(self) -> str:
        """The name of the Wi-Fi network that wants signing in to before it lets anything through, or ""."""
        wifi = self.controls().get("wifi")
        return (wifi.detail or "Wi-Fi") if wifi is not None and wifi.sign_in else ""

    def leave(self, network_id: str) -> None:
        nm = self._network_manager()
        device = next((d[0] for d in nm if d[1] == "wifi" and d[2].startswith("connected")), "")
        if device:
            self._watch.do(lambda: self._run("nmcli", "device", "disconnect", device, timeout=15))

    def set_connected(self, device_id: str, connected: bool) -> None:
        path = self._device_path(device_id)
        if path:
            self._watch.do(lambda: dbus_call(self._run, BLUEZ, path, "org.bluez.Device1",
                                             "Connect" if connected else "Disconnect", timeout=25))

    def choose_output(self, output_id: str) -> None:
        self._watch.do(lambda: self._run("pactl", "set-default-sink", output_id))

    def choose_input(self, input_id: str) -> None:
        """Hear through this input, chosen by hand; "" hands the choice back to the machine. It is kept:
        the one chosen is used whenever it is there, and the machine's own order applies when it is not."""
        settings.put(INPUT_SETTING, input_id or None)
        self._input_asked = None
        self._watch.do(lambda: None)             # asked again at once: reading is what puts the choice into effect

    # --- Bluetooth: looking for a device, and pairing with it -----------------------------------------------

    def scan(self, on: bool) -> None:
        """Look for devices nearby for a while. BlueZ only looks for as long as whoever asked stays on the bus, so the
        looking is a bluetoothctl session's, which stays for SCAN_SECONDS and then goes. (6 Nov, the ASUS: the one-shot
        `bluetoothctl --timeout 20 scan on` found nothing, earbuds in pairing mode included. A session waits for the
        controller to be ready, powers it, and looks for both kinds of device, classic and low energy.)"""
        if not on:
            self._scanning = False               # the search itself runs out by its own clock
            self._changed()
            return
        if self._scanning:
            return
        self._scanning, self._pair_error = True, ""      # a new look: what went wrong last time is no longer news

        def look() -> None:
            try:
                self._session(["bluetoothctl"], [("power on", r"Changing power on succeeded|Powered: yes|No default controller", 6.0),
                                                 ("scan on", r"Discovery started|Failed to start discovery", 6.0),
                                                 ("", "", float(SCAN_SECONDS)), ("scan off", r"Discovery stopped", 3.0)],
                              timeout=SCAN_SECONDS + 20.0)
            finally:
                self._scanning = False
                self._watch.poke()
                self._changed()

        def show() -> None:                      # what has been found so far, while it is still looking
            while self._scanning:
                time.sleep(SCAN_REFRESH)
                self._watch.poke()
        if self._background:
            threading.Thread(target=look, name="blu-bluetooth-scan", daemon=True).start()
            threading.Thread(target=show, name="blu-bluetooth-found", daemon=True).start()
        else:
            look()

    def pair(self, device_id: str) -> None:
        """Pair with a device that was found, trust it (so that it may come back by itself), and connect: in one
        bluetoothctl session that is the pairing's agent for as long as it lasts (NoInputNoOutput: a headset, earbuds, a
        speaker, a mouse, which confirm by themselves). A device that shows or asks for a code is refused, and that is
        said."""
        self._pairing, self._pair_error = device_id, ""

        def go() -> None:
            if not re.fullmatch(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}", device_id) or not self._device_path(device_id):
                done = Result(False, err="not found")
            else:
                done = self._session(["bluetoothctl"], [
                    ("agent NoInputNoOutput", r"Agent registered|already registered", 4.0),
                    ("default-agent", r"Default agent request successful|No agent", 4.0),
                    (f"pair {device_id}", r"Pairing successful|Failed to pair|not available", PAIR_TIMEOUT),
                    (f"trust {device_id}", r"trust succeeded|Failed", 4.0),
                    (f"connect {device_id}", r"Connection successful|Failed to connect", 25.0)], timeout=PAIR_TIMEOUT + 40.0)
            said = (done.err + done.out).lower()
            if "pairing successful" in said or "alreadyexists" in said:
                if "failed to connect" in said and "connection successful" not in said:
                    self._pair_error = "pair_not_connected"   # paired and trusted: it connects when it is next on
            elif "authentication" in said:
                self._pair_error = "pair_refused"
            elif "not found" in said or "not available" in said or done.code == -2 or "connectionattemptfailed" in said \
                    or "page timeout" in said or "timeout" in said or "timed out" in said:
                self._pair_error = "pair_unreachable"
            else:
                self._pair_error = "failed"
            self._pairing = ""
        self._watch.do(go)
        self._changed()

    def forget(self, device_id: str) -> None:
        path = self._device_path(device_id)
        if path:
            adapter = path.rsplit("/", 1)[0]
            self._watch.do(lambda: dbus_call(self._run, BLUEZ, adapter, "org.bluez.Adapter1", "RemoveDevice", "o", path))

    def set_roaming(self, on: bool) -> None:
        def apply() -> None:
            for line in self._run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show").lines():
                name, kind = (terse(line) + [""])[:2]
                if kind == "gsm":
                    self._run("nmcli", "connection", "modify", "id", name, "gsm.home-only", "no" if on else "yes")
        self._watch.do(apply)

    # --- Wi-Fi and cellular: NetworkManager --------------------------------------------------------------

    def _network_manager(self) -> list[list[str]]:
        """Every network device NetworkManager has: [device, type, state, connection]. Empty if it is not running."""
        if not self._have("nmcli"):
            return []
        done = self._run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status")
        return [(terse(line) + ["", "", "", ""])[:4] for line in done.lines()] if done.ok else []

    def _wifi(self, nm: list[list[str]]) -> tuple[Control | None, list[Network]]:
        adapters = [d for d in nm if d[1] == "wifi" and d[2] != "unmanaged"]
        if not adapters:
            return self._wifi_elsewhere(), []
        on = self._run("nmcli", "-t", "-f", "WIFI", "radio").out.strip() == "enabled"
        if not on:
            return Control("wifi", on=False), []
        saved = {(terse(line) + [""])[0] for line in self._run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show").lines()
                 if line.endswith(":802-11-wireless")}
        found: dict[str, Network] = {}
        listing = self._run("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto",
                            timeout=20)
        for line in listing.lines():
            in_use, ssid, signal, security = (terse(line) + ["", "", "", ""])[:4]
            if not ssid:
                continue                        # a network that hides its name cannot be chosen from a list
            try:
                strength = min(max(int(signal) / 100.0, 0.0), 1.0)
            except ValueError:
                strength = 0.0
            network = Network(ssid, ssid, strength, secured=security.strip() not in ("", "--"), known=ssid in saved,
                              connected=in_use.strip() == "*", enterprise="802.1X" in security)
            best = found.get(ssid)              # one name, several transmitters: the one in use, else the strongest
            if best is None or network.connected or (not best.connected and network.strength > best.strength):
                found[ssid] = network
        here = next((n for n in found.values() if n.connected), None)
        # Connected is not the same as through: a hotel's or a café's network answers everything with its own
        # sign-in page until someone signs in. NetworkManager tries the way out and says "portal" when it meets one.
        held = here is not None and self._run("nmcli", "-t", "-f", "CONNECTIVITY", "general", "status").out.strip() == "portal"
        return Control("wifi", on=True, detail=here.name if here else "", strength=here.strength if here else None,
                       sign_in=held), list(found.values())

    def _wifi_elsewhere(self) -> Control | None:
        """Wi-Fi that NetworkManager does not run (it is not installed, or something else has the adapter: on
        a fresh Ubuntu Server, systemd-networkd and wpa_supplicant). The kernel still says that the adapter is
        there, whether it is up, and what it is on. That much is shown; there is nothing here to change it by."""
        try:
            adapters = sorted(d for d in (self._sys / "class" / "net").iterdir() if (d / "phy80211").exists())
        except OSError:
            return None
        if not adapters:
            return None

        def said(adapter: Path, name: str) -> str:
            try:
                return (adapter / name).read_text().strip()
            except OSError:
                return ""

        def up(adapter: Path) -> bool:
            try:
                return bool(int(said(adapter, "flags"), 16) & 1)        # IFF_UP
            except ValueError:
                return False
        linked = next((a for a in adapters if said(a, "operstate") == "up"), None)
        if linked is None:
            return Control("wifi", on=any(up(a) for a in adapters), can_change=False)
        return Control("wifi", on=True, detail=self._essid(linked.name), strength=self._signal(linked.name), can_change=False)

    def _signal(self, adapter: str) -> float | None:
        """How good an adapter's link is, 0..1, from the kernel's own table of them."""
        try:
            rows = (self._proc / "net" / "wireless").read_text().splitlines()
        except OSError:
            return None
        for row in rows:
            name, _, numbers = row.partition(":")
            if name.strip() == adapter:
                try:
                    return min(max(float(numbers.split()[1]) / LINK_BEST, 0.0), 1.0)
                except (IndexError, ValueError):
                    return None
        return None

    # --- the wired network: the kernel's word, and NetworkManager's where it runs the port -------------------

    def _wired(self, nm: list[list[str]]) -> Control | None:
        """A machine with a port for a network cable has this; whether a cable is in, and the network up, is
        "on". Nothing here switches it: NetworkManager connects a cable by itself when one is plugged in."""
        def said(port: Path, name: str) -> str:
            try:
                return (port / name).read_text().strip()
            except OSError:
                return ""
        try:
            ports = sorted(port for port in (self._sys / "class" / "net").iterdir()
                           if (port / "device").exists() and said(port, "type") == ETHERNET
                           and not (port / "phy80211").exists() and not (port / "wireless").exists()
                           and not port.name.startswith("wwan"))
        except OSError:
            return None
        if not ports:
            return None
        managed = {row[0]: row[2] for row in nm if row[1] == "ethernet" and not row[2].startswith("unmanaged")}

        def up(port: Path) -> bool:
            if port.name in managed:             # NetworkManager runs it: connected is when it has its address
                return managed[port.name].startswith("connected")
            return said(port, "operstate") == "up"
        linked = next((port for port in ports if up(port)), None)
        if linked is None:
            return Control("wired", on=False, can_change=False)
        try:
            speed = int(said(linked, "speed"))
        except ValueError:
            speed = 0
        return Control("wired", on=True, can_change=False,
                       detail=f"{speed / 1000:g} Gb/s" if speed >= 1000 else f"{speed} Mb/s" if speed > 0 else "")

    def _cellular(self, nm: list[list[str]]) -> tuple[Control | None, bool]:
        modems = [d for d in nm if d[1] in ("gsm", "cdma")]
        if not modems:
            return None, False                  # a radio switch marked "wwan" is not a modem: only a modem is
        on = self._run("nmcli", "-t", "-f", "WWAN", "radio").out.strip() == "enabled"
        link = next((d for d in modems if d[2].startswith("connected")), None)
        roaming = False
        for line in self._run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show").lines():
            name, kind = (terse(line) + [""])[:2]
            if kind == "gsm":
                roaming = "no" in self._run("nmcli", "-t", "-g", "gsm.home-only", "connection", "show", "id", name).out
        return Control("cellular", on=on, detail=link[3] if link and on else "", strength=None), roaming

    # --- Bluetooth: BlueZ -----------------------------------------------------------------------------------

    def _adapters_in_kernel(self) -> bool | None:
        """Whether the kernel has a Bluetooth adapter (hci0...): True, False, or None where it does not say (no
        Bluetooth support loaded at all)."""
        folder = self._sys / "class" / "bluetooth"
        if not folder.is_dir():
            return None
        return any(entry.name.startswith("hci") for entry in folder.iterdir())

    def _bluez(self) -> dict:
        """BlueZ's objects. On a machine without Bluetooth BlueZ never starts, and each question made the system bus try
        to start it and wait 25 s for it (the final test's VM: 60 times in half an hour). So: where the kernel has no
        adapter, BlueZ is not asked at all (and the page sees one the moment it comes: on the ASUS, 6 Nov, it said "no
        Bluetooth" at 22:27 and "On" at 22:30); where it has one and BlueZ does not answer yet (it is still starting),
        BlueZ is asked again after BLUEZ_RETRY_S; where the kernel says nothing, after BLUEZ_QUIET_S."""
        kernel = self._adapters_in_kernel()
        if kernel is False:
            return {}
        if time.monotonic() < self._bluez_quiet_until:
            return {}
        objects = dbus_call(self._run, BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        if not isinstance(objects, dict):
            self._bluez_quiet_until = time.monotonic() + (BLUEZ_RETRY_S if kernel else BLUEZ_QUIET_S)
            return {}
        return objects

    def _bluetooth(self) -> tuple[Control | None, list[Device], list[Device]]:
        """The radio, the devices this machine is paired with, and those found nearby that it is not."""
        objects = self._bluez()
        adapters = [(path, ifaces["org.bluez.Adapter1"]) for path, ifaces in sorted(objects.items()) if "org.bluez.Adapter1" in ifaces]
        if not adapters:
            return None, [], []
        on = bool(adapters[0][1].get("Powered"))
        devices, nearby = [], []
        for path, ifaces in sorted(objects.items()):
            device = ifaces.get("org.bluez.Device1")
            if not device:
                continue
            address = str(device.get("Address", path))
            name = str(device.get("Alias") or device.get("Name") or "")
            icon = str(device.get("Icon", ""))
            kind = next((kind for word, kind in DEVICE_KINDS if word in icon), "device")
            if device.get("Paired"):
                devices.append(Device(address, name or address, kind, connected=bool(device.get("Connected")) and on))
            elif on and name and name.replace("-", ":").upper() != address.upper():
                nearby.append(Device(address, name, kind, paired=False, strength=self._nearness(device.get("RSSI"))))
            elif on and isinstance(device.get("RSSI"), (int, float)) and device["RSSI"] > RSSI_NAMELESS:
                # One that has not given its name yet but is near (earbuds in pairing mode often say it late): shown by
                # its kind and the end of its address, so it can still be picked.
                nearby.append(Device(address, "", kind, paired=False, strength=self._nearness(device.get("RSSI"))))
        here = next((d for d in devices if d.connected), None)
        return Control("bluetooth", on=on, detail=here.name if here else ""), devices, nearby

    @staticmethod
    def _nearness(rssi) -> float | None:
        """How near a device is, 0..1, from how strongly it was heard (BlueZ says only while it is looking)."""
        if isinstance(rssi, bool) or not isinstance(rssi, (int, float)):
            return None
        return min(max((rssi - RSSI_FAR) / (RSSI_NEAR - RSSI_FAR), 0.0), 1.0)

    def _device_path(self, address: str) -> str:
        return next((path for path, ifaces in self._bluez().items()
                     if ifaces.get("org.bluez.Device1", {}).get("Address") == address), "")

    def _power_bluetooth(self, on: bool) -> None:
        if on:
            self._unblock("bluetooth")          # a radio switched off at the kernel cannot be powered
        for path, ifaces in self._bluez().items():
            if "org.bluez.Adapter1" in ifaces:
                self._run("busctl", "--system", "set-property", BLUEZ, path, "org.bluez.Adapter1", "Powered", "b",
                          "true" if on else "false")

    def _unblock(self, kind: str) -> None:
        """Lift the kernel's soft block on one kind of radio, if it has one on."""
        blocked = False
        try:
            for switch in (self._sys / "class" / "rfkill").iterdir():
                if (switch / "type").read_text().strip() == kind and (switch / "soft").read_text().strip() == "1":
                    blocked = True
        except OSError:
            return
        if blocked:
            try:        # struct rfkill_event: index, type, operation (3 = change every switch of this type), soft, hard
                with open(self._rfkill, "wb", buffering=0) as switchboard:
                    switchboard.write(struct.pack("IBBBB", 0, RFKILL_TYPES[kind], 3, 0, 0))
            except OSError:
                pass

    # --- sound: PipeWire / PulseAudio, else ALSA ------------------------------------------------------------

    def _sound(self) -> tuple[Control | None, list[Output]]:
        if self._have("pactl"):
            listing = self._run("pactl", "--format=json", "list", "sinks")
            if listing.ok:
                try:
                    sinks = json.loads(listing.out or "[]")
                except ValueError:
                    sinks = []
                chosen = self._run("pactl", "get-default-sink").out.strip()
                current = next((s for s in sinks if s.get("name") == chosen), sinks[0] if sinks else None)
                if current is not None:
                    shares = []
                    for channel in (current.get("volume") or {}).values():
                        try:
                            shares.append(int(str(channel.get("value_percent", "0")).rstrip("%")) / 100.0)
                        except (ValueError, AttributeError):
                            pass
                    level = min(sum(shares) / len(shares), 1.0) if shares else 0.0
                    outputs = [Output(str(s.get("name", "")), str(s.get("description") or s.get("name", "")),
                                      active=s is current) for s in sinks]
                    return Control("sound", on=not current.get("mute", False), level=level), outputs
        mixer = self._mixer()
        if mixer:
            said = self._run("amixer", "-M", "sget", mixer).out
            found = re.findall(r"\[(\d+)%\](?:.*?\[(on|off)\])?", said)
            if found:
                level = sum(int(percent) for percent, _ in found) / (100.0 * len(found))
                muted = any(switch == "off" for _, switch in found)
                return Control("sound", on=not muted, level=min(level, 1.0)), [Output("alsa", mixer, active=True)]
        return None, []

    def _mixer(self, wanted: tuple = MIXERS) -> str:
        if not self._have("amixer"):
            return ""
        controls = re.findall(r"'([^']+)'", self._run("amixer", "scontrols").out)
        return next((name for name in wanted if name in controls), "")

    def _pulse(self) -> bool:
        return self._have("pactl") and self._run("pactl", "get-default-sink").ok

    def _volume(self, level: float) -> None:
        percent = f"{round(min(max(level, 0.0), 1.0) * 100)}%"
        if self._pulse():
            self._run("pactl", "set-sink-volume", "@DEFAULT_SINK@", percent)
        elif self._mixer():
            self._run("amixer", "-q", "-M", "sset", self._mixer(), percent)

    def _mute(self, muted: bool) -> None:
        if self._pulse():
            self._run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0")
        elif self._mixer():
            self._run("amixer", "-q", "sset", self._mixer(), "mute" if muted else "unmute")

    # --- the microphone: which input is heard through -----------------------------------------------------------

    def _microphone(self) -> tuple[Control, list[Input]]:
        """What there is to hear through, and the one in use. The machine's own microphone when it has one;
        failing that a Bluetooth headset; failing that anything else (USB, a webcam, a headset in the jack).
        One chosen by hand in Settings is used instead for as long as it is there. Only with nothing at all
        is the microphone "missing", and that is the one thing the status area says about it unasked."""
        heard = self._pulse_inputs()
        if heard is None:                        # neither PipeWire nor PulseAudio to ask: plain ALSA, if it records
            return self._alsa_input()
        if not heard:
            self._input_asked = None
            return Control("microphone", available=False, missing=True), []
        chosen = settings.get(INPUT_SETTING)
        wanted = next((mic for mic in heard if mic.id == chosen), None) or min(heard, key=lambda mic: INPUT_ORDER[mic.kind])
        self._hear_through(wanted)
        return (Control("microphone", on=not wanted.muted, level=wanted.level, detail=wanted.name),
                [Input(mic.id, mic.name, mic.kind, active=mic is wanted) for mic in heard])

    def _pulse_inputs(self) -> list[_Heard] | None:
        """Every input the sound system has that could be heard through; None if there is no sound system."""
        if not self._have("pactl"):
            return None
        listing = self._run("pactl", "--format=json", "list", "sources")
        if not listing.ok:
            return None

        def parsed(text: str) -> list:
            try:
                found = json.loads(text or "[]")
            except ValueError:
                return []
            return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []
        heard = [mic for source in parsed(listing.out) for mic in self._heards(source)]
        # A Bluetooth headset that is only playing has no microphone to list: it has one once it is switched
        # to its headset profile, so it counts, and is switched when it is the one to hear through.
        for card in parsed(self._run("pactl", "--format=json", "list", "cards").out):
            name = str(card.get("name", ""))
            if not name.startswith("bluez_card."):
                continue
            address = name.split(".", 1)[1]
            if any(mic.id == f"bluetooth:{address}" for mic in heard):
                continue                         # it is in its headset profile already, and listed
            profiles = card.get("profiles")
            profiles = profiles if isinstance(profiles, dict) else {}
            talking = [(int(profile.get("priority", 0) or 0), key) for key, profile in profiles.items()
                       if isinstance(profile, dict) and profile.get("sources") and profile.get("available", True)]
            if talking:
                label = str((card.get("properties") or {}).get("device.description") or address.replace("_", ":"))
                heard.append(_Heard(f"bluetooth:{address}", label, "bluetooth", card=name, profile=max(talking)[1]))
        return heard

    def _heards(self, source: dict) -> list[_Heard]:
        """The inputs one source has. The machine's own sound card has one input per socket and microphone it has
        (its ports: the internal microphone, a headset's in the combo socket...), each to be chosen by itself; a
        headset's is listed first once something is plugged in (or where the socket cannot tell)."""
        single = self._heard(source)
        ports = [port for port in (source.get("ports") or []) if isinstance(port, dict)
                 and port.get("availability") != "not available"]
        if single is None or single.kind not in ("built-in", "other") or len(ports) < 2:
            return [single] if single is not None else []
        name = str(source.get("name", ""))
        found = []
        for port in ports:
            words = f"{port.get('name', '')} {port.get('description', '')}".lower()
            if any(word in words for word in OWN_WORDS) or ("mic" in words and "headset" not in words
                                                             and "headphone" not in words and "ext" not in words):
                kind = "built-in"
            elif port.get("availability") == "available" and any(word in words for word in ("headset", "headphone", "ext", "mic")):
                kind = "headset"                 # plugged in, the socket says so
            else:
                kind = "other"                   # a socket that cannot tell whether anything is in it
            switch = str(port.get("name", "")) if port.get("name") != source.get("active_port") else ""
            found.append(_Heard(f"{name}#{port.get('name', '')}", str(port.get("description") or port.get("name") or name),
                                kind, source=name, port=switch, muted=single.muted, level=single.level))
        return found

    def _heard(self, source: dict) -> _Heard | None:
        name = str(source.get("name", ""))
        properties = source.get("properties") if isinstance(source.get("properties"), dict) else {}
        if not name or name.endswith(".monitor") or source.get("monitor_source") or properties.get("device.class") == "monitor":
            return None                          # what is being played, not something to hear through
        ports = [port for port in (source.get("ports") or []) if isinstance(port, dict)]
        usable = [port for port in ports if port.get("availability") != "not available"]
        if ports and not usable:
            return None                          # sockets with nothing plugged into them
        label, port = str(source.get("description") or name), ""
        bus = str(properties.get("device.bus", "")).lower()
        if name.startswith(("bluez_input.", "bluez_source.")) or bus == "bluetooth" or properties.get("device.api") == "bluez5":
            kind = "bluetooth"
        elif bus == "usb" or ".usb-" in name:
            kind = "other"
        elif ports:                              # the machine's own sound card: its own microphone, else what is in a socket
            words = lambda port: f"{port.get('name', '')} {port.get('description', '')}".lower()   # noqa: E731
            own = [port for port in usable if any(word in words(port) for word in OWN_WORDS)]
            best = own[0] if own else max(usable, key=lambda port: port.get("priority", 0) or 0)
            kind, label = ("built-in" if own else "other"), str(best.get("description") or label)
            port = str(best.get("name", "")) if best.get("name") != source.get("active_port") else ""
        else:
            kind = "other" if any(word in f"{name} {label}".lower() for word in JACK_WORDS) else "built-in"
        # A Bluetooth headset is one input whichever profile it is in, so that one chosen by hand stays chosen
        # when it is switched to the profile that has its microphone.
        known = f"bluetooth:{name.split('.')[1]}" if kind == "bluetooth" and name.count(".") else name
        return _Heard(known, label, kind, source=name, port=port, muted=bool(source.get("mute", False)),
                      level=self._share(source.get("volume")))

    @staticmethod
    def _share(volume) -> float | None:
        """A level, 0..1, from what pactl says of each channel."""
        shares = []
        for channel in (volume or {}).values() if isinstance(volume, dict) else ():
            try:
                shares.append(int(str(channel.get("value_percent", "0")).rstrip("%")) / 100.0)
            except (ValueError, AttributeError):
                pass
        return min(sum(shares) / len(shares), 1.0) if shares else None

    def _hear_through(self, wanted: _Heard) -> None:
        """Ask the sound system for this input, if it is not the one already. What was asked is remembered,
        so that a sound system that will not do it is not asked again every few seconds."""
        steps = []
        if wanted.card:
            steps.append(("pactl", "set-card-profile", wanted.card, wanted.profile))
        elif wanted.source != self._run("pactl", "get-default-source").out.strip():
            steps.append(("pactl", "set-default-source", wanted.source))
        if wanted.port:
            steps.append(("pactl", "set-source-port", wanted.source, wanted.port))
        if steps and steps != self._input_asked:
            for step in steps:
                self._run(*step)
        self._input_asked = steps or None

    def _alsa_input(self) -> tuple[Control, list[Input]]:
        capture = self._mixer(CAPTURE)
        found = re.findall(r"\[(\d+)%\](?:.*?\[(on|off)\])?", self._run("amixer", "-M", "sget", capture).out) if capture else []
        if not found:
            return Control("microphone", available=False, missing=True), []
        level = sum(int(percent) for percent, _ in found) / (100.0 * len(found))
        muted = any(switch == "off" for _, switch in found)
        return (Control("microphone", on=not muted, level=min(level, 1.0), detail=capture),
                [Input("alsa", capture, "built-in", active=True)])

    def _pulse_in(self) -> bool:
        return self._have("pactl") and self._run("pactl", "get-default-source").ok

    def _input_volume(self, level: float) -> None:
        percent = f"{round(min(max(level, 0.0), 1.0) * 100)}%"
        if self._pulse_in():
            self._run("pactl", "set-source-volume", "@DEFAULT_SOURCE@", percent)
        elif self._mixer(CAPTURE):
            self._run("amixer", "-q", "-M", "sset", self._mixer(CAPTURE), percent)

    def _mute_input(self, muted: bool) -> None:
        if self._pulse_in():
            self._run("pactl", "set-source-mute", "@DEFAULT_SOURCE@", "1" if muted else "0")
        elif self._mixer(CAPTURE):
            self._run("amixer", "-q", "sset", self._mixer(CAPTURE), "nocap" if muted else "cap")

    # --- brightness: the backlight ----------------------------------------------------------------------------

    def _panel(self) -> Path | None:
        """The backlight to drive: the firmware's own if there is one, else the platform's, else the raw one."""
        try:
            lights = sorted((self._sys / "class" / "backlight").iterdir())
        except OSError:
            return None
        order = {"firmware": 0, "platform": 1, "raw": 2}

        def rank(light: Path) -> int:
            try:
                return order.get((light / "type").read_text().strip(), 3)
            except OSError:
                return 3
        return min(lights, key=rank) if lights else None

    def _brightness(self) -> Control | None:
        panel = self._panel()
        if panel is None:
            return None                         # a desktop monitor has no backlight the machine can reach
        try:
            level = int((panel / "brightness").read_text()) / max(int((panel / "max_brightness").read_text()), 1)
        except (OSError, ValueError):
            return None
        return Control("brightness", on=not self._dimmed, level=min(max(level, 0.0), 1.0))

    def _backlight(self, level: float) -> None:
        panel = self._panel()
        if panel is None:
            return
        try:
            value = max(round(int((panel / "max_brightness").read_text()) * level), 1)
        except (OSError, ValueError):
            return
        try:
            (panel / "brightness").write_text(str(value))
        except OSError:                          # not ours to write: ask logind, which lets the person at the screen
            self._run("busctl", "--system", "call", "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                      "org.freedesktop.login1.Session", "SetBrightness", "ssu", "backlight", panel.name, str(value))


def describe(result: Result) -> str:
    """What a tool said went wrong, in one line (for a log, not for the user)."""
    return (result.err or result.out).strip().splitlines()[0] if (result.err or result.out).strip() else f"exit {result.code}"
