from __future__ import annotations

import json
import time
from typing import Any

from fastapi import HTTPException

from app.cache import cache_get, cache_set, demo_cache_key
from app.config import get_settings
from app.sarvam.client import get_client, request_options, to_data_uri
from app.schemas import PreflightResult, TelemetryEvent
from app.telemetry import make_event

PREFLIGHT_QUESTIONS: dict[str, dict[str, Any]] = {
    "is_quote_document": {
        "type": "noul",
        "instructions": "Is this image a quote, estimate, job card, bill, or invoice?",
    },
    "is_legible": {
        "type": "noul",
        "instructions": "Are most line items and amounts clearly legible?",
    },
    "is_cropped": {
        "type": "noul",
        "instructions": "Are important edges, rows, or amounts cut off by cropping?",
    },
    "writing_style": {
        "type": "choice",
        "instructions": "What is the primary writing style of this document?",
        "criteria": {
            "printed": "Machine-printed or typed text",
            "handwritten": "Mostly handwritten text",
            "mixed": "Mix of printed template and handwritten entries",
        },
    },
    "totals_visible": {
        "type": "noul",
        "instructions": "Is a subtotal or grand total visible on the document?",
    },
}


def _build_result(
    answers: dict[str, Any],
    *,
    source: str,
) -> PreflightResult:
    def _noul(name: str) -> float | None:
        ans = answers.get(name)
        if isinstance(ans, dict) and "noul" in ans:
            return float(ans["noul"])
        if hasattr(ans, "noul"):
            return float(ans.noul)
        return None

    def _choice(name: str) -> tuple[str | None, float | None]:
        ans = answers.get(name)
        if isinstance(ans, dict) and "choice" in ans:
            return str(ans["choice"]), float(ans.get("confidence", 0.0))
        if hasattr(ans, "choice"):
            return str(ans.choice), float(getattr(ans, "confidence", 0.0))
        return None, None

    is_quote = _noul("is_quote_document")
    is_legible = _noul("is_legible")
    is_cropped = _noul("is_cropped")
    totals_visible = _noul("totals_visible")
    style, style_conf = _choice("writing_style")

    warnings: list[str] = []
    if is_quote is not None and is_quote < 0.5:
        warnings.append("This may not be a quote, estimate, or bill.")
    if is_legible is not None and is_legible < 0.5:
        warnings.append("Text looks hard to read — consider retaking in brighter light.")
    if is_cropped is not None and is_cropped >= 0.6:
        warnings.append("Edges or totals may be cropped out of frame.")
    if totals_visible is not None and totals_visible < 0.5:
        warnings.append("No subtotal or grand total is clearly visible.")

    proceed = True
    if is_legible is not None and is_legible < 0.5:
        proceed = False
    if is_quote is not None and is_quote < 0.5:
        proceed = False

    return PreflightResult(
        is_quote_document=is_quote,
        is_legible=is_legible,
        is_cropped=is_cropped,
        totals_visible=totals_visible,
        writing_style=style,
        writing_style_confidence=style_conf,
        proceed_recommended=proceed,
        warnings=warnings,
        source=source,  # type: ignore[arg-type]
    )


def run_preflight(
    image_bytes: bytes,
    mime_type: str,
    *,
    sample_id: str | None = None,
    events: list[TelemetryEvent] | None = None,
) -> PreflightResult:
    settings = get_settings()

    if settings.bhaav_mode == "fixture" or sample_id is not None and not settings.key_configured:
        if sample_id is not None:
            fx = settings.samples_dir / sample_id / "preflight.json"
            if fx.exists():
                data = json.loads(fx.read_text(encoding="utf-8"))
                if events is not None:
                    events.append(make_event("clef", settings.clef_model, 0, source="fixture", note="preloaded sample"))
                return PreflightResult.model_validate(data)
        if settings.bhaav_mode == "fixture":
            if events is not None:
                events.append(make_event("clef", settings.clef_model, 0, source="abstain", note="fixture mode: no cached preflight"))
            return PreflightResult(
                proceed_recommended=True,
                warnings=["Running in fixture mode without a cached pre-flight for this upload."],
                source="abstain",
            )

    if mime_type == "application/pdf":
        # clef takes images; for PDFs we pass straight through to Doc AI Extract
        if events is not None:
            events.append(make_event("clef", settings.clef_model, 0, source="abstain", note="PDF skipped pre-flight"))
        return PreflightResult(
            proceed_recommended=True,
            warnings=["Pre-flight image check skipped for PDF; proceeding to Document AI Extract."],
            source="abstain",
        )

    cache_key = demo_cache_key(image_bytes, sample_id, settings.clef_model, "preflight_v1")
    cached = cache_get(cache_key) if cache_key else None
    if cached is not None:
        if events is not None:
            events.append(make_event("clef", settings.clef_model, 0, source="cache"))
        return PreflightResult.model_validate(cached)

    client = get_client()
    data_uri = to_data_uri(image_bytes, mime_type)

    t0 = time.perf_counter()
    try:
        resp = client.decisions.create(
            model=settings.clef_model,
            state="Uploaded document photo",
            questions=PREFLIGHT_QUESTIONS,  # type: ignore[arg-type]
            request_options={
                **request_options(operation="clef", mode=settings.clef_model),
                "additional_body_parameters": {"images": [data_uri]},
            },
        )
        ms = int((time.perf_counter() - t0) * 1000)
        dumped = resp.model_dump()
        result = _build_result(dumped.get("answers", {}), source="clef")
        input_tokens = getattr(getattr(resp, "usage", None), "input_tokens", None)
        if cache_key:
            cache_set(cache_key, result.model_dump())
        if events is not None:
            events.append(
                make_event(
                    "clef",
                    settings.clef_model,
                    ms,
                    source="live",
                    input_tokens=input_tokens,
                    output_tokens=0,
                )
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        if events is not None:
            events.append(
                make_event(
                    "clef",
                    settings.clef_model,
                    ms,
                    source="abstain",
                    note=f"clef failed: {type(exc).__name__}",
                )
            )
        return PreflightResult(
            proceed_recommended=True,
            warnings=[f"Pre-flight check unavailable ({type(exc).__name__}); you can still try extracting."],
            source="abstain",
        )
