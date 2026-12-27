"""First-boot setup: the one-time walk through everything a new Blu AOS machine needs.

`SetupService` holds the rules over a `SetupSource` the real system will implement (network
manager, licence server, account database, speaker enrolment, model store, connectors, backup
targets). It runs once: finishing writes a flag to the settings file, and the shell shows the
wizard only while that flag is absent (or when started with --setup).

The rules worth stating:

  * a step is done only when its own work is, and `next()` refuses to leave one that isn't;
  * "Connections" and the tour are the only things that may be skipped outright. Activation
    and the network have an explicit "carry on without" path, recorded as such, so a failure
    is never a dead end; voice enrolment may only be passed over when there is no microphone;
  * a secret (an activation key, the owner's passphrase) is handed to the source and not kept,
    and never appears in what the service returns;
  * a model preset must fit the machine's memory; a backup destination must be writable.
"""

import base64
import binascii
import re
from dataclasses import dataclass
from typing import Protocol

from bluaos import settings

COMPLETE_SETTING = "setup_complete"
OWNER_SETTING = "owner_name"

STEPS = ("language", "network", "activation", "company", "owner", "voice", "model",
         "connections", "accounts", "backup", "tour")
REQUIRED = ("language", "network", "activation", "company", "owner", "voice", "model", "backup")
CONFIRMABLE = ("language", "connections", "accounts", "tour")   # steps with nothing to do but be passed
# "accounts": Blu's own accounts and who the admin is (bluaos/accounts.py), set on the step's page through the bridge and
# kept in Blu's vault; it may be skipped (Siam, 4 Nov 2026): Settings › Accounts has the same, at any time.

MIN_PASSPHRASE = 10
MAX_NAME = 80
MAX_LOGO_BYTES = 512 * 1024
KEY_PATTERN = re.compile(r"^[A-Z0-9]{5}(-[A-Z0-9]{5}){3}$")
_LOGO_MAGIC = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
_DATA_URL = re.compile(r"^data:(image/[a-z+.-]+);base64,([A-Za-z0-9+/=\s]+)$")


class SetupError(Exception):
    """A refusal from the source; `code` is what the screen words (setup.error.<code>)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Network:
    id: str
    name: str
    secured: bool
    signal: int             # 0-100


@dataclass(frozen=True)
class ModelPreset:
    id: str
    name: str
    description: str
    disk_bytes: int
    memory_bytes: int


@dataclass(frozen=True)
class ConnectionOption:
    id: str
    name: str
    connected: bool = False


@dataclass(frozen=True)
class Destination:
    id: str
    name: str
    kind: str               # "internal", "external" or "network"
    writable: bool
    same_device: bool       # on the disk Blu runs from: won't survive that disk failing
    free_bytes: int | None


class SetupSource(Protocol):
    """What the real system implements. Methods raise SetupError(code) on a refusal and KeyError
    for an id that isn't there."""

    def networks(self) -> list[Network]: ...
    def online(self) -> bool: ...
    def join(self, network_id: str, password: str) -> None: ...
    def activate(self, key: str) -> str: ...                       # returns the plan's name
    def save_company(self, name: str, logo: bytes | None, mime: str | None) -> None: ...
    def create_owner(self, name: str, passphrase: str) -> None: ...
    # The owner's passphrase is the device password: what unlocks the screen (bluaos.lock.OwnerSource).
    def has_owner(self) -> bool: ...
    def check_owner(self, passphrase: str) -> bool: ...
    def microphone(self) -> bool: ...
    def phrases(self) -> list[str]: ...
    def record(self, index: int) -> None: ...                      # one phrase; may be refused
    def finish_enrolment(self) -> None: ...
    def presets(self) -> list[ModelPreset]: ...
    def default_preset(self) -> str: ...
    def memory_total(self) -> int | None: ...
    def apply_preset(self, preset_id: str) -> None: ...
    def connection_options(self) -> list[ConnectionOption]: ...
    def connect(self, connection_id: str) -> None: ...
    def destinations(self) -> list[Destination]: ...
    def set_destination(self, destination_id: str) -> None: ...


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


def is_complete() -> bool:
    return settings.get(COMPLETE_SETTING) is True


def parse_logo(data_url: str) -> tuple[bytes, str] | str:
    """(bytes, mime) for a usable logo, else the error code. Only PNG and JPEG: an SVG can carry
    script, and the bytes must really be the image they claim to be."""
    match = _DATA_URL.match(data_url or "")
    if not match:
        return "logo_unreadable"
    mime = match.group(1)
    if mime not in _LOGO_MAGIC:
        return "logo_type"
    try:
        raw = base64.b64decode(re.sub(r"\s", "", match.group(2)), validate=True)
    except (binascii.Error, ValueError):
        return "logo_unreadable"
    if len(raw) > MAX_LOGO_BYTES:
        return "logo_too_large"
    if not raw.startswith(_LOGO_MAGIC[mime]):
        return "logo_unreadable"
    return raw, mime


class SetupService:
    def __init__(self, source: SetupSource):
        self._source = source
        # The steps this machine can really carry out: all of them, unless the source says which.
        have = getattr(source, "steps", None)
        self._steps = tuple(s for s in STEPS if have is None or s in have())
        self._required = tuple(s for s in REQUIRED if s in self._steps)
        self._join_error: str | None = None
        self._index = 0
        self._done: set[str] = set()
        self._outcome: dict[str, str] = {}
        self._company = ""
        self._has_logo = False
        self._owner = ""
        self._samples: set[int] = set()
        self._chosen_model: str | None = None
        self._chosen_backup: str | None = None
        self._backup_warning: str | None = None
        self._plan = ""

    # --- reading -------------------------------------------------------------

    @property
    def current(self) -> str:
        return self._steps[self._index]

    def _settle_network(self) -> None:
        """See how a join that was left to finish by itself went; and a machine that is on a
        network already (by cable, say) has nothing left to do on this step."""
        if "network" not in self._steps:
            return
        if self._outcome.get("network") == "joining":
            state = self._source.joining()
            if state.get("network"):
                return                                    # still at it
            del self._outcome["network"]
            if state.get("error"):
                self._join_error = state["error"]
                return
        if "network" not in self._done and self._source.online():
            self._done.add("network")
            self._outcome["network"] = "online"

    def _data(self) -> dict:
        self._settle_network()
        source = self._source
        makers = {
            "network": lambda: {
                "online": source.online(),
                "networks": [{"id": n.id, "name": n.name, "secured": n.secured, "signal": n.signal}
                             for n in source.networks()],
                "outcome": self._outcome.get("network"),
                "joining": self._outcome.get("network") == "joining", "error": self._join_error,
            },
            "activation": lambda: {"outcome": self._outcome.get("activation"), "plan": self._plan,
                                   "online": source.online()},
            "company": lambda: {"name": self._company, "has_logo": self._has_logo},
            "owner": lambda: {"created": "owner" in self._done, "name": self._owner},
            "voice": lambda: {"microphone": source.microphone(), "phrases": source.phrases(),
                              "accepted": sorted(self._samples), "outcome": self._outcome.get("voice")},
            "model": lambda: {"presets": [{"id": p.id, "name": p.name, "description": p.description,
                                           "disk_bytes": p.disk_bytes, "memory_bytes": p.memory_bytes}
                                          for p in source.presets()],
                              "default": source.default_preset(), "chosen": self._chosen_model,
                              "memory_total": source.memory_total()},
            "connections": lambda: {"options": [{"id": c.id, "name": c.name, "connected": c.connected}
                                                for c in source.connection_options()]},
            "backup": lambda: {"destinations": [{"id": d.id, "name": d.name, "kind": d.kind, "writable": d.writable,
                                                 "same_device": d.same_device, "free_bytes": d.free_bytes}
                                                for d in source.destinations()],
                               "chosen": self._chosen_backup, "warning": self._backup_warning},
        }
        return {step: make() for step, make in makers.items() if step in self._steps}

    def snapshot(self) -> dict:
        data = self._data()                 # first: it settles what the machine did by itself
        return {
            "ok": True,
            "current": self.current,
            "index": self._index,
            "steps": [{"id": s, "done": s in self._done, "required": s in self._required, "current": s == self.current}
                      for s in self._steps],
            "can_finish": all(s in self._done for s in self._required),
            "data": data,
        }

    # --- moving --------------------------------------------------------------

    def next(self) -> dict:
        self._settle_network()
        step = self.current
        if step in self._required and step not in self._done:
            return {**_fail("step_incomplete"), "step": step}
        if self._index == len(self._steps) - 1:
            return _fail("last_step")
        self._index += 1
        return {"ok": True, "current": self.current}

    def back(self) -> dict:
        if self._index == 0:
            return _fail("first_step")
        self._index -= 1
        return {"ok": True, "current": self.current}

    def confirm(self, step: str) -> dict:
        """Pass a step that has nothing to do but be passed (and so can't be wrong)."""
        if step not in CONFIRMABLE:
            return _fail("not_confirmable")
        self._done.add(step)
        return {"ok": True}

    # --- network and activation ----------------------------------------------

    def join_network(self, network_id: str, password: str = "") -> dict:
        network = next((n for n in self._source.networks() if n.id == network_id), None)
        if network is None:
            return _fail("not_found")
        if network.secured and not password:
            return _fail("password_required")
        self._join_error = None
        try:
            pending = self._source.join(network_id, password)
        except SetupError as error:
            return _fail(error.code)
        if pending:                     # the machine is still joining: the snapshot says how it went
            self._outcome["network"] = "joining"
            return {"ok": True, "pending": True}
        self._done.add("network")
        self._outcome["network"] = "online"
        return {"ok": True}

    def continue_offline(self) -> dict:
        """No network to join (or none wanted): carry on, knowing activation will have to wait."""
        if self._source.online():
            self._done.add("network")
            self._outcome["network"] = "online"
            return {"ok": True}
        self._done.add("network")
        self._outcome["network"] = "offline"
        return {"ok": True}

    def activate(self, key: str) -> dict:
        key = (key or "").strip().upper()
        if not KEY_PATTERN.match(key):
            return _fail("key_malformed")
        if not self._source.online():
            return _fail("offline")
        try:
            self._plan = self._source.activate(key)
        except SetupError as error:
            return _fail(error.code)
        self._done.add("activation")
        self._outcome["activation"] = "activated"
        return {"ok": True, "plan": self._plan}

    def skip_activation(self) -> dict:
        """Carry on unactivated. The Control Panel's licence tab will say so until it is done."""
        if "activation" in self._done and self._outcome.get("activation") == "activated":
            return _fail("invalid_state")
        self._done.add("activation")
        self._outcome["activation"] = "skipped"
        return {"ok": True}

    # --- company and owner ---------------------------------------------------

    def set_company(self, name: str, logo_data_url: str = "") -> dict:
        name = " ".join((name or "").split())
        if not name:
            return _fail("name_required")
        if len(name) > MAX_NAME:
            return _fail("name_too_long")
        logo, mime = None, None
        if logo_data_url:
            parsed = parse_logo(logo_data_url)
            if isinstance(parsed, str):
                return _fail(parsed)
            logo, mime = parsed
        try:
            self._source.save_company(name, logo, mime)
        except SetupError as error:
            return _fail(error.code)
        self._company, self._has_logo = name, logo is not None
        self._done.add("company")
        return {"ok": True}

    def create_owner(self, name: str, passphrase: str, confirm: str) -> dict:
        if "owner" in self._done:
            return _fail("already_created")
        name = " ".join((name or "").split())
        if not name:
            return _fail("name_required")
        if len(name) > MAX_NAME:
            return _fail("name_too_long")
        if len(passphrase or "") < MIN_PASSPHRASE:
            return _fail("passphrase_short")
        if passphrase != confirm:
            return _fail("passphrase_mismatch")
        try:
            self._source.create_owner(name, passphrase)
        except SetupError as error:
            return _fail(error.code)
        self._owner = name
        self._done.add("owner")
        return {"ok": True}

    # --- voice ---------------------------------------------------------------

    def record_phrase(self, index: int) -> dict:
        phrases = self._source.phrases()
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(phrases):
            return _fail("not_found")
        if not self._source.microphone():
            return _fail("no_microphone")
        try:
            self._source.record(index)
        except SetupError as error:
            return _fail(error.code)
        self._samples.add(index)
        if len(self._samples) == len(phrases):
            try:
                self._source.finish_enrolment()
            except SetupError as error:
                self._samples.discard(index)
                return _fail(error.code)
            self._done.add("voice")
            self._outcome["voice"] = "enrolled"
        return {"ok": True, "accepted": len(self._samples), "needed": len(phrases)}

    def restart_voice(self) -> dict:
        if self._outcome.get("voice") == "enrolled":
            return _fail("invalid_state")
        self._samples.clear()
        return {"ok": True}

    def skip_voice(self) -> dict:
        """Only when there is no microphone to enrol with; otherwise the voice is required."""
        if self._source.microphone():
            return _fail("microphone_present")
        self._done.add("voice")
        self._outcome["voice"] = "no_microphone"
        return {"ok": True}

    # --- model, connections, backup ------------------------------------------

    def choose_model(self, preset_id: str) -> dict:
        """`"default"` takes the recommended preset; anything else is an advanced choice."""
        chosen = self._source.default_preset() if preset_id == "default" else preset_id
        preset = next((p for p in self._source.presets() if p.id == chosen), None)
        if preset is None:
            return _fail("not_found")
        memory = self._source.memory_total()
        if memory is not None and preset.memory_bytes > memory:
            return _fail("insufficient_memory")
        try:
            self._source.apply_preset(preset.id)
        except SetupError as error:
            return _fail(error.code)
        self._chosen_model = preset.id
        self._done.add("model")
        return {"ok": True, "preset": preset.id}

    def connect(self, connection_id: str) -> dict:
        option = next((c for c in self._source.connection_options() if c.id == connection_id), None)
        if option is None:
            return _fail("not_found")
        if option.connected:
            return _fail("invalid_state")
        if not self._source.online():
            return _fail("offline")
        try:
            self._source.connect(connection_id)
        except SetupError as error:
            return _fail(error.code)
        return {"ok": True}

    def choose_backup(self, destination_id: str) -> dict:
        destination = next((d for d in self._source.destinations() if d.id == destination_id), None)
        if destination is None:
            return _fail("not_found")
        if not destination.writable:
            return _fail("not_writable")   # e.g. an external drive mounted read-only
        try:
            self._source.set_destination(destination_id)
        except SetupError as error:
            return _fail(error.code)
        self._chosen_backup = destination_id
        self._backup_warning = "same_device" if destination.same_device else None
        self._done.add("backup")
        return {"ok": True, "warning": self._backup_warning}

    # --- finishing -----------------------------------------------------------

    def finish(self) -> dict:
        self._settle_network()
        missing = [s for s in self._required if s not in self._done]
        if missing:
            return {**_fail("step_incomplete"), "step": missing[0]}
        settings.put(OWNER_SETTING, self._owner)    # the shell's top bar names its owner
        if not settings.put(COMPLETE_SETTING, True):
            return _fail("not_saved")   # the wizard would just run again; say so rather than loop quietly
        return {"ok": True}
