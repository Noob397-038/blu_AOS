"""The drivers a PC may need beyond Linux's own: picked for the hardware at every start, on the installer
pendrive and on the installed machine alike.

    python3 -m bluaos.drivers boot     bluaos-drivers.service, once the system has found its devices
    python3 -m bluaos.drivers show     what this start chose (or would choose), as JSON

Which drivers there are, and for which devices, is the image's driver set: /usr/lib/bluaos/drivers/set.json
and the modules beside it (built by image/drivers/pc.sh for ordinary PCs; Blu's own machines will have a set
of their own). This program knows no driver by name: it reads the set.

For every PCI device the set lists a driver for, it decides:
  - a driver whose open counterpart is not enough is used: NVIDIA's own for an NVIDIA card that draws the
    main screen, Broadcom's wl for the Wi-Fi cards Linux has no working driver for;
  - otherwise Linux's own driver keeps the device ("open"): an NVIDIA card too old for NVIDIA's driver, or
    the second chip of a laptop whose Intel or AMD graphics draw the screen (nouveau switches it off when
    it is not needed, which NVIDIA's driver does not do on older cards);
  - a driver signed only with Blu AOS's own key, on a PC started with Secure Boot that has not accepted that
    key yet, is not tried ("needs-key"): the kernel would refuse it. The installer asks the PC to accept the
    key (the one-time confirmation at the next start, see bluaos/installer).

The modules of the set are not among the kernel's own, so nothing loads them by itself. What was chosen is
kept in /etc/modprobe.d/bluaos-drivers.conf (on State): where the modules are, and the open drivers they
replace kept off, so that from the very start the open driver never takes those devices. This runs only
once the system has found its devices (it must never hold that back: the disk's volumes wait for it), and
loads the chosen drivers then. When the hardware changed (a disk moved to another PC, a card added), the
new choice is written at once, and takes the device then if Linux's own driver has not, else from the next
start ("next-start"). The installer writes the choice onto the new disk, so its first start is right.
"""

import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

SET = Path("/usr/lib/bluaos/drivers")
CONFIG = Path("/etc/modprobe.d/bluaos-drivers.conf")
STATUS = Path("/run/bluaos/drivers.json")
SECURE_BOOT = "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
MOK_LIST = "MokListRT-605dab50-e046-4300-abb6-3dd810dd8b23"
MODPROBE = "/usr/sbin/modprobe"
INSMOD = "/usr/sbin/insmod"
CONFIGURED = ("chosen", "needs-key")      # what the modprobe config is written for


@dataclass(frozen=True)
class Device:
    slot: str               # 0000:01:00.0
    vendor: str             # 10de, four hex digits
    device: str             # 1c8d
    cls: str                # 030000
    main: bool = False      # the graphics chip the PC started on (it draws the main screen)
    driver: str = ""        # the kernel driver it has now, if any


@dataclass
class Choice:
    driver: str             # the set's driver id ("nvidia", "wl")
    kind: str               # graphics, wifi
    device: str             # the PCI slot
    name: str               # what the device is called
    state: str              # chosen (not tried yet), loaded, failed, next-start, needs-key, open
    variant: str = ""       # which build of the driver ("open", "closed")
    reason: str = ""        # for "open": why Linux's own driver keeps it
    detail: str = ""        # for "failed": what the kernel said; for "next-start": who has the device now
    replaces: list[str] = field(default_factory=list)
    bound: str = ""         # the kernel driver the device has now


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def load_set(folder: Path = SET) -> dict | None:
    try:
        data = json.loads((folder / "set.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("drivers"), list) else None


def devices(root: Path = Path("/")) -> list[Device]:
    found = []
    bus = root / "sys/bus/pci/devices"
    for entry in sorted(bus.iterdir()) if bus.is_dir() else []:
        vendor, device = _read(entry / "vendor").lower(), _read(entry / "device").lower()
        if not vendor.startswith("0x") or not device.startswith("0x"):
            continue
        link = entry / "driver"
        found.append(Device(slot=entry.name, vendor=vendor[2:], device=device[2:],
                            cls=_read(entry / "class").lower().removeprefix("0x"),
                            main=_read(entry / "boot_vga") == "1",
                            driver=os.path.basename(os.readlink(link)) if link.is_symlink() else ""))
    return found


def secure_boot(root: Path = Path("/")) -> bool | None:
    """True when the PC started with Secure Boot on; None when it did not start the UEFI way at all."""
    try:
        data = (root / "sys/firmware/efi/efivars" / SECURE_BOOT).read_bytes()
    except OSError:
        return None if not (root / "sys/firmware/efi").is_dir() else False
    return len(data) >= 5 and data[4] == 1          # four bytes of attributes, then the value


def key_enrolled(certificate: bytes, root: Path = Path("/")) -> bool:
    """Whether the PC has accepted this key (it is in the list shim hands the kernel at every start)."""
    if not certificate:
        return False
    for place in (root / "sys/firmware/efi/mok-variables/MokListRT", root / "sys/firmware/efi/efivars" / MOK_LIST):
        try:
            if certificate in place.read_bytes():
                return True
        except OSError:
            continue
    return False


def _draws_main_screen(device: Device, everything: list[Device]) -> bool:
    if device.main:
        return True
    screens = [d for d in everything if d.cls.startswith("03")]
    return not any(d.main for d in screens) and screens == [device]


def choose(drivers_set: dict, found: list[Device], secure: bool | None, enrolled: bool) -> list[Choice]:
    """What each listed device gets. Pure: everything it looks at is passed in."""
    choices: list[Choice] = []
    for driver in drivers_set.get("drivers", []):
        mine = [d for d in found if d.vendor == driver.get("vendor") and d.cls[:4] in driver.get("classes", [])]
        served = []
        for device in mine:
            variants = [v for v in driver.get("variants", []) if device.device in v.get("devices", {})]
            name = next((v["devices"][device.device] for v in variants), "") or f'{driver.get("vendor")}:{device.device}'
            base = dict(driver=driver["id"], kind=driver.get("kind", ""), device=device.slot, name=name,
                        bound=device.driver)
            if variants:
                served.append((device, variants, base))
            else:
                choices.append(Choice(**base, state="open", reason="not-supported"))
        # A graphics driver of this kind is used when one of its cards draws the main screen; then it takes all
        # of them (two cards in one desktop). A card beside the Intel or AMD graphics that draw the screen (a
        # laptop's second chip, a desktop card with the monitor on the processor's graphics) gets it only from a
        # build that may take a second chip (NVIDIA's open module, GeForce 16/20 and newer: it powers the card
        # down when idle, and Blu Engine computes on it); an older one stays with Linux's own driver, which
        # switches it off.
        if driver.get("when") == "main-screen" and not any(_draws_main_screen(d, found) for d, _, _ in served):
            kept = []
            for device, variants, base in served:
                second = [v for v in variants if v.get("second_chip")]
                if second:
                    kept.append((device, second, base))
                else:
                    choices.append(Choice(**base, state="open", reason="second-chip"))
            served = kept
        picked = served
        if not picked:
            continue
        # One build of a driver for all its devices: the first in the set's order that serves every one.
        order = [v["id"] for v in driver.get("variants", [])]
        common = [vid for vid in order if all(vid in [v["id"] for v in variants] for _, variants, _ in picked)]
        variant_id = common[0] if common else picked[0][1][0]["id"]
        variant = next(v for v in driver["variants"] if v["id"] == variant_id)
        needs_key = variant.get("signed_by") == "bluaos" and secure is True and not enrolled
        for device, variants, base in picked:
            if variant_id not in [v["id"] for v in variants]:
                choices.append(Choice(**base, state="open", reason="not-supported"))
                continue
            choices.append(Choice(**base, state="needs-key" if needs_key else "chosen", variant=variant_id,
                                  replaces=list(driver.get("replaces", []))))
    return choices


def _variant(drivers_set: dict, driver_id: str, variant_id: str) -> tuple[dict, dict]:
    driver = next(d for d in drivers_set["drivers"] if d["id"] == driver_id)
    return driver, next(v for v in driver["variants"] if v["id"] == variant_id)


def modprobe_config(drivers_set: dict, choices: list[Choice], folder: Path = SET) -> str:
    """/etc/modprobe.d/bluaos-drivers.conf for these choices: where the chosen modules are, their options,
    and the open drivers they replace kept off. Empty when nothing is chosen (then there is no file)."""
    lines = []
    done = set()
    for choice in choices:
        if choice.state not in CONFIGURED or (choice.driver, choice.variant) in done:
            continue
        done.add((choice.driver, choice.variant))
        driver, variant = _variant(drivers_set, choice.driver, choice.variant)
        lines.append(f'# {driver.get("name", driver["id"])} ({variant["id"]}), for {choice.name}')
        for replaced in driver.get("replaces", []):
            lines.append(f"blacklist {replaced}")
        for module in variant.get("modules", []):
            path = folder / "modules" / variant["dir"] / module["file"]
            needs = " ".join(module.get("depends", []))
            first = f"{MODPROBE} -a {needs} && " if needs else ""
            lines.append(f'install {module["name"]} {first}{INSMOD} {path} $CMDLINE_OPTS')
        for module, options in sorted(driver.get("options", {}).items()):
            lines.append(f"options {module} {options}")
    if not lines:
        return ""
    header = ("# Written by bluaos-drivers (bluaos/drivers.py) for this PC's hardware, and again whenever that"
              " changes.")
    return "\n".join([header, *lines]) + "\n"


def _run(argv: list[str]) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)
    return done.returncode, (done.stderr or done.stdout).strip()


def load(drivers_set: dict, choices: list[Choice], runner=_run) -> None:
    """Load the chosen drivers (their install lines in the modprobe config find the files). A device that
    Linux's own driver already has keeps it until the next start: taking a screen or a network card away
    from a running driver is not safe."""
    tried: dict[str, tuple[int, str]] = {}
    for choice in choices:
        if choice.state != "chosen":
            continue
        driver, variant = _variant(drivers_set, choice.driver, choice.variant)
        ours = {m["name"] for m in variant.get("modules", [])} | {choice.driver}
        if choice.bound and choice.bound.replace("-", "_") not in ours:
            choice.state, choice.detail = "next-start", choice.bound
            continue
        if choice.driver not in tried:
            code, said = 0, ""
            for module in driver.get("load", []):
                code, said = runner([MODPROBE, module])
                if code != 0:
                    break
            tried[choice.driver] = (code, said)
        code, said = tried[choice.driver]
        choice.state = "loaded" if code == 0 else "failed"
        choice.detail = "" if code == 0 else said[-400:]


def status(drivers_set: dict | None, choices: list[Choice], secure: bool | None) -> dict:
    return {"set": (drivers_set or {}).get("set", ""), "secure_boot": secure,
            "choices": [asdict(c) for c in choices]}


def decide(root: Path = Path("/"), folder: Path = SET) -> tuple[dict | None, list[Choice], bool | None]:
    drivers_set = load_set(folder)
    secure = secure_boot(root)
    if drivers_set is None:
        return None, [], secure
    certificate = b""
    if drivers_set.get("key"):
        try:
            certificate = (folder / drivers_set["key"]).read_bytes()
        except OSError:
            pass
    return drivers_set, choose(drivers_set, devices(root), secure, key_enrolled(certificate, root)), secure


def keep_config(text: str, config: Path = CONFIG) -> bool:
    """Write the modprobe config (or take it away when there is nothing in it); True if it changed."""
    try:
        old = config.read_text()
    except OSError:
        old = ""
    if old == text:
        return False
    if text:
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(text)
    else:
        config.unlink(missing_ok=True)
    return True


def boot(root: Path = Path("/"), folder: Path = SET, config: Path = CONFIG, out: Path = STATUS, runner=_run) -> dict:
    drivers_set, choices, secure = decide(root, folder)
    if drivers_set is not None:
        if keep_config(modprobe_config(drivers_set, choices, folder), config):
            print("bluaos-drivers: the choice changed and is kept for the next starts", flush=True)
        load(drivers_set, choices, runner)
    result = status(drivers_set, choices, secure)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n")
    for choice in choices:
        what = f"{choice.driver} ({choice.variant})" if choice.variant else f"Linux's own driver ({choice.reason})"
        print(f"bluaos-drivers: {choice.device} {choice.name}: {what}: {choice.state}"
              + (f": {choice.detail}" if choice.detail else ""), flush=True)
    if drivers_set is None:
        print("bluaos-drivers: this image has no driver set", flush=True)
    return result


def config_for_disk(root: Path = Path("/"), folder: Path = SET) -> str:
    """The modprobe config the installer writes onto the new disk: this PC's choice, so that the installed
    system's first start has it from the very beginning."""
    drivers_set, choices, _ = decide(root, folder)
    return modprobe_config(drivers_set, choices, folder) if drivers_set is not None else ""


def read_status(out: Path = STATUS) -> dict:
    try:
        data = json.loads(out.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else "show"
    if command == "boot":
        try:
            boot()
        except Exception as error:          # the machine starts anyway, with Linux's own drivers
            print(f"bluaos-drivers: {error!r}", file=sys.stderr, flush=True)
        return 0
    if command == "show":
        current = read_status()
        if not current:
            drivers_set, choices, secure = decide()
            current = status(drivers_set, choices, secure)
        print(json.dumps(current, indent=2))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
