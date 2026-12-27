"""Write a driver set's set.json (read at every start by bluaos/drivers.py), inside the system being built.

    python3 manifest.py SET_FOLDER SETTINGS.json

SETTINGS.json says what the set is (image/drivers/pc.json for ordinary PCs): its drivers, which devices each
serves and from where that list comes, and which open drivers each one replaces. This adds what can only be
read off the built modules: what each needs loaded first, and who signed it; it fails when a module is
missing, is for another kernel, or is not signed the way the settings say.
"""

import json
import subprocess
import sys
from pathlib import Path


def modinfo(path: Path, field: str) -> str:
    done = subprocess.run(["modinfo", "-F", field, str(path)], capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"manifest.py: modinfo {path}: {done.stderr.strip()}")
    return done.stdout.strip()


def nvidia_devices(listing: Path, open_only: bool) -> dict[str, str]:
    """NVIDIA's own list of the cards this driver serves (supported-gpus.json): those not left to an older
    branch, and, for the open kernel module, those marked "kernelopen"."""
    chips = json.loads(listing.read_text())["chips"]
    out: dict[str, str] = {}
    for chip in chips:
        if chip.get("legacybranch"):
            continue
        if open_only and "kernelopen" not in chip.get("features", []):
            continue
        devid = chip["devid"].lower().removeprefix("0x").zfill(4)
        if "subdevid" not in chip or devid not in out:      # a card's plain name before its makers' variants
            out.setdefault(devid, chip.get("name", ""))
    return out


def listed_devices(listing: Path) -> dict[str, str]:
    """A plain list: "VVVVDDDD Name" per line (# for comments)."""
    out = {}
    for line in listing.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        ident, _, name = line.partition(" ")
        out[ident.lower()[4:8]] = name.strip()
    return out


def main(argv: list[str]) -> int:
    folder, settings_path = Path(argv[1]), Path(argv[2])
    settings = json.loads(settings_path.read_text())
    kernel = settings["kernel"]
    drivers = []
    for driver in settings["drivers"]:
        variants = []
        for variant in driver["variants"]:
            source = variant.pop("devices_from")
            if source["kind"] == "nvidia":
                devices = nvidia_devices(Path(source["path"]), source.get("open", False))
            else:
                devices = listed_devices(settings_path.parent / source["path"])
            if not devices:
                raise SystemExit(f"manifest.py: no devices for {driver['id']} ({variant['id']})")
            modules = []
            for name in variant.pop("module_files"):
                path = folder / "modules" / variant["dir"] / name
                if not path.is_file():
                    raise SystemExit(f"manifest.py: {path} is missing")
                if modinfo(path, "vermagic").split()[0] != kernel:
                    raise SystemExit(f"manifest.py: {path} is not for {kernel}")
                signer = modinfo(path, "signer")
                if variant["signer"] not in signer:
                    raise SystemExit(f"manifest.py: {path} is signed by {signer!r}, not {variant['signer']!r}")
                depends = [d.replace("-", "_") for d in modinfo(path, "depends").split(",") if d]
                modules.append({"name": modinfo(path, "name").replace("-", "_") or path.stem.replace("-", "_"),
                                "file": name, "depends": depends, "signer": signer})
            variants.append({**variant, "devices": devices, "modules": modules})
        drivers.append({**driver, "variants": variants})
    out = {"set": settings["set"], "title": settings["title"], "kernel": kernel, "key": settings.get("key", ""),
           "drivers": drivers}
    (folder / "set.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    # The makers whose devices the set has drivers for: bluaos-drivers.service starts only on a PC that has
    # one (/usr/lib/bluaos/drivers-needed reads this without starting Python).
    (folder / "vendors").write_text("".join(sorted({d["vendor"] + "\n" for d in drivers})))
    for driver in drivers:
        for variant in driver["variants"]:
            print(f"  {driver['id']} ({variant['id']}): {len(variant['devices'])} devices, "
                  f"{len(variant['modules'])} modules, signed by {variant['modules'][0]['signer']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
