"""A stand-in for the machine's setup services: networks, the licence server, accounts, speaker
enrolment, model store, connectors and backup targets are all invented and held in memory.
Nothing leaves the process and nothing is created on the machine.

Try these activation keys: BLAOS-SOLO0-TEST0-00001 works; BLAOS-USED0-TEST0-00002 is "already
in use"; BLAOS-EXPRD-TEST0-00003 is expired. Anything else is not recognised.

This is the thing to replace: anything implementing `bluaos.setup.SetupSource`.
"""

from bluaos import sysinfo
from bluaos.setup import ConnectionOption, Destination, ModelPreset, Network, SetupError

GiB = 1024 ** 3

KEY_OK = "BLAOS-SOLO0-TEST0-00001"
KEY_USED = "BLAOS-USED0-TEST0-00002"
KEY_EXPIRED = "BLAOS-EXPRD-TEST0-00003"
WIFI_PASSWORD = "bluaos-wifi"


class StubSetupSource:
    def __init__(self, online: bool = False, microphone: bool = True, memory_total: int | None = None):
        self._online = online
        self._microphone = microphone
        self._memory = sysinfo.memory_bytes() if memory_total is None else memory_total
        self.record_failures: dict[int, str] = {}   # phrase index -> the error it should raise
        self.fail_connection: dict[str, str] = {}   # connection id -> the error it should raise
        self._connected: set[str] = set()
        # What was "done", so a test or demo can look.
        self.company: tuple[str, bytes | None, str | None] | None = None
        self.owner: tuple[str, str] | None = None
        self.enrolled = False
        self.preset: str | None = None
        self.destination: str | None = None
        self.activated_key: str | None = None
        self.joined: str | None = None

    def networks(self) -> list[Network]:
        return [Network("home", "Home Wi-Fi", True, 82), Network("cafe", "Corner Café", False, 55)]

    def online(self) -> bool:
        return self._online

    def join(self, network_id: str, password: str) -> None:
        network = next((n for n in self.networks() if n.id == network_id), None)
        if network is None:
            raise KeyError(network_id)
        if network.secured and password != WIFI_PASSWORD:
            raise SetupError("wrong_password")
        self._online = True
        self.joined = network_id

    def activate(self, key: str) -> str:
        if key == KEY_USED:
            raise SetupError("key_used")
        if key == KEY_EXPIRED:
            raise SetupError("key_expired")
        if key != KEY_OK:
            raise SetupError("key_invalid")
        self.activated_key = key
        return "Blu AOS Solo"

    def save_company(self, name: str, logo: bytes | None, mime: str | None) -> None:
        self.company = (name, logo, mime)

    def create_owner(self, name: str, passphrase: str) -> None:
        self.owner = (name, passphrase)

    def has_owner(self) -> bool:
        return self.owner is not None

    def check_owner(self, passphrase: str) -> bool:
        return self.owner is not None and passphrase == self.owner[1]

    def microphone(self) -> bool:
        return self._microphone

    def phrases(self) -> list[str]:
        return ["Blu, good morning.", "Blu, what needs my attention today?", "Blu, ask me before you send anything."]

    def record(self, index: int) -> None:
        if index in self.record_failures:
            raise SetupError(self.record_failures[index])

    def finish_enrolment(self) -> None:
        self.enrolled = True

    def presets(self) -> list[ModelPreset]:
        return [
            ModelPreset("compact", "Compact", "Fast and light. Good for older machines.", 3 * GiB, 2 * GiB),
            ModelPreset("balanced", "Balanced", "The everyday choice.", 7 * GiB, 6 * GiB),
            ModelPreset("quality", "Quality", "Best answers; wants a capable machine.", 14 * GiB, 12 * GiB),
        ]

    def default_preset(self) -> str:
        """The recommendation for this machine: the largest preset it can hold (else the smallest)."""
        fits = [p for p in self.presets() if self._memory is None or p.memory_bytes <= self._memory]
        return (fits[-1] if fits else self.presets()[0]).id

    def memory_total(self) -> int | None:
        return self._memory

    def apply_preset(self, preset_id: str) -> None:
        self.preset = preset_id

    def connection_options(self) -> list[ConnectionOption]:
        return [ConnectionOption(i, n, i in self._connected)
                for i, n in (("slack", "Slack"), ("mail", "Mail"), ("meta", "Meta"), ("whatsapp", "WhatsApp"))]

    def connect(self, connection_id: str) -> None:
        if connection_id in self.fail_connection:
            raise SetupError(self.fail_connection[connection_id])
        self._connected.add(connection_id)

    def destinations(self) -> list[Destination]:
        return [
            Destination("internal", "This device — Backups folder", "internal", True, True, 120 * GiB),
            Destination("usb", "Pendrive (SANDISK)", "external", True, False, 28 * GiB),
            Destination("usb-ro", "Pendrive (read-only)", "external", False, False, 8 * GiB),
        ]

    def set_destination(self, destination_id: str) -> None:
        self.destination = destination_id
