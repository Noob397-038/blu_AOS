"""Keep fakeroot's record of owners true to the files that are there:  prune-fakeroot.py STATE ROOT

fakeroot remembers each file's owner and type by its inode number. A file deleted without fakeroot
watching leaves its record behind, and a new file that gets the same inode number would inherit it (a
file would claim to be a directory, or a stranger's). Run before each stage of image/build.sh: every
record whose inode is not in ROOT any more, or is now a different kind of file, is dropped. Device
nodes made under fakeroot (they are plain files on disk) keep their records.
"""

import os
import stat
import sys


def kinds(root: str) -> dict[tuple[int, int], int]:
    """(device, inode) -> the file type of everything under root (not following links, not leaving it)."""
    found = {}
    top = os.lstat(root)
    found[(top.st_dev, top.st_ino)] = stat.S_IFMT(top.st_mode)
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            try:
                info = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            if info.st_dev != top.st_dev:
                continue
            found[(info.st_dev, info.st_ino)] = stat.S_IFMT(info.st_mode)
    return found


def prune(state: str, root: str) -> tuple[int, int]:
    there = kinds(root)
    kept, dropped = [], 0
    with open(state) as records:
        for line in records:
            fields = dict(part.split("=", 1) for part in line.strip().split(",") if "=" in part)
            try:
                key = (int(fields["dev"], 16), int(fields["ino"]))
                recorded = stat.S_IFMT(int(fields["mode"], 8))
            except (KeyError, ValueError):
                dropped += 1
                continue
            real = there.get(key)
            # A device node, socket or fifo made under fakeroot is a plain file on disk: still the same file.
            special = recorded in (stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO, stat.S_IFSOCK) and real == stat.S_IFREG
            if real is None or (real != recorded and not special):
                dropped += 1
                continue
            kept.append(line if line.endswith("\n") else line + "\n")
    with open(state + ".new", "w") as out:
        out.writelines(kept)
    os.replace(state + ".new", state)
    return len(kept), dropped


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        sys.exit(2)
    kept, dropped = prune(sys.argv[1], sys.argv[2])
    print(f"fakeroot records: {kept} kept, {dropped} no longer true dropped")
