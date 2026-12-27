"""First-boot setup on a real machine: the steps that have something real to do.

    language   the shell's own preferences
    network    NetworkManager, through the same source the quick controls use
    company    the name (and logo) are kept in Blu AOS's settings folder
    owner      the name is kept, and the passphrase only as a salted scrypt hash, readable by
               this account alone
    accounts   Blu's own accounts and who the admin is, kept in Blu's vault (bluaos/accounts.py); may be skipped
    tour       a walk round the shell

The licence server, speaker enrolment, the model store, connectors and backup targets do not
exist on this machine yet, so their steps are not offered (`steps()`): the wizard never asks for
something it would have to pretend to do.
"""

import hashlib
import hmac
import json
import secrets
from pathlib import Path

from bluaos import settings, sysinfo
from bluaos.setup import Network, SetupError

STEPS = ("language", "network", "company", "owner", "accounts", "tour")
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}
LOGO_SUFFIX = {"image/png": ".png", "image/jpeg": ".jpg"}


def has_route(table: str | Path = "/proc/net/route") -> bool:
    """Whether the machine has somewhere to send what is not for its own network: a default route."""
    try:
        lines = Path(table).read_text().splitlines()[1:]
    except OSError:
        return False
    for line in lines:
        fields = line.split()
        try:
            if len(fields) > 3 and fields[1] == "00000000" and int(fields[3], 16) & 0x2:
                return True
        except ValueError:
            continue
    return False


class SystemSetupSource:
    """Implements `bluaos.setup.SetupSource` for the steps in STEPS; the others have nothing in them."""

    def __init__(self, controls=None, folder: str | Path | None = None, routes: str | Path = "/proc/net/route"):
        self._controls = controls          # a bluaos.controls.ControlsSource (the machine's radios), if it has any
        self._folder = Path(folder) if folder is not None else settings.path().parent
        self._routes = routes

    def steps(self) -> tuple[str, ...]:
        return STEPS

    # --- network ------------------------------------------------------------------------------------

    def networks(self) -> list[Network]:
        if self._controls is None:
            return []
        try:
            found = self._controls.networks()
        except Exception:
            return []
        return [Network(n.id, n.name, n.secured, round(n.strength * 100)) for n in found]

    def online(self) -> bool:
        return has_route(self._routes)

    def join(self, network_id: str, password: str) -> bool:
        """Starts joining and says so (True): `joining()` tells how it went."""
        if self._controls is None:
            raise SetupError("unreachable")
        self._controls.join(network_id, password)
        return True

    def joining(self) -> dict:
        return self._controls.joining() if self._controls is not None else {"network": "", "error": ""}

    # --- company and owner ----------------------------------------------------------------------------

    def _write(self, name: str, data: bytes, private: bool = False) -> None:
        """A setup record, whole and on the disk before setup goes on (settings.write_durably)."""
        try:
            settings.write_durably(self._folder / name, data, 0o600 if private else 0o644)
        except OSError as error:
            raise SetupError("not_saved") from error

    def save_company(self, name: str, logo: bytes | None, mime: str | None) -> None:
        logo_name = None
        if logo is not None and mime in LOGO_SUFFIX:
            logo_name = "company-logo" + LOGO_SUFFIX[mime]
            self._write(logo_name, logo)
        self._write("company.json", json.dumps({"name": name, "logo": logo_name}).encode())

    def create_owner(self, name: str, passphrase: str) -> None:
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(passphrase.encode(), salt=salt, dklen=32, **SCRYPT)
        record = {"name": name, "scheme": "scrypt", **SCRYPT, "salt": salt.hex(), "hash": digest.hex()}
        self._write("owner.json", json.dumps(record).encode(), private=True)

    def has_owner(self) -> bool:
        """Whether an owner has been made: that is whose passphrase unlocks the screen. A record that cannot be read
        (empty, or not one setup writes) is no owner: no passphrase could ever open it, and a lock nobody could open
        is worse than none (bluaos/lock.py); setup asks for the owner again."""
        try:
            record = json.loads((self._folder / "owner.json").read_text())
            return (isinstance(record, dict) and record.get("scheme") == "scrypt"
                    and len(bytes.fromhex(str(record["hash"]))) >= 16 and len(bytes.fromhex(str(record["salt"]))) >= 8)
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def check_owner(self, passphrase: str) -> bool:
        """Whether this is the owner's passphrase. Only the hash is kept, so this is all that can be asked."""
        try:
            record = json.loads((self._folder / "owner.json").read_text())
            wanted = bytes.fromhex(record["hash"])
            digest = hashlib.scrypt(passphrase.encode(), salt=bytes.fromhex(record["salt"]), dklen=len(wanted),
                                    n=int(record["n"]), r=int(record["r"]), p=int(record["p"]))
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return hmac.compare_digest(digest, wanted)

    # --- steps with no service behind them yet: nothing to offer --------------------------------------

    def activate(self, key: str) -> str:
        raise SetupError("offline")

    def microphone(self) -> bool:
        """Whether the machine has anything to hear through: what the status area goes by too."""
        if self._controls is None:
            return False
        try:
            found = self._controls.controls().get("microphone")
        except Exception:
            return False
        return found is not None and found.available and not found.missing

    def phrases(self) -> list[str]:
        return []

    def record(self, index: int) -> None:
        raise SetupError("no_microphone")

    def finish_enrolment(self) -> None:
        raise SetupError("no_microphone")

    def presets(self) -> list:
        return []

    def default_preset(self) -> str:
        return ""

    def memory_total(self) -> int | None:
        return sysinfo.memory_bytes()

    def apply_preset(self, preset_id: str) -> None:
        raise KeyError(preset_id)

    def connection_options(self) -> list:
        return []

    def connect(self, connection_id: str) -> None:
        raise KeyError(connection_id)

    def destinations(self) -> list:
        return []

    def set_destination(self, destination_id: str) -> None:
        raise KeyError(destination_id)
