from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Sequence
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

from app import spend_store
from app.config import BACKEND_DIR, get_settings
from app.pricing import (
    BatchCharge,
    UnknownPricingError,
    estimate_operation_paise,
    format_paise_inr,
    plan_batch_paise,
)

LiveOp = Literal["extract", "llm", "tts", "stt", "translate", "embeddings"]

_counts: dict[tuple[str, str], int] = {}
_global_live_count: int = 0
_provider_count = 0
_spent_paise = 0
_deadline: ContextVar[float | None] = ContextVar("provider_deadline", default=None)
_active_batch_guard: ContextVar[BatchBudgetGuard | None] = ContextVar("active_batch_guard", default=None)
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
    global _day, _global_live_count, _provider_count, _spent_paise
    today = date.today()
    if _day != today:
        _counts.clear()
        _op_counts.clear()
        _global_live_count = _provider_count = _spent_paise = 0
        _day = today


def _validate_non_neg_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise HTTPException(503, f"Invalid {label} configuration.")
    return value


def _validate_ledger_path(path: Path) -> Path:
    if not isinstance(path, Path) or not path.is_absolute():
        raise HTTPException(503, "Provider allowance storage unavailable.")
    try:
        resolved = path.resolve()
    except OSError:
        raise HTTPException(503, "Provider allowance storage unavailable.") from None
    if resolved.is_relative_to(BACKEND_DIR.parent.resolve()):
        raise HTTPException(503, "Provider allowance storage unavailable.")
    return resolved


def _read_disk_usage(path: Path) -> tuple[int, int]:
    """Read today's (attempts, spent_paise) from a validated SQLite ledger."""
    resolved = _validate_ledger_path(path)
    day = date.today().isoformat()
    try:
        with closing(sqlite3.connect(resolved, timeout=0.5)) as db:
            attempts = 0
            spent = 0
            cur = db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cur.fetchall()}
            if "provider_days" in tables:
                row = db.execute("SELECT attempts FROM provider_days WHERE day = ?", (day,)).fetchone()
                if row:
                    attempts = int(row[0])
            if "provider_spend_days" in tables:
                row = db.execute("SELECT spent_paise FROM provider_spend_days WHERE day = ?", (day,)).fetchone()
                if row:
                    spent = int(row[0])
            return attempts, spent
    except sqlite3.Error:
        raise HTTPException(503, "Provider allowance storage unavailable.") from None


def _reserve_on_disk(
    path: Path,
    limit: int | None,
    *,
    paise: int = 0,
    max_paise: int | None = None,
    attempts: int = 1,
) -> None:
    """Single persistent volume. Atomically reserve daily calls and integer-paise spend before I/O."""
    resolved = _validate_ledger_path(path)
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts <= 0:
        raise HTTPException(503, "Invalid provider attempt count.")
    charge = _validate_non_neg_int(paise, "provider charge")
    if limit is not None:
        _validate_non_neg_int(limit, "provider call limit")
    if max_paise is not None:
        _validate_non_neg_int(max_paise, "provider spend limit")

    try:
        with closing(sqlite3.connect(resolved, timeout=0.5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            day = date.today().isoformat()
            if limit is not None:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS provider_days "
                    "(day TEXT PRIMARY KEY, attempts INTEGER NOT NULL CHECK(attempts >= 0))"
                )
                db.execute("INSERT OR IGNORE INTO provider_days VALUES (?, 0)", (day,))
                changed = db.execute(
                    "UPDATE provider_days SET attempts = attempts + ? "
                    "WHERE day = ? AND attempts + ? <= ?",
                    (attempts, day, attempts, limit),
                )
                if changed.rowcount != 1:
                    raise HTTPException(429, "Daily provider call limit reached.")
            if max_paise is not None:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS provider_spend_days "
                    "(day TEXT PRIMARY KEY, spent_paise INTEGER NOT NULL CHECK(spent_paise >= 0))"
                )
                db.execute("INSERT OR IGNORE INTO provider_spend_days VALUES (?, 0)", (day,))
                changed_spend = db.execute(
                    "UPDATE provider_spend_days SET spent_paise = spent_paise + ? "
                    "WHERE day = ? AND spent_paise + ? <= ?",
                    (charge, day, charge, max_paise),
                )
                if changed_spend.rowcount != 1:
                    raise HTTPException(
                        429,
                        f"Daily provider spend limit ({format_paise_inr(max_paise)}) reached.",
                    )
    except HTTPException:
        raise
    except sqlite3.Error:
        raise HTTPException(503, "Provider allowance storage unavailable.") from None


def _resolve_submission_paise(
    *,
    cost_paise: int | None,
    operation: str | None,
    mode: str | None,
    pages: int | None,
    chars: int | None,
    audio_secs: float | None,
    input_tokens: int | None,
    diarization: bool,
    enforce_spend: bool,
) -> int:
    if cost_paise is not None:
        if isinstance(cost_paise, bool) or not isinstance(cost_paise, int) or cost_paise <= 0:
            raise HTTPException(503, "Unknown provider pricing; submission blocked.")
        raise HTTPException(503, "Manual pricing overrides are not supported.")
    if operation is not None:
        try:
            return estimate_operation_paise(
                operation,
                mode=mode,
                pages=pages,
                chars=chars,
                audio_secs=audio_secs,
                input_tokens=input_tokens,
                diarization=diarization,
            )
        except UnknownPricingError as exc:
            raise HTTPException(503, f"Unknown provider pricing: {exc}") from None
    if enforce_spend:
        raise HTTPException(503, "Unknown provider pricing; submission blocked.")
    return 0


class BatchBudgetGuard:
    """Upfront batch verifier and per-attempt atomic integer-paise reservation guard.

    Rejects underfunded batches before job 1, prices every operation/mode in
    integer paise (failing closed on unknown rates), enforces per-operation
    primary/retry counts and both daily limits in memory AND on SQLite, and
    binds cleanly into `budget_context(guard=...)` so standalone scripts cannot
    bypass or double-charge planned submissions.

    Note: Per-attempt SQLite writes serialize single-attempt deductions; avoid
    running overlapping concurrent batches against the same ledger file.
    """

    def __init__(
        self,
        charges: Sequence[BatchCharge],
        *,
        budget_paise: int,
        ledger_path: Path | None = None,
        max_daily_paise: int | None = None,
        max_daily_calls: int | None = None,
    ) -> None:
        if isinstance(budget_paise, bool) or not isinstance(budget_paise, int) or budget_paise < 0:
            raise UnknownPricingError("budget_paise must be a non-negative integer")
        self.budget_paise = budget_paise
        self.ledger_path = ledger_path
        self.max_daily_paise = max_daily_paise
        self.max_daily_calls = max_daily_calls
        if max_daily_paise is not None:
            _validate_non_neg_int(max_daily_paise, "daily spend limit")
        if max_daily_calls is not None:
            _validate_non_neg_int(max_daily_calls, "daily call limit")

        self.planned_paise, self.planned_attempts = plan_batch_paise(charges)
        self._primary_remaining: Counter[tuple[str, str]] = Counter()
        self._retry_remaining: Counter[tuple[str, str]] = Counter()
        self._max_unit_paise: dict[tuple[str, str], int] = {}
        self._paise_remaining: Counter[tuple[str, str]] = Counter()
        for charge in charges:
            sig = charge.signature()
            unit_cost = charge.attempt_paise()
            self._primary_remaining[sig] += 1
            self._retry_remaining[sig] += charge.max_retries
            self._max_unit_paise[sig] = max(self._max_unit_paise.get(sig, 0), unit_cost)
            self._paise_remaining[sig] += charge.worst_case_paise()

        self.max_retries_allowed = sum(c.max_retries for c in charges)
        self.spent_paise = 0
        self.attempts_used = 0
        self.retries_used = 0
        self._guard_lock = Lock()

        if self.planned_paise > self.budget_paise:
            raise HTTPException(
                429,
                f"Batch requires {format_paise_inr(self.planned_paise)} "
                f"({self.planned_paise} paise across {self.planned_attempts} max attempts), "
                f"exceeding approved budget {format_paise_inr(self.budget_paise)} "
                f"({self.budget_paise} paise). Refused upfront with 0 jobs started.",
            )
        if self.max_daily_paise is not None and self.planned_paise > self.max_daily_paise:
            raise HTTPException(
                429,
                f"Batch requires {format_paise_inr(self.planned_paise)}, "
                f"exceeding daily spend cap {format_paise_inr(self.max_daily_paise)}. Refused upfront.",
            )
        if self.max_daily_calls is not None and self.planned_attempts > self.max_daily_calls:
            raise HTTPException(
                429,
                f"Batch requires up to {self.planned_attempts} attempts, "
                f"exceeding daily call cap {self.max_daily_calls}. Refused upfront.",
            )
        if self.ledger_path is not None:
            used_calls, used_paise = _read_disk_usage(self.ledger_path)
            if self.max_daily_paise is not None and used_paise + self.planned_paise > self.max_daily_paise:
                raise HTTPException(
                    429,
                    f"Batch ({format_paise_inr(self.planned_paise)}) exceeds remaining daily ledger "
                    f"budget ({format_paise_inr(max(0, self.max_daily_paise - used_paise))}). Refused upfront.",
                )
            if self.max_daily_calls is not None and used_calls + self.planned_attempts > self.max_daily_calls:
                raise HTTPException(
                    429,
                    "Batch attempts exceed remaining daily ledger call allowance. Refused upfront.",
                )

    @property
    def remaining_paise(self) -> int:
        return self.budget_paise - self.spent_paise

    def reserve_attempt(self, charge: BatchCharge, *, is_retry: bool = False) -> int:
        """Reserve integer paise atomically before a primary submission or retry."""
        if not isinstance(charge, BatchCharge):
            raise HTTPException(503, "Unknown provider pricing; submission blocked.")
        try:
            cost = charge.attempt_paise()
        except UnknownPricingError as exc:
            raise HTTPException(503, f"Unknown provider pricing: {exc}") from None

        sig = charge.signature()
        with self._guard_lock:
            if sig not in self._max_unit_paise:
                raise HTTPException(429, f"Unplanned provider operation {sig[0]}:{sig[1]} blocked.")
            if cost > self._max_unit_paise[sig]:
                raise HTTPException(
                    429,
                    f"Submission cost {format_paise_inr(cost)} exceeds planned unit ceiling "
                    f"{format_paise_inr(self._max_unit_paise[sig])} for {sig[0]}:{sig[1]}.",
                )
            if is_retry:
                if self.retries_used >= self.max_retries_allowed or self._retry_remaining[sig] <= 0:
                    raise HTTPException(429, f"Retry allowance exhausted for {sig[0]}:{sig[1]}.")
            else:
                if self._primary_remaining[sig] <= 0:
                    raise HTTPException(429, f"Primary attempt allowance exhausted for {sig[0]}:{sig[1]}.")

            if self._paise_remaining[sig] < cost:
                raise HTTPException(429, f"Planned paise allowance exhausted for {sig[0]}:{sig[1]}.")
            if self.attempts_used + 1 > self.planned_attempts:
                raise HTTPException(429, "Planned batch attempt allowance exhausted.")
            if self.max_daily_calls is not None and self.attempts_used + 1 > self.max_daily_calls:
                raise HTTPException(429, "Daily provider call limit reached.")
            if self.max_daily_paise is not None and self.spent_paise + cost > self.max_daily_paise:
                raise HTTPException(
                    429,
                    f"Daily provider spend limit ({format_paise_inr(self.max_daily_paise)}) reached.",
                )
            if self.spent_paise + cost > self.budget_paise or self.spent_paise + cost > self.planned_paise:
                raise HTTPException(
                    429,
                    f"Submission cost {format_paise_inr(cost)} exceeds remaining batch budget "
                    f"{format_paise_inr(self.budget_paise - self.spent_paise)}.",
                )

            if self.ledger_path is not None:
                effective_daily_paise = (
                    self.max_daily_paise if self.max_daily_paise is not None else self.budget_paise
                )
                _reserve_on_disk(
                    self.ledger_path,
                    self.max_daily_calls,
                    paise=cost,
                    max_paise=effective_daily_paise,
                    attempts=1,
                )

            if is_retry:
                self._retry_remaining[sig] -= 1
                self.retries_used += 1
            else:
                self._primary_remaining[sig] -= 1
            self._paise_remaining[sig] -= cost
            self.spent_paise += cost
            self.attempts_used += 1
            return cost


@contextmanager
def budget_context(
    *,
    timeout_seconds: float | None = 300.0,
    guard: BatchBudgetGuard | None = None,
) -> Iterator[BatchBudgetGuard | None]:
    """A timeout alone never authorizes paid work."""
    if not isinstance(guard, BatchBudgetGuard):
        raise HTTPException(429, "An explicit batch guard is required.")
    deadline_token = (
        _deadline.set(monotonic() + timeout_seconds) if timeout_seconds is not None else None
    )
    guard_token = _active_batch_guard.set(guard)
    try:
        yield guard
    finally:
        _active_batch_guard.reset(guard_token)
        if deadline_token is not None:
            _deadline.reset(deadline_token)


def provider_timeout(
    seconds: float,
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
) -> float:
    """Bound each SDK call by remaining time and reserve paid attempts + integer paise."""
    global _provider_count, _spent_paise
    deadline = _deadline.get()
    guard = _active_batch_guard.get()

    if deadline is not None:
        remaining = deadline - monotonic()
        if remaining < 0.5:
            raise TimeoutError("Provider request deadline reached")
    else:
        remaining = seconds

    if not submission:
        return min(seconds, remaining)

    if cost_paise is not None:
        raise HTTPException(503, "Manual pricing overrides are not supported.")
    if guard is not None:
        if operation is None:
            raise HTTPException(503, "Unknown provider pricing; submission blocked.")
        charge = BatchCharge(
            operation=operation,
            mode=mode,
            pages=pages,
            chars=chars,
            audio_secs=audio_secs,
            input_tokens=input_tokens,
            diarization=diarization,
        )
        guard.reserve_attempt(charge, is_retry=is_retry)
        if deadline is not None:
            remaining = deadline - monotonic()
            if remaining < 0.5:
                raise TimeoutError("Provider request deadline reached")
        return min(seconds, remaining)

    if not _http_active.get() or deadline is None:
        # Validate pricing fail-closed first if operation/cost was supplied, then block unguarded standalone call.
        if operation is not None or cost_paise is not None:
            _resolve_submission_paise(
                cost_paise=cost_paise,
                operation=operation,
                mode=mode,
                pages=pages,
                chars=chars,
                audio_secs=audio_secs,
                input_tokens=input_tokens,
                diarization=diarization,
                enforce_spend=True,
            )
        raise HTTPException(
            status_code=429,
            detail="Standalone provider submission blocked: an explicit budget context is required.",
        )

    with _lock:
        _roll_day_locked()
        validate_public_budget()
        settings = get_settings()
        max_spend = getattr(settings, "max_daily_spend_paise", None)
        if max_spend is not None:
            _validate_non_neg_int(max_spend, "daily spend limit")
        charge_paise = _resolve_submission_paise(
            cost_paise=cost_paise,
            operation=operation,
            mode=mode,
            pages=pages,
            chars=chars,
            audio_secs=audio_secs,
            input_tokens=input_tokens,
            diarization=diarization,
            enforce_spend=True,
        )
        if _provider_count >= settings.max_daily_provider_calls:
            raise HTTPException(status_code=429, detail="Daily provider call limit reached.")
        if max_spend is not None and _spent_paise + charge_paise > max_spend:
            raise HTTPException(
                status_code=429,
                detail=f"Daily provider spend limit ({format_paise_inr(max_spend)}) reached.",
            )
        ledger = getattr(settings, "provider_call_ledger", None)
        remote = getattr(settings, "bhaav_mode", None) == "live" and spend_store.configured(settings)
        if ledger is not None:
            _reserve_on_disk(
                ledger,
                settings.max_daily_provider_calls,
                paise=charge_paise,
                max_paise=max_spend,
            )
        _provider_count += 1
        _spent_paise += charge_paise

    # Keep the process-wide lock out of network I/O. A failed or ambiguous
    # reservation consumes local capacity but never authorizes provider work.
    if remote:
        spend_store.reserve(settings, charge_paise)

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
        max_spend = getattr(settings, "max_daily_spend_paise", None)
        if max_spend is not None:
            _validate_non_neg_int(max_spend, "daily spend limit")
            if _spent_paise >= max_spend:
                raise HTTPException(
                    status_code=429,
                    detail=f"Daily provider spend limit ({format_paise_inr(max_spend)}) reached.",
                )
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


def validate_public_budget() -> None:
    settings = get_settings()
    if getattr(settings, "bhaav_mode", None) == "live" and spend_store.configured(settings):
        return
    if getattr(settings, "bhaav_mode", None) == "live" and getattr(settings, "require_https_origins", False):
        if settings.max_daily_spend_paise is None or settings.max_daily_spend_paise <= 0:
            raise HTTPException(503, "Public live mode requires a positive MAX_DAILY_SPEND_PAISE cap.")
        if settings.provider_call_ledger is None:
            raise HTTPException(503, "Public live mode requires a persistent PROVIDER_CALL_LEDGER outside the repository.")
        _validate_ledger_path(settings.provider_call_ledger)


_http_active = ContextVar("http_budget_active", default=False)


@contextmanager
def _http_budget_context(timeout_seconds: float = 30) -> Iterator[None]:
    active = _http_active.set(True)
    deadline = _deadline.set(monotonic() + timeout_seconds)
    try:
        yield
    finally:
        _deadline.reset(deadline)
        _http_active.reset(active)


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
    try:
        validate_public_budget()
        with _http_budget_context(seconds):
            yield
    finally:
        with _lock:
            left = _active_per_ip.get(ip, 1) - 1
            if left > 0:
                _active_per_ip[ip] = left
            else:
                _active_per_ip.pop(ip, None)


def current_spend_paise() -> int:
    with _lock:
        _roll_day_locked()
        return _spent_paise


def reset_rate_limits() -> None:
    global _global_live_count, _provider_count, _spent_paise
    with _lock:
        _counts.clear()
        _op_counts.clear()
        _active_per_ip.clear()
        _global_live_count = 0
        _provider_count = 0
        _spent_paise = 0
