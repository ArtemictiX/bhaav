from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from threading import Lock
from typing import Literal

from fastapi import HTTPException, Request

from app.config import get_settings

LiveOp = Literal["extract", "llm", "tts", "stt"]

_counts: dict[tuple[str, str], int] = {}
_global_live_count: int = 0
_op_counts: dict[str, int] = {}
_active_per_ip: dict[str, int] = {}
_lock = Lock()
_day = date.today()


def _client_ip(request: Request, trusted_proxies: set[str]) -> str:
    """Resolve client IP safely; trust X-Forwarded-For only from configured proxy IPs."""
    peer = request.client.host if request.client else "unknown"
    if peer in trusted_proxies:
        xff = request.headers.get("x-forwarded-for", "")
        first = xff.split(",")[0].strip()
        if first:
            return first
    return peer


def _op_daily_limit(settings: object, op: LiveOp) -> int:
    return int(
        {
            "extract": getattr(settings, "max_daily_extract_requests", 60),
            "llm": getattr(settings, "max_daily_llm_requests", 120),
            "tts": getattr(settings, "max_daily_tts_requests", 80),
            "stt": getattr(settings, "max_daily_stt_requests", 60),
        }[op]
    )


def check_and_increment_upload(
    request: Request,
    *,
    action: str = "upload",
    op: LiveOp | None = None,
) -> None:
    global _day, _global_live_count
    settings = get_settings()
    if settings.bhaav_mode == "fixture":
        return
    ip = _client_ip(request, settings.trusted_proxy_set)
    # Separate interactive edits/turns from uploads so one document can be corrected.
    limit = settings.max_uploads_per_ip_per_day * (5 if action == "interaction" else 1)
    key = (ip, action)
    with _lock:
        today = date.today()
        if _day != today:
            _counts.clear()
            _op_counts.clear()
            _global_live_count = 0
            _day = today
        if _global_live_count >= settings.max_daily_live_requests:
            raise HTTPException(
                status_code=429,
                detail="Daily live demo budget reached for this server. Try the preloaded sample quotes instead.",
            )
        if op is not None:
            op_cap = _op_daily_limit(settings, op)
            if _op_counts.get(op, 0) >= op_cap:
                raise HTTPException(
                    status_code=429,
                    detail=f"Daily live {op} budget reached for this server. Try the preloaded sample quotes instead.",
                )
        count = _counts.get(key, 0)
        if count >= limit:
            raise HTTPException(status_code=429, detail=f"Daily live {action} limit ({limit}) reached.")
        _counts[key] = count + 1
        _global_live_count += 1
        if op is not None:
            _op_counts[op] = _op_counts.get(op, 0) + 1


@contextmanager
def live_concurrency_guard(request: Request) -> Iterator[None]:
    """Prevent rapid double-clicks from running overlapping paid Sarvam requests per IP."""
    settings = get_settings()
    if settings.bhaav_mode == "fixture":
        yield
        return
    ip = _client_ip(request, settings.trusted_proxy_set)
    with _lock:
        active = _active_per_ip.get(ip, 0)
        if active >= settings.max_concurrent_live_per_ip:
            raise HTTPException(
                status_code=429,
                detail="Another live request is already running. Please wait a moment and try again.",
            )
        _active_per_ip[ip] = active + 1
    try:
        yield
    finally:
        with _lock:
            left = _active_per_ip.get(ip, 1) - 1
            if left > 0:
                _active_per_ip[ip] = left
            else:
                _active_per_ip.pop(ip, None)


def reset_rate_limits() -> None:
    global _global_live_count
    with _lock:
        _counts.clear()
        _op_counts.clear()
        _active_per_ip.clear()
        _global_live_count = 0
