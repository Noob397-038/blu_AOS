"""Check that a built system carries what image/drivers/parts.json promises: every part's kernel modules (built
into the kernel or among its modules), its firmware files, and, for a part served by Blu AOS's driver set, that
driver in set.json (with the device, where one is named).

    python3 check-parts.py ROOT [PARTS.json]      exit 1, naming what is missing, if anything is

image/build.sh runs it once the driver set is in (stage "drivers"); the tests run it on the last built system.
"""

import glob
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def kernel_modules(root: Path) -> tuple[str, set[str]]:
    kernels = sorted(p.name for p in (root / "usr/lib/modules").iterdir() if (p / "modules.dep").exists())
    if len(kernels) != 1:
        raise SystemExit(f"check-parts.py: not one kernel in {root}/usr/lib/modules: {kernels}")
    kernel = kernels[0]
    folder = root / "usr/lib/modules" / kernel
    names = set()
    for listing in ("modules.dep", "modules.builtin"):
        for line in (folder / listing).read_text().splitlines():
            path = line.split(":", 1)[0].strip()
            if path:
                names.add(Path(path).name.split(".ko")[0].replace("-", "_"))
    return kernel, names


def check(root: Path, parts_path: Path = HERE / "parts.json") -> list[str]:
    parts = json.loads(parts_path.read_text())["parts"]
    _kernel, modules = kernel_modules(root)
    firmware = root / "usr/lib/firmware"
    drivers_set = root / "usr/lib/bluaos/drivers/set.json"
    loaded_set = json.loads(drivers_set.read_text()) if drivers_set.exists() else {"drivers": []}
    missing = []
    for part in parts:
        for module in part.get("modules", []):
            if module.replace("-", "_") not in modules:
                missing.append(f"{part['part']}: no kernel module {module}")
        for pattern in part.get("firmware", []):
            if not glob.glob(str(firmware / pattern)):
                missing.append(f"{part['part']}: no firmware {pattern}")
        wanted = part.get("set")
        if wanted:
            driver = next((d for d in loaded_set["drivers"] if d["id"] == wanted["driver"]), None)
            variant = next((v for v in (driver or {}).get("variants", []) if v["id"] == wanted["variant"]), None)
            if variant is None:
                missing.append(f"{part['part']}: no {wanted['driver']} ({wanted['variant']}) in the driver set")
            elif wanted.get("device") and wanted["device"] not in variant.get("devices", {}):
                missing.append(f"{part['part']}: the driver set's {wanted['driver']} ({wanted['variant']}) "
                               f"does not serve {wanted['device']}")
    return missing


def main(argv: list[str]) -> int:
    root = Path(argv[1])
    missing = check(root, Path(argv[2]) if len(argv) > 2 else HERE / "parts.json")
    for line in missing:
        print(f"check-parts.py: {line}", file=sys.stderr)
    if not missing:
        count = len(json.loads((Path(argv[2]) if len(argv) > 2 else HERE / "parts.json").read_text())["parts"])
        print(f"  every promised part has its drivers and firmware ({count} parts)")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
