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
    from app.sarvam.client import request_options
    resp = client.decisions.create(
        model=settings.clef_model,
        state="Uploaded document photo",
        questions=questions,  # type: ignore[arg-type]
        request_options={**request_options(operation="clef", mode=settings.clef_model), "additional_body_parameters": {"images": [data_uri]}},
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
    from app.sarvam.client import request_options
    resp = client.decisions.create(
        model=settings.prism_model,
        state=state,
        questions=questions,  # type: ignore[arg-type]
        request_options=request_options(operation="prism", mode=settings.prism_model),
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
    from app.sarvam.client import request_options
    img_bytes = SAMPLE_IMAGE.read_bytes()
    # Leave model omitted per sarvamai SDK spec (default sarvam-vision-v1; "sarvam-vision" returns 400 MODEL_INVALID).
    job = client.doc_ai.extract(
        file=[("synthetic_garage.png", img_bytes, "image/png")],
        schema=json.dumps(EXTRACT_SCHEMA),
        output_format="json",
        mode="basic",
        instructions="Extract line items, taxes, totals, and terms. Set gstin_present as a boolean only; never extract GSTIN strings or PII.",
        request_options=request_options(operation="extract", mode="basic", pages=1),
    )
    lifecycle = [{"t_ms": int((time.perf_counter() - t0) * 1000), "event": "start", "data": _dump(job)}]

    deadline = time.perf_counter() + 180
    status_resp = None
    while time.perf_counter() < deadline:
        time.sleep(2.0)
        status_resp = client.doc_ai.get_status(job.job_id, run_id=job.run_id, request_options=request_options(submission=False))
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
        results = client.doc_ai.get_results(job.job_id, run_id=job.run_id, format="json", request_options=request_options(submission=False))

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
    from app.sarvam.client import request_options
    t0 = time.perf_counter()
    try:
        resp = client.chat.completions_v2(
            model=settings.llm_model,
            messages=messages,  # type: ignore[arg-type]
            temperature=0.1,
            reasoning_effort="none",
            response_format={"type": "json_object"},
            request_options=request_options(operation="llm", mode=settings.llm_model),
        )
    except TypeError as exc:
        if "reasoning_effort" not in str(exc):
            raise
        print(f"[llm] reasoning_effort='none' unsupported ({exc}); retrying without reasoning_effort")
        used_reasoning_effort = "omitted"
        resp = client.chat.completions_v2(
            model=settings.llm_model,
            messages=messages,  # type: ignore[arg-type]
            temperature=0.1,
            response_format={"type": "json_object"},
            request_options=request_options(operation="llm", mode=settings.llm_model, is_retry=True),
        )
    ms = int((time.perf_counter() - t0) * 1000)
    out = _save_raw("llm", {"source": "live", "ms": ms, "reasoning_effort_used": used_reasoning_effort, "response": _dump(resp)})
    print(f"[llm] live OK ({used_reasoning_effort}) in {ms} ms -> {out}")


def test_tts() -> bytes:
    client = get_client()
    text = "अरे सर, इसमें ओरिजिनल पार्ट डाला है, ₹2,400 से कम नहीं हो पाएगा!"
    t0 = time.perf_counter()
    from app.sarvam.client import request_options
    resp = client.text_to_speech.convert(
        text=text,
        language_code="hi-IN",
        speaker="amit_hi_conversational",
        model="bulbul:v4-flash",
        enable_preprocessing=True,
        output_audio_codec="mp3",
        request_options=request_options(operation="tts", mode="bulbul:v4-flash", chars=max(1, len(text))),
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
    from app.sarvam.client import request_options
    t_gen = time.perf_counter()
    tts_resp = client.text_to_speech.convert(
        text=prompt_text,
        language_code="hi-IN",
        speaker="amit_hi_conversational",
        model="bulbul:v4-flash",
        enable_preprocessing=True,
        output_audio_codec="mp3",
        request_options=request_options(operation="tts", mode="bulbul:v4-flash", chars=max(1, len(prompt_text))),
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
        request_options=request_options(operation="stt", mode="saaras:v4"),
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


def check_priced_lines(path: Path, consent: bool) -> None:
    """One private, explicitly authorised recording. No transcript or audio output."""
    import io
    import wave
    from decimal import Decimal

    from app.sarvam.dictate import dictate_line_items

    if not consent:
        raise SystemExit(2)
    try:
        with path.open("rb") as src:
            raw = src.read(900_001)
        if len(raw) > 900_000:
            raise ValueError
        with wave.open(io.BytesIO(raw), "rb") as wav:
            frames = wav.getnframes()
            if ((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 16000)
                    or not 0 < frames <= 25 * 16000):
                raise ValueError
            pcm = wav.readframes(frames)
            if len(pcm) != frames * 2 or not any(pcm):
                raise ValueError
    except (OSError, EOFError, ValueError, wave.Error):
        print("Use a non-silent 16 kHz mono PCM16 WAV up to 25 seconds.")
        raise SystemExit(2) from None

    clean = io.BytesIO()
    with wave.open(clean, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(pcm)
    res = dictate_line_items(clean.getvalue(), "items.wav", "audio/wav", lang="en-IN")
    rows = [(r.description.casefold().strip(), r.amount) for r in res.items]
    if (res.source != "live" or res.degraded or any(r.needs_review for r in res.items)
            or rows != [("wiring", Decimal("1700")), ("visit fee", Decimal("300"))]):
        print("FAIL: expected two verified item names and amounts from live Dictate.")
        raise SystemExit(1)
    print("PASS: two priced Dictate rows matched. No recording or transcript saved by this check.")


def test_dictate() -> None:
    from app.sarvam.dictate import dictate_line_items

    clip_path = get_settings().samples_dir / "synthetic_garage" / "verdicts" / "hi-IN.mp3"
    if not clip_path.is_file():
        print("ERROR: Bundled synthetic garage hi-IN.mp3 clip not found.")
        sys.exit(2)
    raw = clip_path.read_bytes()
    res = dictate_line_items(raw, "synthetic_hi.mp3", "audio/mpeg", lang="hi-IN")
    if res.source != "live" or not (res.cleaned_text.strip() or res.transcript.strip()):
        print("ERROR: Dictate transcription smoke test did not return non-empty live transcript.")
        sys.exit(1)
    print("PASS: bundled verdict transcription only. Priced lines untested.")


def test_token_factory() -> None:
    from app.sarvam.token_factory import suggest_compare_matches
    from app.schemas import CompareMatchRequest

    req = CompareMatchRequest.model_validate({
        "revision": "smoke-tf-1",
        "estimate_rows": [
            {"id": "e1", "description": "मज़दूरी और फिटिंग"},
            {"id": "e2", "description": "Engine oil change"},
        ],
        "final_rows": [
            {"id": "f1", "description": "Labour and fitting charges"},
            {"id": "f2", "description": "Synthetic engine oil"},
        ],
    })
    res = suggest_compare_matches(req)
    out = _save_raw("token_factory", res.model_dump(mode="json"))
    by_est = {m.estimate_row_id: m for m in res.matches}
    matched_semantic = (
        "e1" in by_est and by_est["e1"].final_row_id == "f1" and not by_est["e1"].ambiguous
        and "e2" in by_est and by_est["e2"].final_row_id == "f2" and not by_est["e2"].ambiguous
    )
    print(f"[token_factory] {res.source} OK matches={len(res.matches)} semantic={matched_semantic} -> {out}")
    if res.source != "live" or not matched_semantic:
        print("ERROR: Token Factory embeddings smoke test did not match Hindi e1->f1 and e2->f2 cleanly.")
        sys.exit(1)


def test_content_studio(
    ref_audio_path: str | None,
    confirmed_own_voice: bool,
    confirm_script_sha256: str | None = None,
) -> None:
    import hashlib
    from app.sarvam.content_studio import (
        MAX_DECODED_AUDIO_BYTES,
        consent_binding_hash,
        preview_family_voice_script,
        synthesize_family_voice,
    )
    from app.schemas import FamilyVoiceRequest, Quote

    quote = Quote.model_validate({
        "vendor_type": "garage",
        "line_items": [{"id": "r1", "description": "Engine oil", "amount": "2000.00"}],
        "subtotal_stated": "2000.00",
        "total_stated": "2000.00",
    })
    prev = preview_family_voice_script(quote, "en-IN")
    print(f"[content_studio] Preview script: {prev.script}")
    print(f"[content_studio] Preview script SHA-256: {prev.script_sha256}")

    if not ref_audio_path or not confirmed_own_voice or confirm_script_sha256 != prev.script_sha256:
        print(
            "ERROR: --layer content_studio requires --ref-audio <mono-16bit.wav>, "
            "--i-confirm-own-voice, AND --confirm-script-sha256 matching the preview hash above."
        )
        sys.exit(2)
    p = Path(ref_audio_path)
    if not p.is_file() or p.suffix.lower() != ".wav":
        print("ERROR: --ref-audio must be an existing mono 16-bit PCM .wav file.")
        sys.exit(2)
    if p.stat().st_size > MAX_DECODED_AUDIO_BYTES:
        print(f"ERROR: --ref-audio exceeds {MAX_DECODED_AUDIO_BYTES // 1024} KiB limit.")
        sys.exit(2)
    raw = p.read_bytes()
    binding = consent_binding_hash("en-IN", prev.script_sha256, hashlib.sha256(raw).hexdigest())
    req = FamilyVoiceRequest(
        quote=quote,
        lang="en-IN",
        consent_own_voice=True,
        consent_statement_sha256=binding,
        challenge_id=prev.challenge_id,
        audio_mime="audio/wav",
        audio_base64=base64.b64encode(raw).decode("ascii"),
    )
    res = synthesize_family_voice(req)
    out = _save_raw("content_studio", {"lang": res.lang, "source": res.source, "audio_bytes": len(base64.b64decode(res.audio_base64))})
    print(f"[content_studio] {res.source} OK -> {out}")


def build_smoke_plan(order: list[str], settings: Any) -> list[Any]:
    """Return worst-case BatchCharge plan including primary calls, compat retries, and fallbacks."""
    from app.pricing import BatchCharge

    layer_charges: dict[str, list[BatchCharge]] = {
        "clef": [BatchCharge("clef", mode=settings.clef_model)],
        "prism": [BatchCharge("prism", mode=settings.prism_model)],
        # Include 1 compat retry if reasoning_effort kwarg is unsupported by an older SDK.
        "llm": [BatchCharge("llm", mode=settings.llm_model, max_retries=1)],
        "tts": [BatchCharge("tts", mode="bulbul:v4-flash", chars=80)],
        "stt": [BatchCharge("tts", mode="bulbul:v4-flash", chars=80), BatchCharge("stt", mode="saaras:v4")],
        "translate": [BatchCharge("translate", mode=settings.translate_model, chars=250)],
        # Rehearse runs 2 languages (hi-IN, en-IN):
        # 2 opening TTS + 4 turns * (Prism + sarvam-105b-conversations + Bulbul v4 Flash) = 14 primary calls,
        # plus Prism retries (4), compat retries (4) and fallback branches (4 Prism->105B + 6 Bulbul v4->v3).
        "rehearse": (
            [BatchCharge("tts", mode="bulbul:v4-flash", chars=400) for _ in range(6)]
            + [BatchCharge("tts", mode="bulbul:v3", chars=400) for _ in range(6)]
            + [BatchCharge("prism", mode=settings.prism_model, max_retries=1) for _ in range(4)]
            + [BatchCharge("llm", mode=settings.llm_model) for _ in range(4)]
            + [BatchCharge("llm", mode="sarvam-105b-conversations", max_retries=1) for _ in range(4)]
        ),
        "extract": [BatchCharge("extract", mode="basic", pages=1)],
        "dictate": [BatchCharge("dictate", mode="dictate")],
        "token_factory": [BatchCharge("embeddings", mode="embeddinggemma-2")],
        "content_studio": [BatchCharge("voice_clone", mode="bulbul:v4-clone")],
    }
    return [charge for name in order for charge in layer_charges[name]]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--layer",
        choices=[
            "clef", "extract", "prism", "llm", "tts", "stt", "translate",
            "rehearse", "dictate", "token_factory", "content_studio", "all",
        ],
        required=True,
    )
    parser.add_argument(
        "--max-calls",
        type=int,
        required=True,
        help="Required explicit per-run CLI provider-submission ceiling (separate from SQLite PROVIDER_CALL_LEDGER).",
    )
    parser.add_argument(
        "--max-paise",
        type=int,
        required=True,
        help="Required explicit per-run CLI integer-paise spend ceiling (100 paise = ₹1.00; upfront batch refusal).",
    )
    parser.add_argument("--ref-audio", default=None, help="Own-voice mono 16-bit PCM WAV path for --layer content_studio only.")
    parser.add_argument("--i-confirm-own-voice", action="store_true", help="Required for own-voice Content Studio and --dictate-lines.")
    parser.add_argument("--confirm-script-sha256", default=None, help="Exact SHA-256 of previewed script for --layer content_studio.")
    parser.add_argument("--dictate-lines", type=Path, help="Own WAV saying Wiring 1700 and visit fee 300")
    args = parser.parse_args(argv)
    if args.dictate_lines is not None and (args.layer != "dictate" or not args.i_confirm_own_voice):
        parser.error("--dictate-lines requires --layer dictate and --i-confirm-own-voice")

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
    if args.max_calls <= 0:
        print("ERROR: --max-calls must be positive.")
        sys.exit(2)
    if args.max_paise <= 0:
        print("ERROR: --max-paise must be positive.")
        sys.exit(2)

    order = (
        ["clef", "prism", "llm", "tts", "stt", "translate", "rehearse", "extract"]
        if args.layer == "all"
        else [args.layer]
    )

    from app import ratelimit

    planned = build_smoke_plan(order, settings)
    effective_paise = (
        min(settings.max_daily_spend_paise, args.max_paise)
        if settings.max_daily_spend_paise is not None
        else args.max_paise
    )
    effective_calls = min(settings.max_daily_provider_calls, args.max_calls)
    guard = ratelimit.BatchBudgetGuard(
        planned,
        budget_paise=effective_paise,
        ledger_path=settings.provider_call_ledger,
        max_daily_paise=settings.max_daily_spend_paise,
        max_daily_calls=effective_calls,
    )

    if not SAMPLE_IMAGE.exists():
        from make_synthetic_sample import build_all_samples
        build_all_samples()
    runners = {
        "clef": test_clef,
        "extract": test_extract,
        "prism": test_prism,
        "llm": test_llm,
        "tts": test_tts,
        "stt": test_stt,
        "translate": test_translate,
        "rehearse": test_rehearse,
        "dictate": (lambda: check_priced_lines(args.dictate_lines, args.i_confirm_own_voice))
        if args.dictate_lines is not None else test_dictate,
        "token_factory": test_token_factory,
        "content_studio": lambda: test_content_studio(args.ref_audio, args.i_confirm_own_voice, args.confirm_script_sha256),
    }
    # Bind the validated BatchBudgetGuard directly into runtime context (single reservation per call, no double charge).
    with ratelimit.budget_context(timeout_seconds=300.0, guard=guard):
        for name in order:
            runners[name]()


if __name__ == "__main__":
    main()
