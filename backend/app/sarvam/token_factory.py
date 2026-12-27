"""Sarvam Token Factory (embeddinggemma-2 on POST /v2/embeddings) advisory cross-language row matcher.

Strictly advisory: returns candidate row-ID pairs and cosine similarity only.
Never modifies Decimal arithmetic, totals, scope flags, approvals, or confirmed savings.
"""
from __future__ import annotations

from functools import lru_cache
import math
import re
import time
import unicodedata
from typing import Any

import httpx
from fastapi import HTTPException

from app.config import get_settings
from app.ratelimit import provider_timeout
from app.sarvam.extract import strip_pii_fields
from app.schemas import (
    CompareMatchRequest,
    CompareMatchResponse,
    MatchAlternative,
    MatchRowInput,
    SuggestedRowMatch,
    TelemetryEvent,
)
from app.telemetry import make_event

EMBEDDINGS_URL = "https://api.sarvam.ai/v2/embeddings"
EMBEDDING_MODEL = "embeddinggemma-2"
EMBEDDING_DIM = 768
SIMILARITY_PREFIX = "task: sentence similarity | query: "
MAX_EMBEDDINGS_RESPONSE_BYTES = 2 * 1024 * 1024

LIVE_MIN_SIMILARITY = 0.62
FIXTURE_MIN_SIMILARITY = 0.35
AMBIGUITY_MARGIN = 0.05

# Skip sensitive free-text rows beyond strip_pii_fields (names, clinical/diagnosis, policy/IDs).
_SENSITIVE_ROW_RE = re.compile(
    r"(?i)(?:"
    r"\[REDACTED"
    r"|\b(?:patient|uhid|mrn|ipd|opd|diagnosis|biopsy|pathology|hiv|cancer|oncology|pregnant|pregnancy"
    r"|psychiatric|prescription|aadhaar|aadhar|pan\s*no|passport|policy\s*no|claim\s*no|account\s*no"
    r"|ifsc|upi|bill\s*of\s*lading|airway\s*bill|container\s*no|shipment\s*id|vehicle\s*no)\b"
    r"|\b(?:mr|mrs|ms|dr|shri|smt)\.\s+[a-z]"
    r"|\b(?:s/o|d/o|w/o|c/o)\b"
    r")"
)


def _sanitize_description(desc: str) -> str | None:
    """Return a minimized safe description, or None if the row contains sensitive/identifying text."""
    raw = (desc or "").strip()
    if not raw:
        return None
    stripped = str(strip_pii_fields(raw)).strip()
    if not stripped or stripped != raw:
        # strip_pii_fields redacted a GSTIN/email/phone/plate -> skip row entirely instead of sending context.
        return None
    if _SENSITIVE_ROW_RE.search(stripped):
        return None
    cleaned = re.sub(r"\s+", " ", stripped).strip()
    return cleaned if cleaned else None


def _norm_unit(unit: str | None) -> str:
    if not unit:
        return ""
    norm = unicodedata.normalize("NFC", unit.casefold())
    return "".join(c for c in norm if unicodedata.category(c)[0] in "LMN")


def _has_unit_or_qty_conflict(a: MatchRowInput, b: MatchRowInput) -> bool:
    ua, ub = _norm_unit(a.unit), _norm_unit(b.unit)
    if ua and ub and ua != ub:
        return True
    if a.quantity is not None and b.quantity is not None and a.quantity != b.quantity:
        return True
    return False


def _tokens(text: str) -> set[str]:
    norm = unicodedata.normalize("NFC", text.casefold())
    cleaned = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in norm)
    return {t for t in cleaned.split() if len(t) > 1}


def _token_cosine(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    if inter == 0:
        return 0.0
    return inter / math.sqrt(len(ta) * len(tb))


def _vec_cosine(u: list[float], v: list[float]) -> float:
    nu = math.hypot(*u)
    nv = math.hypot(*v)
    if not math.isfinite(nu) or not math.isfinite(nv) or nu <= 1e-9 or nv <= 1e-9:
        return 0.0
    dot = sum((a / nu) * (b / nv) for a, b in zip(u, v))
    if not math.isfinite(dot):
        return 0.0
    return max(-1.0, min(1.0, dot))


def _validate_embeddings(payload: Any, expected_count: int) -> list[list[float]]:
    if not isinstance(payload, dict):
        raise ValueError("Invalid embeddings payload")
    data = payload.get("data")
    if not isinstance(data, list) or len(data) != expected_count:
        raise ValueError("Incomplete embeddings count")
    ordered: list[list[float] | None] = [None] * expected_count
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Invalid embedding item")
        idx = item.get("index")
        if type(idx) is not int or not (0 <= idx < expected_count) or ordered[idx] is not None:
            raise ValueError("Invalid or duplicate embedding index")
        emb = item.get("embedding")
        if not isinstance(emb, list) or len(emb) != EMBEDDING_DIM:
            raise ValueError("Unexpected embedding dimension")
        vec: list[float] = []
        for val in emb:
            if type(val) not in (int, float) or not math.isfinite(float(val)) or abs(float(val)) > 1e6:
                raise ValueError("Non-finite or out-of-range embedding value")
            vec.append(float(val))
        norm = math.hypot(*vec)
        if not math.isfinite(norm) or norm <= 1e-9:
            raise ValueError("Zero or non-finite embedding norm")
        ordered[idx] = vec
    if any(v is None for v in ordered):
        raise ValueError("Missing embedding index")
    return [v for v in ordered if v is not None]


@lru_cache(maxsize=1)
def _get_embeddings_client() -> httpx.Client:
    """Reuse keep-alive HTTP/TLS connections for Token Factory embedding batches."""
    return httpx.Client(follow_redirects=False)


def _call_embeddings(texts: list[str]) -> tuple[list[list[float]], int, int | None]:
    settings = get_settings()
    if not settings.key_configured or not settings.sarvam_api_key:
        raise RuntimeError("Sarvam API key is not configured.")
    timeout_s = provider_timeout(20.0, submission=True, operation="embeddings", mode=EMBEDDING_MODEL)
    headers = {
        "api-subscription-key": settings.sarvam_api_key.strip(),
        "Authorization": f"Bearer {settings.sarvam_api_key.strip()}",
        "Content-Type": "application/json",
    }
    body = {
        "model": EMBEDDING_MODEL,
        "input": [f"{SIMILARITY_PREFIX}{t}" for t in texts],
    }
    t0 = time.perf_counter()
    client = _get_embeddings_client()
    with client.stream("POST", EMBEDDINGS_URL, headers=headers, json=body, timeout=timeout_s) as resp:
        if resp.status_code == 429:
            raise HTTPException(429, "Provider rate limit reached.")
        if resp.status_code != 200:
            raise RuntimeError(f"Token Factory embeddings HTTP {resp.status_code}")
        buf = bytearray()
        for chunk in resp.iter_bytes():
            if len(buf) + len(chunk) > MAX_EMBEDDINGS_RESPONSE_BYTES:
                raise ValueError("Embeddings response exceeded byte limit")
            buf.extend(chunk)
    ms = int((time.perf_counter() - t0) * 1000)
    import json as _json

    parsed = _json.loads(bytes(buf))
    vectors = _validate_embeddings(parsed, len(texts))
    usage = parsed.get("usage") if isinstance(parsed, dict) else None
    tokens = usage.get("prompt_tokens") if isinstance(usage, dict) and isinstance(usage.get("prompt_tokens"), int) else None
    return vectors, ms, tokens


def _pair_candidates(
    est_rows: list[MatchRowInput],
    fin_rows: list[MatchRowInput],
    sim_matrix: list[list[float]],
    min_sim: float,
) -> list[SuggestedRowMatch]:
    """Build advisory matches while detecting ambiguous ties on BOTH axes and preventing row reuse."""
    scored_by_est: list[list[tuple[int, float]]] = []
    for ei, er in enumerate(est_rows):
        cands: list[tuple[int, float]] = []
        for fi, fr in enumerate(fin_rows):
            if _has_unit_or_qty_conflict(er, fr):
                continue
            sim = sim_matrix[ei][fi]
            if sim >= min_sim:
                cands.append((fi, sim))
        cands.sort(key=lambda x: x[1], reverse=True)
        scored_by_est.append(cands)

    # Reverse check: identify every final row contested by 2+ estimate rows within AMBIGUITY_MARGIN.
    fin_best: dict[int, list[tuple[int, float]]] = {}
    for ei, cands in enumerate(scored_by_est):
        for fi, sim in cands:
            fin_best.setdefault(fi, []).append((ei, sim))
    contested_fin: set[int] = set()
    for fi, col in fin_best.items():
        col.sort(key=lambda x: x[1], reverse=True)
        if len(col) > 1 and (col[0][1] - col[1][1]) < AMBIGUITY_MARGIN:
            contested_fin.add(fi)

    order = sorted(
        [ei for ei, cands in enumerate(scored_by_est) if cands],
        key=lambda ei: scored_by_est[ei][0][1],
        reverse=True,
    )
    used_fin: set[int] = set()
    matches: list[SuggestedRowMatch] = []

    for ei in order:
        cands = scored_by_est[ei]
        top_fi, top_sim = cands[0]
        # Removing a contested winner must never promote a weaker second choice.
        if top_fi in used_fin or fin_best[top_fi][0][0] != ei:
            continue
        row_tie = len(cands) > 1 and (top_sim - cands[1][1]) < AMBIGUITY_MARGIN
        col_tie = top_fi in contested_fin
        ambiguous = row_tie or col_tie
        alternatives = [
            MatchAlternative(final_row_id=fin_rows[fi].id, similarity=round(s, 3))
            for fi, s in cands[1:3]
            if (top_sim - s) < 0.12
        ]
        # Reserve top_fi even on column tie so a competing estimate row cannot claim it as clear.
        used_fin.add(top_fi)
        matches.append(
            SuggestedRowMatch(
                estimate_row_id=est_rows[ei].id,
                final_row_id=fin_rows[top_fi].id,
                similarity=round(top_sim, 3),
                ambiguous=ambiguous,
                alternatives=alternatives,
            )
        )
    return matches


def suggest_compare_matches(req: CompareMatchRequest) -> CompareMatchResponse:
    """Suggest advisory row pairs for unmatched estimate/final rows without mutating totals."""
    settings = get_settings()
    events: list[TelemetryEvent] = []

    est_ids = [r.id for r in req.estimate_rows]
    fin_ids = [r.id for r in req.final_rows]
    if len(set(est_ids)) != len(est_ids) or len(set(fin_ids)) != len(fin_ids):
        raise ValueError("Row IDs must be unique within each side.")

    skipped: list[str] = []
    safe_est: list[tuple[MatchRowInput, str]] = []
    safe_fin: list[tuple[MatchRowInput, str]] = []
    for row in req.estimate_rows:
        clean = _sanitize_description(row.description)
        if clean is None:
            skipped.append(row.id)
        else:
            safe_est.append((row, clean))
    for row in req.final_rows:
        clean = _sanitize_description(row.description)
        if clean is None:
            skipped.append(row.id)
        else:
            safe_fin.append((row, clean))

    advisory_note = (
        "Advisory similarity only — cosine similarity is not proof of equivalence and never "
        "changes totals, scope flags, or confirmed savings."
    )
    if not safe_est or not safe_fin:
        return CompareMatchResponse(
            revision=req.revision,
            source="fixture" if settings.bhaav_mode == "fixture" or not settings.key_configured else "abstain",
            model=EMBEDDING_MODEL,
            note=advisory_note,
            matches=[],
            skipped_row_ids=skipped,
            telemetry=events,
        )

    est_only = [r for r, _ in safe_est]
    fin_only = [r for r, _ in safe_fin]
    est_texts = [t for _, t in safe_est]
    fin_texts = [t for _, t in safe_fin]

    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        matrix = [[_token_cosine(et, ft) for ft in fin_texts] for et in est_texts]
        matches = _pair_candidates(est_only, fin_only, matrix, FIXTURE_MIN_SIMILARITY)
        events.append(
            make_event(
                "Token Factory",
                "local-token-overlap",
                0,
                source="fixture",
                note="Local token overlap only (cannot bridge scripts); live mode uses embeddinggemma-2.",
            )
        )
        return CompareMatchResponse(
            revision=req.revision,
            source="fixture",
            model="local-token-overlap",
            note=f"Demo mode uses local token overlap (cannot bridge scripts). {advisory_note}",
            matches=matches,
            skipped_row_ids=skipped,
            telemetry=events,
        )

    try:
        vectors, ms, prompt_tokens = _call_embeddings(est_texts + fin_texts)
        est_vecs = vectors[: len(est_texts)]
        fin_vecs = vectors[len(est_texts) :]
        matrix = [[_vec_cosine(ev, fv) for fv in fin_vecs] for ev in est_vecs]
        matches = _pair_candidates(est_only, fin_only, matrix, LIVE_MIN_SIMILARITY)
        events.append(
            make_event(
                "Token Factory",
                EMBEDDING_MODEL,
                ms,
                source="live",
                input_tokens=prompt_tokens,
                note=f"pairs={len(matches)}, skipped={len(skipped)}",
            )
        )
        return CompareMatchResponse(
            revision=req.revision,
            source="live",
            model=EMBEDDING_MODEL,
            note=advisory_note,
            matches=matches,
            skipped_row_ids=skipped,
            telemetry=events,
        )
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        events.append(
            make_event(
                "Token Factory",
                EMBEDDING_MODEL,
                0,
                source="abstain",
                note="daily provider budget reached; ordinary comparison unchanged",
            )
        )
        return CompareMatchResponse(
            revision=req.revision,
            source="abstain",
            model=EMBEDDING_MODEL,
            note=f"Daily provider limit reached; ordinary comparison is unchanged. {advisory_note}",
            matches=[],
            skipped_row_ids=skipped,
            telemetry=events,
        )
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "Semantic matching timed out. Ordinary comparison is unchanged.") from None
    except Exception as exc:
        events.append(
            make_event(
                "Token Factory",
                EMBEDDING_MODEL,
                0,
                source="abstain",
                note=f"embeddings unavailable ({type(exc).__name__})",
            )
        )
        return CompareMatchResponse(
            revision=req.revision,
            source="abstain",
            model=EMBEDDING_MODEL,
            note=f"Semantic matching unavailable; ordinary comparison is unchanged. {advisory_note}",
            matches=[],
            skipped_row_ids=skipped,
            telemetry=events,
        )
