"""A stand-in for the machine's radios, mixer, backlight and modem.

This is the thing to replace: anything implementing `bluaos.controls.ControlsSource`. It behaves like
a machine would: a radio that is switched off drops what it was connected to, and finds it again
when it comes back.
"""

from dataclasses import replace

from bluaos.controls import Control, ControlsError, Device, Input, Network, Output

MIN_PASSWORD = 8      # what a new secured network accepts here: anything this long
STAFF = ("staff", "staff-password")           # the one sign-in a network that asks for a username accepts here
UNLISTED = {"Back Office": "back-office-1"}   # networks that do not announce their names, and their passwords


class StubControlsSource:
    def __init__(self, cellular: bool = True, microphone: bool = True):
        self._on = {"wifi": True, "bluetooth": True, "sound": True, "microphone": False, "airplane": False,
                    "brightness": True, "cellular": cellular}
        self._level = {"sound": 0.62, "microphone": 0.7, "brightness": 0.8}
        self._cable = False                            # nothing is plugged into the wired port
        self._has_modem = cellular
        self._roaming = False
        self._network = "office"                       # the network Wi-Fi goes back to
        self._restore: list[str] | None = None
        self._networks = [
            Network("office", "Blu Office", 0.86, secured=True, known=True),
            Network("guest", "Blu Guest", 0.74, secured=False),
            Network("workshop", "Workshop 5G", 0.52, secured=True, known=True),
            Network("upstairs", "Upstairs 2.4", 0.31, secured=True),
        ]
        self._devices = [
            Device("keys", "Desk Keyboard", "keyboard", connected=True),
            Device("buds", "Studio Buds", "audio"),
            Device("phone", "Pocket Phone", "phone"),
        ]
        self._outputs = [Output("speakers", "Built-in speakers", active=True), Output("jack", "Headphones")]
        self._inputs = [Input("internal", "Built-in microphone", "built-in", active=True),
                        Input("webcam", "Desk Camera", "other")] if microphone else []
        self._found = [Device("speaker", "Kitchen Speaker", "audio", paired=False, strength=0.8),     # in range, not paired with
                       Device("pad", "Trackpad Two", "mouse", paired=False, strength=0.45),
                       Device("lock", "Door Keypad", "keyboard", paired=False, strength=0.3)]        # this one wants a code
        self._scanning = False
        self._pair_error = ""
        self.portal = False                            # the network it is on wants signing in to (a test's hand)
        self.calls: list[tuple] = []                   # everything asked of the machine, for tests

    # --- reading --------------------------------------------------------------------------------------

    def controls(self) -> dict[str, Control]:
        network = next((n for n in self._networks if n.id == self._network), None) if self._on["wifi"] else None
        device = next((d for d in self._devices if d.connected), None) if self._on["bluetooth"] else None
        return {
            "wifi": Control("wifi", on=self._on["wifi"], detail=network.name if network else "",
                            strength=network.strength if network else None, sign_in=bool(network) and self.portal),
            "bluetooth": Control("bluetooth", on=self._on["bluetooth"], detail=device.name if device else ""),
            "wired": Control("wired", on=self._cable, detail="1 Gb/s" if self._cable else "", can_change=False),
            "sound": Control("sound", on=self._on["sound"], level=self._level["sound"]),
            "microphone": (Control("microphone", on=self._on["microphone"], level=self._level["microphone"],
                                   detail=next((i.name for i in self._inputs if i.active), ""))
                           if self._inputs else Control("microphone", available=False, missing=True)),
            "airplane": Control("airplane", on=self._on["airplane"]),
            "brightness": Control("brightness", on=self._on["brightness"], level=self._level["brightness"]),
            "cellular": Control("cellular", available=self._has_modem, on=self._on["cellular"] and self._has_modem,
                                detail="Meghna Mobile" if self._on["cellular"] and self._has_modem else "",
                                strength=0.6 if self._on["cellular"] and self._has_modem else None),
        }

    def networks(self) -> list[Network]:
        if not self._on["wifi"]:
            return []
        return [replace(n, connected=n.id == self._network) for n in self._networks]

    def devices(self) -> list[Device]:
        return [replace(d, connected=d.connected and self._on["bluetooth"]) for d in self._devices]

    def outputs(self) -> list[Output]:
        return list(self._outputs)

    def inputs(self) -> list[Input]:
        return list(self._inputs)

    def nearby(self) -> list[Device]:
        return list(self._found) if self._scanning and self._on["bluetooth"] else []

    def scanning(self) -> bool:
        return self._scanning and self._on["bluetooth"]

    def pairing(self) -> dict:
        return {"device": "", "error": self._pair_error}     # here a pairing is over as soon as it is asked for

    def roaming(self) -> bool:
        return self._roaming

    def joining(self) -> dict:
        return {"network": "", "error": ""}            # here a join is over as soon as it is asked for

    def remembered(self) -> list[str] | None:
        return self._restore

    def remember(self, radios: list[str] | None) -> None:
        self._restore = radios

    # --- changing -------------------------------------------------------------------------------------

    def set_on(self, control_id: str, on: bool) -> None:
        self.calls.append(("set_on", control_id, on))
        self._on[control_id] = on

    def set_level(self, control_id: str, level: float) -> None:
        self.calls.append(("set_level", control_id, round(level, 3)))
        self._level[control_id] = level

    def join(self, network_id: str, password: str, username: str = "", hidden: bool = False) -> None:
        self.calls.append(("join", network_id) + (((username,) if username else ()) + (("hidden",) if hidden else ())))
        if hidden:                                     # a name that was typed: it is there, or it is not
            if network_id not in UNLISTED:
                raise ControlsError("not_found")
            if password != UNLISTED[network_id]:
                raise ControlsError("wrong_password")
            self._networks = [n for n in self._networks if n.id != network_id] + [
                Network(network_id, network_id, 0.5, secured=True, known=True)]
            self._network = network_id
            return
        network = next(n for n in self._networks if n.id == network_id)
        if network.enterprise and not network.known and (username, password) != STAFF:
            raise ControlsError("wrong_credentials")
        if network.secured and not network.known and len(password) < MIN_PASSWORD:
            raise ControlsError("wrong_password")
        self._networks = [replace(n, known=True) if n.id == network_id else n for n in self._networks]
        self._network = network_id

    def add_network(self, network: Network) -> None:
        """Bring another network into range (a test's hand)."""
        self._networks.append(network)

    def leave(self, network_id: str) -> None:
        self.calls.append(("leave", network_id))
        self._network = ""

    def set_connected(self, device_id: str, connected: bool) -> None:
        self.calls.append(("set_connected", device_id, connected))
        self._devices = [replace(d, connected=connected) if d.id == device_id else d for d in self._devices]

    def choose_output(self, output_id: str) -> None:
        self.calls.append(("choose_output", output_id))
        self._outputs = [replace(o, active=o.id == output_id) for o in self._outputs]

    def choose_input(self, input_id: str) -> None:
        self.calls.append(("choose_input", input_id))
        chosen = input_id or (self._inputs[0].id if self._inputs else "")
        self._inputs = [replace(i, active=i.id == chosen) for i in self._inputs]

    def plug(self, cable: bool) -> None:
        """Put a network cable in, or pull it out (a test's hand: nothing in the shell does this)."""
        self._cable = cable

    def scan(self, on: bool) -> None:
        self.calls.append(("scan", on))
        self._scanning = on
        if on:
            self._pair_error = ""

    def pair(self, device_id: str) -> None:
        self.calls.append(("pair", device_id))
        device = next(d for d in self._found if d.id == device_id)
        if device.kind == "keyboard":                  # it shows a code to type, and nothing here can ask for one yet
            self._pair_error = "pair_refused"
            return
        self._pair_error = ""
        self._found = [d for d in self._found if d.id != device_id]
        self._devices.append(replace(device, paired=True, connected=True, strength=None))

    def forget(self, device_id: str) -> None:
        self.calls.append(("forget", device_id))
        self._devices = [d for d in self._devices if d.id != device_id]

    def set_roaming(self, on: bool) -> None:
        self.calls.append(("set_roaming", on))
        self._roaming = on
