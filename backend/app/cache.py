from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.config import get_settings


def make_cache_key(data: bytes, model: str, mode: str = "") -> str:
    h = hashlib.sha256()
    h.update(data)
    h.update(b"|")
    h.update(model.encode("utf-8"))
    h.update(b"|")
    h.update(mode.encode("utf-8"))
    return h.hexdigest()


def demo_cache_key(data: bytes, sample_id: str | None, model: str, mode: str) -> str | None:
    """Only bundled documents can opt into disk caching, never arbitrary uploads."""
    if not sample_id or not sample_id.replace("_", "").replace("-", "").isalnum():
        return None
    sample = get_settings().samples_dir / sample_id / "image.png"
    if not sample.is_file() or sample.read_bytes() != data:
        return None
    return make_cache_key(data, model, "demo_v2_" + mode)


def _path_for(key: str) -> Path:
    cache_dir = get_settings().cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"{key}.json"


def cache_get(key: str) -> Any | None:
    p = _path_for(key)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def cache_set(key: str, payload: Any) -> None:
    p = _path_for(key)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
