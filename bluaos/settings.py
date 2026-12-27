"""Settings that survive a restart: one small JSON file in the user's config directory."""

import json
import os
from pathlib import Path
from typing import Any


def path() -> Path:
    override = os.environ.get("BLUAOS_CONFIG_DIR")
    if override:
        return Path(override) / "settings.json"
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "bluaos" / "settings.json"


def _load() -> dict[str, Any]:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def get(key: str, default: Any = None) -> Any:
    return _load().get(key, default)


def write_durably(target: Path, data: bytes, mode: int = 0o644) -> None:
    """`data` as the whole of `target`, kept through a power cut: a new file beside it, written and flushed to the disk,
    renamed over the old one, and the folder flushed too. Until the rename the old file is there, whole; after it,
    the new one. (An unflushed write is lost in the 30 seconds before the kernel writes it: 1.2.31.7's VM test lost an
    owner record that way when blu2 shut down a minute after setup made it.) Raises OSError."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    handle = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(scratch, mode)
        os.replace(scratch, target)
    except OSError:
        scratch.unlink(missing_ok=True)
        raise
    folder = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def put(key: str, value: Any) -> bool:
    """Store one setting. Returns False if it could not be written (the shell carries on)."""
    data = _load()
    data[key] = value
    try:
        write_durably(path(), json.dumps(data, indent=2).encode("utf-8"))   # whole, and on the disk, or not at all
    except OSError:
        return False
    return True
