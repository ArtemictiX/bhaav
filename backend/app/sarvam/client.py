from __future__ import annotations

import base64
import time
from contextlib import contextmanager
from typing import Any, Iterator

import httpx
from sarvamai import SarvamAI

from app.config import get_settings
from app.telemetry import make_event
from app.schemas import TelemetryEvent

SARVAM_BASE_URL = "https://api.sarvam.ai"


def get_client() -> SarvamAI:
    settings = get_settings()
    if not settings.key_configured:
        raise RuntimeError(
            "SARVAM_API_KEY is not configured. Put your key in backend/.env "
            "(never commit it or paste it in chat)."
        )
    return SarvamAI(api_subscription_key=settings.sarvam_api_key.strip())  # type: ignore[union-attr]


def to_data_uri(image_bytes: bytes, mime_type: str) -> str:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime_type};base64,{b64}"


def raw_post_json(
    path: str,
    payload: dict[str, Any],
    *,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Direct REST fallback for endpoints where SDK signatures differ or are missing."""
    settings = get_settings()
    if not settings.key_configured:
        raise RuntimeError("SARVAM_API_KEY is not configured.")
    url = f"{SARVAM_BASE_URL.rstrip('/')}/{path.lstrip('/')}"
    headers = {
        "api-subscription-key": settings.sarvam_api_key.strip(),  # type: ignore[union-attr]
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=timeout) as http:
        resp = http.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.json()


class Timer:
    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.ms = 0

    def stop(self) -> int:
        self.ms = int((time.perf_counter() - self.start) * 1000)
        return self.ms


@contextmanager
def timed(
    product: str,
    model: str,
    events: list[TelemetryEvent] | None = None,
    *,
    source: str = "live",
) -> Iterator[dict[str, Any]]:
    """Measure elapsed ms and append a TelemetryEvent when events list is given."""
    meta: dict[str, Any] = {
        "source": source,
        "input_tokens": None,
        "output_tokens": None,
        "pages": None,
        "note": None,
    }
    timer = Timer()
    try:
        yield meta
    finally:
        elapsed = timer.stop()
        if events is not None:
            events.append(
                make_event(
                    product=product,
                    model=model,
                    ms=elapsed,
                    source=meta["source"],
                    input_tokens=meta["input_tokens"],
                    output_tokens=meta["output_tokens"],
                    pages=meta["pages"],
                    note=meta["note"],
                )
            )
