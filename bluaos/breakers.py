"""Blu's circuit breakers, as the Security app shows them (gate 1; Blu's `blu/breakers`).

For the first two weeks the breakers only watch: every circuit's traffic is measured and logged, nothing is ever cut.
Blu's gate writes what it measures into its room, readable by the shell:

    <BLU_ROOT>/breakers/state.json   {"mode": "watch-only", "since": iso, "circuits": [{"id", "name", "units",
                                      "in_bps", "out_bps", "in_bytes", "out_bytes", "peak_out_bps", "updated"}, ...]}
    <BLU_ROOT>/breakers/log.jsonl    one line a reading or an event: {"t", "circuit", "in_bps", "out_bps", "note"}

The shell only reads them. With no Blu there is nothing to show, and the app says so.
"""

import json
import os
from pathlib import Path

from bluaos.meeting import blu_root

LOG_LINES = 50
TAIL_BYTES = 64 * 1024        # the log's last lines are in its last this many bytes


def _tail(path: Path, count: int) -> list[dict]:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(size - TAIL_BYTES, 0))
            data = handle.read()
    except OSError:
        return []
    lines = data.split(b"\n")
    if size > TAIL_BYTES:
        lines = lines[1:]                     # the first may be cut in two
    rows = []
    for line in lines[::-1]:
        if len(rows) >= count:
            break
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append({key: row.get(key) for key in ("t", "circuit", "in_bps", "out_bps", "note")})
    return rows


def read(root: Path | None = None) -> dict:
    """The circuits as last measured, and the newest lines of the log (newest first)."""
    base = (root or blu_root()) / "breakers"
    try:
        state = json.loads((base / "state.json").read_text())
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    circuits = [c for c in state.get("circuits", []) if isinstance(c, dict)] if isinstance(state.get("circuits"), list) else []
    return {"mode": state.get("mode") if isinstance(state.get("mode"), str) else None, "since": state.get("since"),
            "circuits": circuits, "log": _tail(base / "log.jsonl", LOG_LINES)}
