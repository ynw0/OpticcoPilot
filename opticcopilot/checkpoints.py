"""用户主动暂停的澄光任务。任务标识是读取和续算凭据。"""

import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile


def path(key):
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", key):
        raise KeyError(key)
    root = os.getenv("OPTICCOPILOT_CHECKPOINT_DIR") or Path.home() / ".opticcopilot" / "Checkpoints"
    return Path(root) / (key + ".json")


def save(key, state):
    target = path(key)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output = NamedTemporaryFile("w", dir=target.parent, encoding="utf-8", delete=False)
    temp = Path(output.name)
    try:
        with output:
            json.dump(state, output, ensure_ascii=False, allow_nan=False)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def read(key):
    try:
        with path(key).open(encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError as exc:
        raise KeyError(key) from exc


def discard(key):
    try:
        path(key).unlink()
    except FileNotFoundError as exc:
        raise KeyError(key) from exc
