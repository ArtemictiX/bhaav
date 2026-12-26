"""Per-product Sarvam live smoke test (isolated from the web app).

Usage (from backend/):
  uv run python scripts/smoke_test.py --layer clef
  uv run python scripts/smoke_test.py --layer prism
  uv run python scripts/smoke_test.py --layer llm
  uv run python scripts/smoke_test.py --layer tts
  uv run python scripts/smoke_test.py --layer stt
  uv run python scripts/smoke_test.py --layer translate
  uv run python scripts/smoke_test.py --layer rehearse
  uv run python scripts/smoke_test.py --layer extract
  uv run python scripts/smoke_test.py --layer all

Saves raw responses to backend/fixtures/raw/<layer>.json (gitignored) and
logs live vs cached/fallback execution sources separately.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.sarvam.client import get_client, to_data_uri
from app.sarvam.extract import EXTRACT_SCHEMA, strip_pii_fields
from app.sarvam.rehearse import BHAAV_KEYTERMS, start_rehearsal, step_rehearsal
from app.schemas import RehearseMessage, RehearseStartRequest, RehearseTurnRequest

SAMPLE_IMAGE = BACKEND_DIR / "fixtures" / "samples" / "synthetic_garage" / "image.png"


def _save_raw(layer: str, payload: Any) -> Path:
    out_dir = get_settings().raw_fixtures_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{layer}.json"
    clean_payload = strip_pii_fields(payload)
    out.write_text(json.dumps(clean_payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return out


def _dump(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    return obj


def test_clef() -> None:
    settings = get_settings()
    client = get_client()
    img_bytes = SAMPLE_IMAGE.read_bytes()
    data_uri = to_data_uri(img_bytes, "image/png")

    questions = {
        "is_quote_document": {
            "type": "noul",
            "instructions": "Is this image a quote, estimate, bill, or invoice?",
        },
        "is_legible": {
            "type": "noul",
            "instructions": "Are most line items and amounts clearly legible?",
        },
        "is_cropped": {
            "type": "noul",
            "instructions": "Are important edges or amounts cut off by cropping?",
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

    t0 = time.perf_counter()
    resp = client.decisions.create(
        model=settings.clef_model,
        state="Uploaded document photo",
        questions=questions,  # type: ignore[arg-type]
        request_options={"additional_body_parameters": {"images": [data_uri]}},
    )
    ms = int((time.perf_counter() - t0) * 1000)
    out = _save_raw("clef", {"source": "live", "ms": ms, "response": _dump(resp)})
    print(f"[clef] live OK in {ms} ms -> {out}")


def test_prism() -> None:
    settings = get_settings()
    client = get_client()
    state = json.dumps(
        {
            "vendor_type": "garage",
            "line_items": [
                {"id": "r1", "description": "Clutch overhaul", "amount": "8500"},
                {"id": "r2", "description": "Labour", "amount": "3200"},
                {"id": "r3", "description": "Misc consumables", "amount": "2400"},
                {"id": "r4", "description": "Clutch fitting", "amount": "1500"},
            ],
            "terms": {"warranty": None, "timeline": "to be confirmed", "old_parts": None},
        }
    )
    questions = {
        "r3_flag": {
            "type": "choice",
            "instructions": "Classify row r3 ('Misc consumables', 2400).",
            "criteria": {
                "clear": "Specific, itemized, unambiguous line item",
                "vague_lump_sum": "Vague catch-all or miscellaneous lump sum",
                "missing_spec_or_brand": "Missing part grade, brand, area, or spec",
                "possible_overlap_double_bill": "Likely overlaps with another row",
            },
        },
        "r3_evaluable": {
            "type": "noul",
            "instructions": "Is there enough specification to judge whether r3 is fair?",
        },
        "clarity_score": {
            "type": "score",
            "instructions": "Rate overall quote transparency.",
            "criteria": ["opaque", "poor", "partial", "clear"],
        },
    }
    t0 = time.perf_counter()
    resp = client.decisions.create(
        model=settings.prism_model,
        state=state,
        questions=questions,  # type: ignore[arg-type]
    )
    ms = int((time.perf_counter() - t0) * 1000)
    out = _save_raw("prism", {"source": "live", "ms": ms, "response": _dump(resp)})
    print(f"[prism] live OK in {ms} ms -> {out}")


def test_extract() -> None:
    client = get_client()
    schema = {
        "type": "object",
        "properties": {
            "document_type": {"type": "string"},
            "line_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "quantity": {"type": ["string", "number", "null"]},
                        "unit": {"type": ["string", "null"]},
                        "rate": {"type": ["string", "number", "null"]},
                        "amount": {"type": ["string", "number", "null"]},
                    },
                },
            },
            "subtotal": {"type": ["string", "number", "null"]},
            "tax_lines": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "rate_percent": {"type": ["string", "number", "null"]},
                        "amount": {"type": ["string", "number", "null"]},
                    },
                },
            },
            "total": {"type": ["string", "number", "null"]},
            "gstin_present": {"type": ["boolean", "null"]},
            "warranty": {"type": ["string", "null"]},
            "timeline": {"type": ["string", "null"]},
            "payment_terms": {"type": ["string", "null"]},
        },
    }

    t0 = time.perf_counter()
    img_bytes = SAMPLE_IMAGE.read_bytes()
    # Leave model omitted per sarvamai SDK spec (default sarvam-vision-v1; "sarvam-vision" returns 400 MODEL_INVALID).
    job = client.doc_ai.extract(
        file=[("synthetic_garage.png", img_bytes, "image/png")],
        schema=json.dumps(EXTRACT_SCHEMA),
        output_format="json",
        mode="basic",
        instructions="Extract line items, taxes, totals, and terms. Set gstin_present as a boolean only; never extract GSTIN strings or PII.",
    )
    lifecycle = [{"t_ms": int((time.perf_counter() - t0) * 1000), "event": "start", "data": _dump(job)}]

    deadline = time.perf_counter() + 180
    status_resp = None
    while time.perf_counter() < deadline:
        time.sleep(2.0)
        status_resp = client.doc_ai.get_status(job.job_id, run_id=job.run_id)
        lifecycle.append(
            {
                "t_ms": int((time.perf_counter() - t0) * 1000),
                "event": "poll",
                "status": status_resp.status,
            }
        )
        if status_resp.status in {"completed", "partially_completed", "failed", "rejected"}:
            break

    results = None
    if status_resp and status_resp.status in {"completed", "partially_completed"}:
        results = client.doc_ai.get_results(job.job_id, run_id=job.run_id, format="json")

    ms = int((time.perf_counter() - t0) * 1000)
    out = _save_raw(
        "extract",
        {
            "source": "live",
            "ms": ms,
            "lifecycle": lifecycle,
            "final_status": _dump(status_resp) if status_resp else None,
            "results": _dump(results) if results else None,
        },
    )
    print(f"[extract] live {status_resp.status if status_resp else 'timeout'} in {ms} ms -> {out}")


def test_llm() -> None:
    settings = get_settings()
    client = get_client()
    messages = [
        {"role": "system", "content": 'Return ONLY valid JSON: {"ok": true, "note": "..."}.'},
        {"role": "user", "content": "Draft one polite question asking for itemization of Misc consumables ₹2,400."},
    ]
    used_reasoning_effort: Any = "none"
    t0 = time.perf_counter()
    try:
        resp = client.chat.completions_v2(
            model=settings.llm_model,
            messages=messages,  # type: ignore[arg-type]
            temperature=0.1,
            reasoning_effort="none",
            response_format={"type": "json_object"},
        )
    except Exception as exc:
        print(f"[llm] reasoning_effort='none' failed ({exc}); retrying without reasoning_effort")
        used_reasoning_effort = "omitted"
        resp = client.chat.completions_v2(
            model=settings.llm_model,
            messages=messages,  # type: ignore[arg-type]
            temperature=0.1,
            response_format={"type": "json_object"},
        )
    ms = int((time.perf_counter() - t0) * 1000)
    out = _save_raw("llm", {"source": "live", "ms": ms, "reasoning_effort_used": used_reasoning_effort, "response": _dump(resp)})
    print(f"[llm] live OK ({used_reasoning_effort}) in {ms} ms -> {out}")


def test_tts() -> bytes:
    client = get_client()
    text = "अरे सर, इसमें ओरिजिनल पार्ट डाला है, ₹2,400 से कम नहीं हो पाएगा!"
    t0 = time.perf_counter()
    resp = client.text_to_speech.convert(
        text=text,
        language_code="hi-IN",
        speaker="amit_hi_conversational",
        model="bulbul:v4-flash",
        enable_preprocessing=True,
        output_audio_codec="mp3",
    )
    ms = int((time.perf_counter() - t0) * 1000)
    audio_b64 = resp.audios[0] if resp.audios else ""
    audio_bytes = base64.b64decode(audio_b64) if audio_b64 else b""
    out = _save_raw(
        "tts",
        {
            "source": "live",
            "ms": ms,
            "chars": len(text),
            "audio_count": len(resp.audios),
            "audio_bytes": len(audio_bytes),
        },
    )
    print(f"[tts] live OK in {ms} ms ({len(audio_bytes)} bytes) -> {out}")
    return audio_bytes


def test_stt() -> None:
    """Verify Saaras v4 transcription on a live synthesized Hindi+INR audio clip."""
    client = get_client()
    prompt_text = "कृपया Misc consumables ₹2,400 का आइटमाइज्ड ब्रेकअप और GSTIN बिल दे दीजिए।"
    t_gen = time.perf_counter()
    tts_resp = client.text_to_speech.convert(
        text=prompt_text,
        language_code="hi-IN",
        speaker="amit_hi_conversational",
        model="bulbul:v4-flash",
        enable_preprocessing=True,
        output_audio_codec="mp3",
    )
    gen_ms = int((time.perf_counter() - t_gen) * 1000)
    audio_bytes = base64.b64decode(tts_resp.audios[0])

    t0 = time.perf_counter()
    stt_resp = client.speech_to_text.transcribe(
        file=("smoke_hi.mp3", audio_bytes, "audio/mpeg"),
        model="saaras:v4",
        mode="codemix",
        language_code="unknown",
        input_audio_codec="mp3",
        keyterms=BHAAV_KEYTERMS,
    )
    ms = int((time.perf_counter() - t0) * 1000)
    out = _save_raw(
        "stt",
        {
            "source": "live",
            "tts_gen_ms": gen_ms,
            "stt_ms": ms,
            "expected_text": prompt_text,
            "response": _dump(stt_resp),
        },
    )
    print(f"[stt] live OK in {ms} ms -> lang={stt_resp.language_code} | {out}")


def test_rehearse() -> None:
    """Verify 2-turn Hindi and 2-turn English rehearsals end-to-end (Prism + 105B-Conv + Bulbul)."""
    results: dict[str, Any] = {}
    for lang, turn1, turn2 in [
        (
            "hi-IN",
            "कृपया सर, Misc consumables ₹2,400 में क्या-क्या शामिल है उसका आइटमाइज्ड ब्रेकअप बता दीजिए।",
            "धन्यवाद सर, अपडेटेड बिल और वारंटी लिखकर व्हाट्सएप कर दीजिए।",
        ),
        (
            "en-IN",
            "Could you please share an itemized breakdown of Misc consumables ₹2,400 before we finalize?",
            "Thanks — please confirm the OEM part brand and warranty on the revised quote.",
        ),
    ]:
        start_req = RehearseStartRequest(
            vendor_type="garage",
            row_id="r3",
            row_description="Misc consumables",
            row_amount="2400",
            flag_label="vague_lump_sum",
            lang=lang,  # type: ignore[arg-type]
            generate_audio=True,
        )
        s = start_rehearsal(start_req)
        history = [RehearseMessage(role="vendor", text=s.vendor_reply)]

        t1 = step_rehearsal(
            RehearseTurnRequest(
                vendor_type="garage",
                row_id="r3",
                row_description="Misc consumables",
                row_amount="2400",
                flag_label="vague_lump_sum",
                lang=lang,  # type: ignore[arg-type]
                history=history,
                user_text=turn1,
                generate_audio=True,
            )
        )
        history.extend([RehearseMessage(role="user", text=turn1), RehearseMessage(role="vendor", text=t1.vendor_reply)])

        t2 = step_rehearsal(
            RehearseTurnRequest(
                vendor_type="garage",
                row_id="r3",
                row_description="Misc consumables",
                row_amount="2400",
                flag_label="vague_lump_sum",
                lang=lang,  # type: ignore[arg-type]
                history=history,
                user_text=turn2,
                generate_audio=True,
            )
        )
        start_sources = {e.source for e in s.telemetry}
        t1_sources = {e.source for e in t1.telemetry}
        t2_sources = {e.source for e in t2.telemetry}
        all_sources = sorted(start_sources | t1_sources | t2_sources)

        def _has_primary_v4_audio(turn_resp: Any) -> bool:
            return bool(turn_resp.audio_base64) and any(
                e.product == "Bulbul" and e.model == "bulbul:v4-flash" and e.source == "live"
                for e in turn_resp.telemetry
            )

        def _used_v3_fallback(turn_resp: Any) -> bool:
            return any(
                e.product == "Bulbul" and (e.model == "bulbul:v3" or e.source == "fallback")
                for e in turn_resp.telemetry
            )

        primary_audio_ok = (
            _has_primary_v4_audio(s) and _has_primary_v4_audio(t1) and _has_primary_v4_audio(t2)
        )
        any_audio_ok = bool(s.audio_base64 and t1.audio_base64 and t2.audio_base64)
        degraded_v3 = _used_v3_fallback(s) or _used_v3_fallback(t1) or _used_v3_fallback(t2)
        live_meters_ok = (
            t1.meters is not None
            and t2.meters is not None
            and t1.meters.source == "sarvam-prism"
            and t2.meters.source == "sarvam-prism"
        )
        no_fixture_or_template = not any(
            src in {"fixture", "template", "abstain"} for src in all_sources
        )
        passed = primary_audio_ok and live_meters_ok and no_fixture_or_template and not degraded_v3

        results[lang] = {
            "passed_live_assertions": passed,
            "primary_v4_audio_ok": primary_audio_ok,
            "any_audio_ok": any_audio_ok,
            "degraded_v3_fallback": degraded_v3,
            "live_meters_ok": live_meters_ok,
            "sources": all_sources,
            "start": {
                "reply": s.vendor_reply,
                "has_audio": bool(s.audio_base64),
                "primary_v4_audio": _has_primary_v4_audio(s),
                "telemetry": [e.model_dump() for e in s.telemetry],
            },
            "turn1": {
                "reply": t1.vendor_reply,
                "meters": t1.meters.model_dump() if t1.meters else None,
                "has_audio": bool(t1.audio_base64),
                "primary_v4_audio": _has_primary_v4_audio(t1),
                "telemetry": [e.model_dump() for e in t1.telemetry],
            },
            "turn2": {
                "reply": t2.vendor_reply,
                "meters": t2.meters.model_dump() if t2.meters else None,
                "has_audio": bool(t2.audio_base64),
                "primary_v4_audio": _has_primary_v4_audio(t2),
                "telemetry": [e.model_dump() for e in t2.telemetry],
            },
        }
        status_tag = (
            "LIVE OK (bulbul:v4-flash + prism)"
            if passed
            else "DEGRADED (bulbul:v3 fallback)"
            if (degraded_v3 and any_audio_ok and live_meters_ok and no_fixture_or_template)
            else "FAILED LIVE CHECK"
        )
        print(
            f"[rehearse:{lang}] {status_tag} | sources={all_sources} | "
            f"live_meters={live_meters_ok} | v4_audio={primary_audio_ok} | v3_fallback={degraded_v3}"
        )

    out = _save_raw("rehearse", results)
    print(f"[rehearse] saved -> {out}")
    if not all(v["passed_live_assertions"] for v in results.values()):
        print(
            "ERROR: Rehearsal smoke test did not satisfy primary live assertions "
            "(requires bulbul:v4-flash live audio + sarvam-prism meters on every turn without fallback)."
        )
        sys.exit(1)


def test_translate() -> None:
    from app.sarvam.translate import translate_text

    sample = "On this ₹18880 estimate, we found a ₹400 arithmetic discrepancy. Please share an itemized breakup."
    t0 = time.perf_counter()
    events: list = []
    translated, src = translate_text(sample, "bn-IN", source_lang="en-IN", events=events)
    ms = int((time.perf_counter() - t0) * 1000)
    out = _save_raw(
        "translate",
        {
            "source": src,
            "ms": ms,
            "target_lang": "bn-IN",
            "input": sample,
            "translated": translated,
            "telemetry": [_dump(e) for e in events],
        },
    )
    print(f"[translate] {src} OK in {ms} ms -> bn-IN | {out}")
    if src != "live":
        print("ERROR: Translation smoke test did not return live Mayura output.")
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--layer",
        choices=["clef", "extract", "prism", "llm", "tts", "stt", "translate", "rehearse", "all"],
        required=True,
    )
    args = parser.parse_args()

    settings = get_settings()
    if not settings.key_configured:
        print("ERROR: SARVAM_API_KEY is not set in backend/.env. Aborting without API calls.")
        sys.exit(2)
    if settings.bhaav_mode != "live":
        print(
            f"ERROR: BHAAV_MODE is '{settings.bhaav_mode}' in backend/.env. "
            "Set BHAAV_MODE=live before running live smoke tests."
        )
        sys.exit(2)

    if not SAMPLE_IMAGE.exists():
        from make_synthetic_sample import build_all_samples
        build_all_samples()

    order = (
        ["clef", "prism", "llm", "tts", "stt", "translate", "rehearse", "extract"]
        if args.layer == "all"
        else [args.layer]
    )
    runners = {
        "clef": test_clef,
        "extract": test_extract,
        "prism": test_prism,
        "llm": test_llm,
        "tts": test_tts,
        "stt": test_stt,
        "translate": test_translate,
        "rehearse": test_rehearse,
    }
    for name in order:
        runners[name]()


if __name__ == "__main__":
    main()
