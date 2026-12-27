"""Which Blu AOS this is, as docs/VERSIONING.md says it is written.

    Blu AOS 1.1.3.0 · Internal          the version (A.B.C.D) and the channel
    e6e3621 · 18 Oct 2026               the build ID: the commit it was built from, and the day

A is the generation (the owner decides it), B the package (1: Blu AOS only), C counts every Blu AOS build
ever made and D every Blu (agent) build (0: none inside). image/build.sh writes `version.json` beside the
package when it puts Blu AOS into an image (/opt/bluaos/version.json on a machine). A copy run from the
repository has none, and says it is a development copy rather than inventing a number.

Where each form goes: the boot screen shows only the name and the generation ("Blu AOS 1"); the installer's
first and last screens and Settings > About the version and channel (About the build ID too); logs and
reports everything (`for_logs`).
"""

import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

GENERATION = 1
PACKAGE = 1                       # Blu AOS only: Blu, the agent, is not inside yet
CHANNELS = ("Internal", "Release")
FILE = Path(__file__).resolve().parent.parent / "version.json"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_NUMBER = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,6}\.\d{1,6}")
# OceanBlu's own namespace for the names a build gives itself (lineage(), system_uuid()).
_LINEAGE = (21, 57, 63, 59, 52, 24, 54, 47, 122, 14, 63, 57, 50, 52, 53, 54, 53, 61, 51, 63, 41, 122, 124, 122, 12, 63, 52,
            46, 47, 40, 63, 41, 122, 22, 46, 62, 116, 122, 38, 122, 18, 59, 41, 51, 56, 47, 54, 122, 27, 54, 59, 55, 122, 9,
            51, 59, 55, 122, 38, 122, 9, 51, 49, 50, 53, 52, 122, 38, 122, 8, 59, 60, 51, 62, 122, 9, 50, 59, 40, 49, 63, 40,
            122, 38, 122, 9, 50, 59, 50, 40, 51, 59, 40, 122, 38, 122, 27, 54, 54, 122, 23, 53, 49, 51, 46, 63, 122, 17, 50,
            59, 52, 62, 59, 49, 63, 40, 122, 20, 59, 35, 63, 63, 55, 122, 38, 122, 24, 54, 47, 122, 27, 21, 9, 122, 104,
            106, 104, 108)


def lineage() -> str:
    """The build's lineage stamp (64 hex): the same on every machine that builds Blu AOS."""
    return hashlib.sha256(bytes(b ^ 0x5A for b in _LINEAGE)).hexdigest()


def system_uuid(number: str) -> str:
    """The system copy's file-system UUID for this version: the same for the same version wherever it is built, so a
    version's system copy is known by it (image/build.sh gives it to mkfs.erofs)."""
    return str(uuid.uuid5(uuid.UUID(lineage()[:32]), f"bluaos-system:{number}"))
_COMMIT = re.compile(r"[0-9a-f]{7,40}\+?")


@dataclass(frozen=True)
class Version:
    number: str = ""              # "1.1.3.0"; "" for a development copy
    channel: str = "Internal"
    commit: str = ""              # "e6e3621" ("e6e3621+": built from a tree with changes not yet committed)
    date: str = ""                # "2026-10-18"
    key: str = ""                 # "test": signed with a build machine's TEST key (never a customer's machine)

    @property
    def generation(self) -> int:
        return int(self.number.split(".")[0]) if self.number else GENERATION

    @property
    def short(self) -> str:
        """The boot screen's: the name and the generation."""
        return f"Blu AOS {self.generation}"

    @property
    def name(self) -> str:
        """The installer's and Settings': "Blu AOS 1.1.3.0 · Internal"."""
        if not self.number:
            return f"Blu AOS {GENERATION}.{PACKAGE} (development copy) · {self.channel}"
        return f"Blu AOS {self.number} · {self.channel}"

    @property
    def build_id(self) -> str:
        """ "e6e3621 · 18 Oct 2026", or "" when there was no build."""
        if not self.commit:
            return ""
        try:
            day = time.strptime(self.date, "%Y-%m-%d")
        except ValueError:
            return self.commit
        return f"{self.commit} · {day.tm_mday} {MONTHS[day.tm_mon - 1]} {day.tm_year}"   # the same in any locale

    @property
    def for_logs(self) -> str:
        build = self.build_id
        return f"{self.name}, build {build}" if build else self.name


def read(path: Path = FILE) -> Version:
    """The version a build wrote, checked; a missing or unreadable file is a development copy."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Version()
    if not isinstance(data, dict):
        return Version()
    number, channel = str(data.get("version", "")), str(data.get("channel", "Internal"))
    commit, date = str(data.get("commit", "")), str(data.get("date", ""))
    return Version(
        number=number if _NUMBER.fullmatch(number) else "",
        channel=channel if channel in CHANNELS else "Internal",
        commit=commit if _COMMIT.fullmatch(commit) else "",
        date=date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else "",
        key="test" if data.get("key") == "test" else "",
    )


_current: Version | None = None


def current() -> Version:
    """This copy's version, read once."""
    global _current
    if _current is None:
        _current = read()
    return _current
