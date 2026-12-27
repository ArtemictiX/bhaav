from __future__ import annotations

import json
import math
import re
import time
from typing import Any

from fastapi import HTTPException

from app.config import get_settings
from app.math_engine import is_ambiguous_negative_item
from app.sectors import PROMPTS, SECTORS, sector_checks
from app.sarvam.client import get_client, request_options, strip_json_fences
from app.schemas import DecisionSource, MathFinding, Quote, QuoteFlag, RowFlag, TelemetryEvent
from app.telemetry import make_event

MAX_ROWS_PER_BATCH = 30

FLAG_CRITERIA: dict[str, str] = {
    "clear": "Specific, itemized line item with clear scope, brand/grade, or standard charge",
    "vague_lump_sum": "Vague catch-all or lump sum like misc, consumables, sundries, or lump sum work",
    "missing_spec_or_brand": "Missing important spec such as part brand/OEM vs aftermarket, area, coats, or material grade",
    "possible_overlap_double_bill": "Likely overlaps or double-bills with another line item on this quote (e.g. labour + fitting)",
}


def _probability(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("Expected probability")
    number = float(value)
    if not 0 <= number <= 1:
        raise ValueError("Invalid probability")
    return number


def normalize_decisions_response(
    raw_answers: dict[str, Any],
    *,
    source: DecisionSource,
    questions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Normalize Sarvam SystemOneResponse.answers (or raw dict) into uniform entries.

    Each entry: {"type": str, "probs": dict[str,float], "top": str|float|None, "confidence": float|None, "source": str}
    """
    out: dict[str, dict[str, Any]] = {}
    for qid, ans in (raw_answers or {}).items():
        if hasattr(ans, "model_dump"):
            ans = ans.model_dump()
        if not isinstance(ans, dict):
            continue
        qtype = ans.get("type") or next((k for k in ("noul", "choice", "score") if k in ans), None)
        spec = questions.get(qid, {}) if questions is not None else {}
        if questions is not None and qtype != spec.get("type"):
            continue
        # An invalid answer should abstain locally, not trigger a second paid batch.
        try:
            if qtype == "noul":
                conf = _probability(ans["noul"])
                probs = {"yes": conf, "no": round(1.0 - conf, 6)}
                top = "yes" if conf >= 0.5 else "no"
            elif qtype in ("choice", "score"):
                raw = ans.get("probabilities")
                if raw is not None and not isinstance(raw, dict):
                    continue
                probs = {str(k): _probability(v) for k, v in (raw or {}).items()}
                if qtype == "choice":
                    top = ans["choice"]
                    if not isinstance(top, str) or not top or (spec.get("criteria") and top not in spec["criteria"]):
                        continue
                    # Use P(class) ahead of Prism's separate confidence margin.
                    conf = probs[top] if top in probs else _probability(ans.get("confidence", 0.0))
                else:
                    top = float(ans["score"])
                    if not math.isfinite(top):
                        continue
                    conf = _probability(ans.get("confidence", 0.0))
            else:
                continue
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        out[qid] = {"type": qtype, "probs": probs, "top": top, "confidence": conf, "source": source}
    return out


def _abstain_all(questions: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        qid: {
            "type": q.get("type", "unknown"),
            "probs": {},
            "top": None,
            "confidence": None,
            "source": "abstain",
        }
        for qid, q in questions.items()
    }


def _fallback_105b(
    state: str,
    questions: dict[str, dict[str, Any]],
    events: list[TelemetryEvent] | None,
) -> dict[str, dict[str, Any]]:
    settings = get_settings()
    client = get_client()
    prompt = {
        "task": "Estimate calibrated probabilities for every question below based ONLY on state.",
        "state": state,
        "questions": questions,
        "output_schema": {
            "answers": {
                "<question_id>": {
                    "noul": "float 0..1 for noul questions",
                    "choice": "string option key for choice questions",
                    "confidence": "float 0..1",
                    "probabilities": "{option_key: float}",
                }
            }
        },
        "rules": "Return ONLY JSON matching output_schema. Be conservative; do not guess market prices.",
    }
    t0 = time.perf_counter()
    try:
        resp = client.chat.completions_v2(
            request_options=request_options(operation="llm", mode=settings.llm_model),
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": "You are a conservative structured classifier. Return ONLY JSON."},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
            temperature=0.0,
            reasoning_effort="none",
            response_format={"type": "json_object"},
        )
        ms = int((time.perf_counter() - t0) * 1000)
        content = resp.choices[0].message.content or "{}"  # type: ignore[union-attr]
        parsed = json.loads(strip_json_fences(content))
        raw_answers = parsed.get("answers", parsed) if isinstance(parsed, dict) else {}
        # Fill in types from question spec so normalizer works consistently
        typed: dict[str, Any] = {}
        for qid, qspec in questions.items():
            entry = raw_answers.get(qid)
            if isinstance(entry, dict):
                typed[qid] = {**entry, "type": qspec["type"]}
        norm = normalize_decisions_response(typed, source="fallback-105b", questions=questions)
        if events is not None:
            events.append(
                make_event(
                    "Sarvam 105B (fallback)",
                    settings.llm_model,
                    ms,
                    source="fallback-105b",
                    note="Prism unavailable; self-reported confidence",
                )
            )
        return norm
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        if isinstance(exc, HTTPException) and exc.status_code != 429:
            raise
        if events is not None:
            events.append(
                make_event(
                    "Sarvam 105B (fallback)",
                    settings.llm_model,
                    ms,
                    source="abstain",
                    note="daily provider budget reached; skipped 105B fallback"
                    if isinstance(exc, HTTPException) else f"fallback-105b failed: {type(exc).__name__}",
                )
            )
        return _abstain_all(questions)


def _is_retryable(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and 500 <= status < 600:
        return True
    return "timeout" in name or "timeout" in msg or "502" in msg or "503" in msg or "504" in msg


def decide(
    model: str,
    state: str,
    questions: dict[str, dict[str, Any]],
    *,
    images: list[str] | None = None,
    events: list[TelemetryEvent] | None = None,
) -> dict[str, dict[str, Any]]:
    """Call Sarvam Decisions API (sarvam-prism / clef) with 1 retry -> 105B fallback -> abstain."""
    settings = get_settings()
    if not questions:
        return {}

    req_opts = {"additional_body_parameters": {"images": images}} if images else {}
    product_label = "Clef" if "clef" in model.lower() else "Sarvam Prism"
    src: DecisionSource = "clef" if "clef" in model.lower() else "sarvam-prism"

    last_exc: Exception | None = None
    for attempt in range(2):
        t0 = time.perf_counter()
        try:
            client = get_client()
            resp = client.decisions.create(
                model=model,
                state=state,
                questions=questions,  # type: ignore[arg-type]
                request_options={
                    **request_options(
                        operation="clef" if model == "clef" else "prism",
                        mode=model,
                        is_retry=attempt > 0,
                    ),
                    **req_opts,
                },  # type: ignore[arg-type]
            )
            ms = int((time.perf_counter() - t0) * 1000)
            usage = getattr(resp, "usage", None)
            if events is not None:
                events.append(
                    make_event(
                        product_label,
                        model,
                        ms,
                        source="live",
                        input_tokens=getattr(usage, "input_tokens", None),
                        output_tokens=0,
                        note=f"batched {len(questions)} questions" + (" (retry)" if attempt else ""),
                    )
                )
            return normalize_decisions_response(resp.answers, source=src, questions=questions)
        except HTTPException as exc:
            if exc.status_code != 429:
                raise
            ms = int((time.perf_counter() - t0) * 1000)
            if events is not None:
                events.append(
                    make_event(
                        product_label,
                        model,
                        ms,
                        source="abstain",
                        note="daily provider budget reached; skipped fallback",
                    )
                )
            return _abstain_all(questions)
        except Exception as exc:
            last_exc = exc
            if attempt == 0 and _is_retryable(exc):
                continue
            break

    if events is not None:
        events.append(
            make_event(
                product_label,
                model,
                0,
                source="abstain",
                note=f"Prism error ({type(last_exc).__name__}); invoking 105B fallback",
            )
        )
    return _fallback_105b(state, questions, events)


def _build_audit_state(quote: Quote, math_findings: list[MathFinding]) -> str:
    rows = []
    for item in quote.line_items[:MAX_ROWS_PER_BATCH]:
        rows.append(
            {
                "id": item.id,
                "description": item.description,
                "qty": str(item.quantity) if item.quantity is not None else None,
                "unit": item.unit,
                "rate": str(item.rate) if item.rate is not None else None,
                "amount": str(item.amount) if item.amount is not None else None,
                "item_type": item.item_type,
                "readable": item.readable,
            }
        )
    compact = {
        "document_type": quote.document_type,
        "vendor_type": quote.vendor_type,
        "line_items": rows,
        "subtotal_stated": str(quote.subtotal_stated) if quote.subtotal_stated is not None else None,
        "total_stated": str(quote.total_stated) if quote.total_stated is not None else None,
        "terms": quote.terms.model_dump(),
        "math_findings": [
            {"code": f.code, "row_ids": f.row_ids, "message": f.message}
            for f in math_findings
        ],
    }
    return json.dumps(compact, ensure_ascii=False)


def _build_audit_questions(quote: Quote) -> dict[str, dict[str, Any]]:
    questions: dict[str, dict[str, Any]] = {}
    for item in quote.line_items[:MAX_ROWS_PER_BATCH]:
        if item.item_type == "discount" or not item.readable or is_ambiguous_negative_item(item):
            continue
        questions[f"{item.id}_flag"] = {
            "type": "choice",
            "instructions": f"Classify structural transparency of row {item.id} ('{item.description}').",
            "criteria": FLAG_CRITERIA,
        }
        questions[f"{item.id}_evaluable"] = {
            "type": "noul",
            "instructions": (
                f"Does row {item.id} ('{item.description}') include enough specification "
                "(part/brand/grade/unit/scope) to evaluate fairness reliably?"
            ),
        }

    questions["missing_warranty"] = {
        "type": "noul",
        "instructions": "Is a warranty or workmanship guarantee missing from the quote terms?",
    }
    questions["missing_timeline"] = {
        "type": "noul",
        "instructions": "Is a clear delivery or completion timeline missing from the quote terms?",
    }
    if quote.vendor_type == "garage":
        questions["missing_old_part_return"] = {
            "type": "noul",
            "instructions": "Is a commitment to return replaced old parts missing from the quote terms?",
        }
    return questions


def map_decisions_to_flags(
    quote: Quote,
    math_findings: list[MathFinding],
    decisions: dict[str, dict[str, Any]],
) -> tuple[list[RowFlag], list[QuoteFlag]]:
    settings = get_settings()
    math_row_ids = {rid for f in math_findings for rid in f.row_ids}
    red_math_by_row: dict[str, MathFinding] = {}
    for f in math_findings:
        if f.severity == "red":
            for rid in f.row_ids:
                red_math_by_row.setdefault(rid, f)

    checks = sector_checks(quote)
    row_flags: list[RowFlag] = []
    for index, item in enumerate(quote.line_items):
        if is_ambiguous_negative_item(item):
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label="check_negative",
                    severity="amber",
                    message=(
                        "Negative figure on a charge row — confirm on the bill whether it is "
                        "a credit/discount, a struck-out line, or a misread positive charge."
                    ),
                    source="deterministic",
                )
            )
            continue

        if not item.readable:
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label="unreadable",
                    severity="grey",
                    message="Could not read this line reliably — please edit before trusting totals.",
                    source="abstain",
                )
            )
            continue

        # Deterministic arithmetic mismatch ALWAYS outranks probabilistic structural labels
        if item.id in red_math_by_row:
            mf = red_math_by_row[item.id]
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label="math_mismatch",
                    severity="red",
                    confidence=None,
                    evaluable_confidence=None,
                    probs={},
                    message=mf.message,
                    source="deterministic",
                )
            )
            continue

        if item.item_type == "discount":
            row_flags.append(RowFlag(
                row_id=item.id, label="abstain", severity="grey",
                message="Credit or discount. Verify it against the summary.", source="deterministic",
            ))
            continue

        if quote.vendor_type in SECTORS or item.id in checks:
            key = checks.get(item.id)
            row_flags.append(RowFlag(
                row_id=item.id, label=key or "abstain",
                severity="amber" if key else "grey",
                message=PROMPTS[key].en if key else "Arithmetic only. Check the supporting document.",
                source="deterministic",
            ))
            continue

        if index >= MAX_ROWS_PER_BATCH:
            row_flags.append(RowFlag(
                row_id=item.id, label="abstain", severity="grey", source="abstain",
                message=f"Structural review covers the first {MAX_ROWS_PER_BATCH} rows. Check this row manually.",
            ))
            continue

        flag_entry = decisions.get(f"{item.id}_flag")
        eval_entry = decisions.get(f"{item.id}_evaluable")

        if not flag_entry or flag_entry.get("source") == "abstain" or flag_entry.get("top") is None:
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label="abstain",
                    severity="grey",
                    message="Decision service unavailable — review this line manually.",
                    source="abstain",
                )
            )
            continue

        top = str(flag_entry["top"])
        conf = float(flag_entry["confidence"]) if flag_entry.get("confidence") is not None else 0.0
        probs = flag_entry.get("probs") or {}
        src: DecisionSource = flag_entry["source"]
        evaluable_p = (
            float(eval_entry["confidence"])
            if eval_entry and eval_entry.get("confidence") is not None
            else None
        )

        # Hard abstention gate when row lacks enough spec to evaluate fairly
        clear_prob = float(probs["clear"]) if "clear" in probs else None
        non_clear_consensus = (
            top != "clear"
            and clear_prob is not None
            and clear_prob <= 0.15
            and conf >= 0.45
        )
        if (evaluable_p is None or evaluable_p < settings.evaluable_threshold) and top in {"clear", "missing_spec_or_brand"}:
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label="cannot_judge",
                    severity="grey",
                    confidence=conf,
                    evaluable_confidence=evaluable_p,
                    probs=probs,
                    message="Cannot judge fairly without spec (ask for brand, grade, or unit breakdown).",
                    source=src,
                )
            )
        elif top != "clear" and (conf >= settings.flag_threshold or non_clear_consensus):
            severity = "red" if item.id in math_row_ids else "amber"
            readable_label = top.replace("_", " ")
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label=top,
                    severity=severity,  # type: ignore[arg-type]
                    confidence=conf,
                    evaluable_confidence=evaluable_p,
                    probs=probs,
                    message=f"Flagged as {readable_label} ({round(conf * 100)}%).",
                    source=src,
                )
            )
        elif top == "clear" and conf >= settings.flag_threshold:
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label="clear",
                    severity="grey",
                    confidence=conf,
                    evaluable_confidence=evaluable_p,
                    probs=probs,
                    message=f"Clear — specific line item ({round(conf * 100)}%).",
                    source=src,
                )
            )
        else:
            row_flags.append(
                RowFlag(
                    row_id=item.id,
                    label="uncertain",
                    severity="grey",
                    confidence=conf,
                    evaluable_confidence=evaluable_p,
                    probs=probs,
                    message=f"Uncertain ({top.replace('_', ' ')} at {round(conf * 100)}%) — verify manually.",
                    source=src,
                )
            )

    if quote.vendor_type in SECTORS:
        return row_flags, []

    quote_checks = [
        ("missing_warranty", "Missing warranty", "No warranty or workmanship guarantee stated."),
        ("missing_timeline", "Missing timeline", "No firm delivery or completion timeline stated."),
    ]
    if quote.vendor_type == "garage":
        quote_checks.append(
            (
                "missing_old_part_return",
                "Old parts return missing",
                "No mention of returning replaced old parts for verification.",
            )
        )

    quote_flags: list[QuoteFlag] = []
    for code, label, msg in quote_checks:
        entry = decisions.get(code)
        if not entry or entry.get("source") == "abstain" or entry.get("confidence") is None:
            continue
        prob = float(entry["confidence"])
        if prob >= settings.flag_threshold:
            quote_flags.append(
                QuoteFlag(
                    code=code,
                    label=label,
                    severity="amber",
                    probability=prob,
                    message=f"{msg} ({round(prob * 100)}%)",
                    source=entry["source"],
                )
            )

    return row_flags, quote_flags


def audit_quote_with_prism(
    quote: Quote,
    math_findings: list[MathFinding],
    *,
    events: list[TelemetryEvent] | None = None,
) -> tuple[list[RowFlag], list[QuoteFlag]]:
    settings = get_settings()
    state = _build_audit_state(quote, math_findings)
    questions = _build_audit_questions(quote)
    decisions = decide(settings.prism_model, state, questions, events=events)
    return map_decisions_to_flags(quote, math_findings, decisions)
