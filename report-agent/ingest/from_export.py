"""Build a bundle from read-only JSON exports instead of a live DB connection.

Lets the pipeline run fully offline: dump the flow's tables to JSON on the EC2
host (read-only, nothing installed or changed there), copy the folder locally,
then `--from-export <dir>`. Reuses the same normalize() as the live path.

Expected files in <dir> (each the output of a json_agg / row_to_json SELECT):
  flow.json (object), tasks.json, subtasks.json, toolcalls.json,
  termlogs.json, agentlogs.json, screenshots.json (arrays; null/empty -> []).
"""

import json
from pathlib import Path

from .db import normalize

_FILES = {
    "flow": "flow.json",
    "tasks": "tasks.json",
    "subtasks": "subtasks.json",
    "toolcalls": "toolcalls.json",
    "termlogs": "termlogs.json",
    "agentlogs": "agentlogs.json",
    "screenshots": "screenshots.json",
}


def _read(path: Path, default):
    if not path.exists():
        return default
    txt = path.read_text(encoding="utf-8").strip()
    if not txt or txt == "null":
        return default
    return json.loads(txt)


def load_export(dir_path: str) -> dict:
    d = Path(dir_path)
    raw = {}
    for key, fname in _FILES.items():
        default = {} if key == "flow" else []
        raw[key] = _read(d / fname, default)
    return raw


def build_bundle_from_export(dir_path: str) -> dict:
    return normalize(load_export(dir_path))
