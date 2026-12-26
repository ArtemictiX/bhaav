from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import date
from ipaddress import ip_address
from pathlib import Path
import sqlite3
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import HTTPException, Request

from app.config import BACKEND_DIR, get_settings

LiveOp = Literal["extract", "llm", "tts", "stt", "translate", "embeddings"]

_counts: dict[tuple[str, str], int] = {}
_global_live_count: int = 0
_provider_count = 0
_deadline: ContextVar[float | None] = ContextVar("provider_deadline", default=None)
_op_counts: dict[str, int] = {}
_active_per_ip: dict[str, int] = {}
_lock = Lock()
_day = date.today()


def _client_ip(request: Request, trusted_proxies: set[str]) -> str:
    """Resolve client IP safely; trust X-Forwarded-For only from configured proxy IPs."""
    peer = request.client.host if request.client else "unknown"
    if peer in trusted_proxies:
        # Walk from the immediate trusted hop. Never infer trust from the header itself.
        for entry in reversed(request.headers.get("x-forwarded-for", "").split(",")):
            try:
                hop = str(ip_address(entry.strip()))
            except ValueError:
                return peer
            if hop not in trusted_proxies:
                return hop
    return peer


def _op_daily_limit(settings: object, op: LiveOp) -> int:
    return int(
        {
            "extract": getattr(settings, "max_daily_extract_requests", 60),
            "llm": getattr(settings, "max_daily_llm_requests", 120),
            "tts": getattr(settings, "max_daily_tts_requests", 80),
            "stt": getattr(settings, "max_daily_stt_requests", 60),
            "translate": getattr(settings, "max_daily_translate_requests", 120),
            "embeddings": getattr(settings, "max_daily_embeddings_requests", 80),
        }[op]
    )


def _roll_day_locked() -> None:
    global _day, _global_live_count, _provider_count
    today = date.today()
    if _day != today:
        _counts.clear()
        _op_counts.clear()
        _global_live_count = _provider_count = 0
        _day = today


def _reserve_on_disk(path: Path, limit: int) -> None:
    """Single persistent volume. Store daily attempt counts only, before provider I/O."""
    if not path.is_absolute():
        raise HTTPException(503, "Provider allowance storage unavailable.")
    try:
        resolved = path.resolve()
        if resolved.is_relative_to(BACKEND_DIR.parent.resolve()):
            raise HTTPException(503, "Provider allowance storage unavailable.")
        with closing(sqlite3.connect(resolved, timeout=0.5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS provider_days "
                       "(day TEXT PRIMARY KEY, attempts INTEGER NOT NULL CHECK(attempts >= 0))")
            day = date.today().isoformat()
            db.execute("INSERT OR IGNORE INTO provider_days VALUES (?, 0)", (day,))
            changed = db.execute("UPDATE provider_days SET attempts = attempts + 1 "
                                 "WHERE day = ? AND attempts < ?", (day, limit))
            if changed.rowcount != 1:
                raise HTTPException(429, "Daily provider call limit reached.")
    except sqlite3.Error:
        raise HTTPException(503, "Provider allowance storage unavailable.") from None


def provider_timeout(seconds: float, *, submission: bool = True) -> float:
    """Bound each SDK call by the route's remaining time and reserve paid attempts."""
    global _provider_count
    deadline = _deadline.get()
    if deadline is None:  # Outside an HTTP request, e.g. a standalone smoke script.
        return seconds
    remaining = deadline - monotonic()
    if remaining < 0.5:
        raise TimeoutError("Provider request deadline reached")
    if submission:
        with _lock:
            _roll_day_locked()
            settings = get_settings()
            if _provider_count >= settings.max_daily_provider_calls:
                raise HTTPException(status_code=429, detail="Daily provider call limit reached.")
            ledger = getattr(settings, "provider_call_ledger", None)
            if ledger is not None:
                _reserve_on_disk(ledger, settings.max_daily_provider_calls)
            _provider_count += 1
        remaining = deadline - monotonic()
        if remaining < 0.5:
            raise TimeoutError("Provider request deadline reached")
    return min(seconds, remaining)


def check_and_increment_upload(
    request: Request,
    *,
    action: str = "upload",
    op: LiveOp | None = None,
    also: tuple[LiveOp, ...] = (),
) -> None:
    global _global_live_count
    settings = get_settings()
    if settings.bhaav_mode == "fixture":
        return
    ip = _client_ip(request, settings.trusted_proxy_set)
    # Separate interactive edits/turns from uploads so one document can be corrected.
    limit = settings.max_uploads_per_ip_per_day * (5 if action == "interaction" else 1)
    key = (ip, action)
    operations = tuple(dict.fromkeys(((op,) if op else ()) + also))
    with _lock:
        _roll_day_locked()
        if _global_live_count >= settings.max_daily_live_requests:
            raise HTTPException(
                status_code=429,
                detail="Daily live demo budget reached for this server.",
            )
        if _provider_count >= settings.max_daily_provider_calls:
            raise HTTPException(status_code=429, detail="Daily provider call limit reached.")
        for operation in operations:
            if _op_counts.get(operation, 0) >= _op_daily_limit(settings, operation):
                raise HTTPException(
                    status_code=429,
                    detail=f"Daily live {operation} budget reached for this server.",
                )
        count = _counts.get(key, 0)
        if count >= limit:
            raise HTTPException(status_code=429, detail=f"Daily live {action} limit ({limit}) reached.")
        _counts[key] = count + 1
        _global_live_count += 1
        for operation in operations:
            _op_counts[operation] = _op_counts.get(operation, 0) + 1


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
    path = getattr(getattr(request, "url", None), "path", "")
    seconds = 220 if path in {"/api/analyze", "/api/extract"} else 28
    token = _deadline.set(monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)
        with _lock:
            left = _active_per_ip.get(ip, 1) - 1
            if left > 0:
                _active_per_ip[ip] = left
            else:
                _active_per_ip.pop(ip, None)


def reset_rate_limits() -> None:
    global _global_live_count, _provider_count
    with _lock:
        _counts.clear()
        _op_counts.clear()
        _active_per_ip.clear()
        _global_live_count = 0
        _provider_count = 0
