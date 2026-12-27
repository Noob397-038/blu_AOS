"""Give one version's folder in the SSD's store what it lacks from the laptop's store (image/store.sh --to-ssd, when the
version is on the SSD already):  python3 image/store-sync.py LAPTOP_FOLDER SSD_FOLDER

Every file the laptop's folder has and the SSD's lacks (records and logs added since, a package made later) is copied,
as .part first, and read back by SHA-256 before it is named. A record that was only added to since (a CHANGES.md with
notes after what the SSD has: the SSD's copy is the whole start of the laptop's) is brought up to date the same way,
so nothing the SSD had is lost. Anything else both have that differs is said and left as it is: an image, a package
and a .sha256 are never replaced, a record changed otherwise than by adding is not, and nothing is deleted.
Exit status 1 if a file differs or did not read back; 0 when the SSD's folder now has everything the laptop's has.
"""

import hashlib
import shutil
import sys
from pathlib import Path


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def only_added_to(old: Path, new: Path) -> bool:
    """Whether `new` is `old` with something after it (and nothing of it changed)."""
    size = old.stat().st_size
    if new.stat().st_size <= size:
        return False
    with open(old, "rb") as a, open(new, "rb") as b:
        while True:
            block = a.read(1 << 20)
            if not block:
                return True
            if b.read(len(block)) != block:
                return False


def updatable(relative: Path) -> bool:
    """A record that may be brought up to date: under docs/, and not a .sha256 (an image's or a package's sum)."""
    return relative.parts[:1] == ("docs",) and not relative.name.endswith(".sha256")


def copy_checked(source: Path, target: Path) -> bool:
    """`source` to `target`, as .part first, named only once it reads back the same."""
    want = digest(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    shutil.copyfile(source, part)
    if digest(part) != want:
        part.unlink()
        return False
    part.replace(target)
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    here, there = Path(argv[1]), Path(argv[2])
    added, updated, problems = 0, 0, []
    for source in sorted(p for p in here.rglob("*") if p.is_file()):
        relative = source.relative_to(here)
        target = there / relative
        if target.exists():
            if target.is_file() and digest(target) == digest(source):
                continue
            if target.is_file() and updatable(relative) and only_added_to(target, source):
                if copy_checked(source, target):
                    updated += 1
                    print(f"brought up to date (only added to): {relative}")
                else:
                    problems.append(f"{relative}: did not read back the same: the SSD's copy left as it was")
                continue
            problems.append(f"{relative}: differs on the SSD: left as it is (nothing there is overwritten)")
            continue
        if not copy_checked(source, target):
            problems.append(f"{relative}: did not read back the same: not kept")
            continue
        added += 1
        print(f"added: {relative}")
    for problem in problems:
        print(problem, file=sys.stderr)
    changed = f"{added} added, {updated} brought up to date" if added or updated else "nothing changed"
    print(f"{there.name}: {changed}; {len(problems)} left as they are")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
