from __future__ import annotations

import base64
import re
from functools import lru_cache

from sarvamai import SarvamAI

from app.config import get_settings
from app.ratelimit import provider_timeout


def request_options(
    *,
    submission: bool = True,
    cost_paise: int | None = None,
    operation: str | None = None,
    mode: str | None = None,
    pages: int | None = None,
    chars: int | None = None,
    audio_secs: float | None = None,
    input_tokens: int | None = None,
    diarization: bool = False,
    is_retry: bool = False,
) -> dict:
    # Retry decisions explicitly in the app. Never multiply them by SDK retries.
    return {
        "max_retries": 0,
        "timeout_in_seconds": provider_timeout(
            20,
            submission=submission,
            cost_paise=cost_paise,
            operation=operation,
            mode=mode,
            pages=pages,
            chars=chars,
            audio_secs=audio_secs,
            input_tokens=input_tokens,
            diarization=diarization,
            is_retry=is_retry,
        ),
    }

_FENCE_OPEN_RE = re.compile(r"^```(?:json)?\s*", flags=re.IGNORECASE)
_FENCE_CLOSE_RE = re.compile(r"\s*```$")


@lru_cache(maxsize=2)
def _cached_client(api_key: str) -> SarvamAI:
    """Reuse keep-alive HTTP/TLS connections across Sarvam calls for the same API key."""
    return SarvamAI(api_subscription_key=api_key)


def get_client() -> SarvamAI:
    settings = get_settings()
    if not settings.key_configured:
        raise RuntimeError(
            "SARVAM_API_KEY is not configured. Put your key in backend/.env "
            "(never commit it or paste it in chat)."
        )
    return _cached_client(settings.sarvam_api_key.strip())  # type: ignore[union-attr]


def to_data_uri(image_bytes: bytes, mime_type: str) -> str:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime_type};base64,{b64}"


def strip_json_fences(text: str) -> str:
    """Remove optional Markdown ```json ... ``` wrappers around LLM JSON responses."""
    cleaned = _FENCE_OPEN_RE.sub("", text.strip())
    return _FENCE_CLOSE_RE.sub("", cleaned).strip()
