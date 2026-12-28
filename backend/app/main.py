from __future__ import annotations

import json
from ipaddress import ip_address
from typing import Any, Literal

from anyio import from_thread
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.mcp_server import router as mcp_router
from app.sectors import SECTORS, resolve_sector
from app.diff_engine import budget_preview, compare_quotes, prepare_service_note
from app.receipt_check import ReceiptRequest, check_receipt
from app.schemas import BudgetPreviewRequest, ServiceRequest
from app.india_rules import audit_india_rules
from app.math_engine import audit_math, audit_totals, build_verdict_text
from app.ratelimit import check_and_increment_upload, live_concurrency_guard, validate_public_budget
from app.sarvam.content_studio import (
    MAX_FAMILY_VOICE_BODY_BYTES,
    content_studio_live_available,
    preview_family_voice_script,
    synthesize_family_voice,
)
from app.sarvam.decisions import audit_quote_with_prism, map_decisions_to_flags
from app.sarvam.dictate import DEFAULT_FIXTURE_SAMPLE, dictate_line_items
from app.sarvam.extract import run_extract, verified_upload_pages
from app.sarvam.token_factory import suggest_compare_matches
from app.sarvam.voice_agent import CallRequest, CallScript, practice_call, practice_audio
from app.sarvam.samvaad import router as samvaad_router, voice_available
from app.sarvam.preflight import run_preflight
from app.sarvam.questions import LangCode, generate_questions, template_questions
from app.sarvam.rehearse import (
    _recorded_garage_verdict,
    speak_verdict,
    start_rehearsal,
    step_rehearsal,
    transcribe_rehearsal_audio,
)
from app.sarvam.translate import SUPPORTED_LANGUAGES, translate_text
from app.sarvam.ask import router as ask_router
from app.schemas import (
    AnalyzeResponse,
    AuditResult,
    CompareMatchRequest,
    CompareMatchResponse,
    CompareRequest,
    CompareResult,
    DictateItemsResponse,
    FamilyVoicePreviewRequest,
    FamilyVoicePreviewResponse,
    FamilyVoiceRequest,
    PreflightResult,
    Quote,
    RehearseStartRequest,
    RehearseTurnRequest,
    RehearseTurnResponse,
    SampleMeta,
    TelemetryEvent,
    TranscribeResponse,
    TranslateDraftRequest,
    TranslateDraftResponse,
    VerdictSpeakRequest,
    VerdictSpeakResponse,
)
from app.telemetry import make_event
from app.whatsapp import build_whatsapp_composer

ALLOWED_MIME_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "application/pdf": "pdf",
}

ALLOWED_AUDIO_PREFIXES = (
    "audio/webm",
    "audio/wav",
    "audio/x-wav",
    "audio/mpeg",
    "audio/mp3",
    "audio/ogg",
    "audio/mp4",
    "video/webm",
)

app = FastAPI(title="BHAAV API", version="0.2.0")
app.include_router(samvaad_router)
app.include_router(ask_router)
app.include_router(mcp_router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Keep the frontend's field paths without echoing pasted values or arbitrary keys.
    detail = []
    for error in exc.errors():
        loc = list(error["loc"])
        message = error["msg"]
        if error["type"] == "extra_forbidden":
            message = "Use quantity instead of qty." if loc[-1] == "qty" else "Unknown field. Check the quote schema."
            loc.pop()
        detail.append({"type": error["type"], "loc": loc, "msg": message})
    return JSONResponse(status_code=422, content={"detail": detail}, headers={"Cache-Control": "no-store"})

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins_list,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


def _confirm_public_upload(confirmation: str | None) -> None:
    settings = get_settings()
    if settings.require_https_origins and settings.bhaav_mode == "live" and confirmation != "redacted-v1":
        raise HTTPException(422, "Confirm redaction and Sarvam processing for this document.")


async def _read_upload(file: UploadFile) -> tuple[bytes, str, str]:
    settings = get_settings()
    content_type = (file.content_type or "").lower().strip()
    if content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Unsupported file type. Upload a PNG, JPEG, or PDF.",
        )
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.max_upload_mb} MB limit.",
        )
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    norm_mime = "image/jpeg" if content_type == "image/jpg" else content_type
    filename = f"upload.{ALLOWED_MIME_TYPES[content_type]}"
    await run_in_threadpool(verified_upload_pages, data, norm_mime)
    return data, filename, norm_mime


def _list_sample_metas() -> list[SampleMeta]:
    settings = get_settings()
    if not settings.samples_dir.exists():
        return []
    metas: list[SampleMeta] = []
    for sub in sorted(settings.samples_dir.iterdir()):
        if not sub.is_dir() or not (sub / "image.png").exists():
            continue
        extract_path = sub / "extract.json"
        vendor_type = "other"
        if extract_path.exists():
            try:
                vendor_type = json.loads(extract_path.read_text(encoding="utf-8")).get("vendor_type", "other")
            except (OSError, json.JSONDecodeError):
                pass
        meta_path = sub / "meta.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                metas.append(
                    SampleMeta(
                        id=sub.name,
                        title=meta.get("title", sub.name),
                        vendor_type=meta.get("vendor_type", vendor_type),
                        description=meta.get("description", ""),
                        synthetic=bool(meta.get("synthetic", True)),
                        image_url=f"/api/samples/{sub.name}/image",
                    )
                )
                continue
            except (OSError, json.JSONDecodeError):
                pass
        metas.append(
            SampleMeta(
                id=sub.name,
                title=sub.name.replace("_", " ").title(),
                vendor_type=vendor_type,  # type: ignore[arg-type]
                description="Preloaded demo estimate.",
                synthetic=sub.name.startswith("synthetic"),
                image_url=f"/api/samples/{sub.name}/image",
            )
        )
    return metas


def _fixture_decisions(quote: Quote, original: Quote, decisions: dict[str, Any]) -> dict[str, Any]:
    """Reuse only decisions supported by the current sample evidence."""
    if (quote.vendor_type, quote.document_type) != (original.vendor_type, original.document_type):
        return {}
    reference = {item.id: item for item in original.line_items}
    rows_changed = quote.line_items != original.line_items
    kept = {}
    for item in quote.line_items:
        if item != reference.get(item.id):
            continue
        flag = decisions.get(f"{item.id}_flag", {})
        # An overlap depends on other rows, including rows since removed.
        if rows_changed and flag.get("top") == "possible_overlap_double_bill":
            continue
        for suffix in ("flag", "evaluable"):
            key = f"{item.id}_{suffix}"
            if key in decisions:
                kept[key] = decisions[key]
    if quote.terms == original.terms:
        for key in ("missing_warranty", "missing_timeline", "missing_old_part_return"):
            if key in decisions:
                kept[key] = decisions[key]
    return kept


def _run_audit_pipeline(
    quote: Quote,
    *,
    lang: LangCode = "hi-IN",
    sample_id: str | None = None,
    blank_entry: bool = False,
) -> AuditResult:
    settings = get_settings()
    events: list[TelemetryEvent] = []

    # 1. Deterministic math audit (ALWAYS runs in code, zero LLM)
    quote, sector_reason = resolve_sector(quote)
    math_findings, math_status = audit_math(quote)

    # 2. Structural flags (Prism live; cached fixture decisions otherwise)
    if blank_entry or quote.ocr_review == "pending":
        row_flags, quote_flags = map_decisions_to_flags(quote, math_findings, {})
    elif quote.vendor_type in SECTORS:
        row_flags, quote_flags = map_decisions_to_flags(quote, math_findings, {})
        events.append(make_event("Billing checks", "sector rules", 0, source="template",
                                 note="Local billing checks only. No price or coverage assessment."))
    elif (sample_id and settings.require_https_origins) or settings.bhaav_mode == "fixture" or not settings.key_configured:
        fixture_audit_path = (
            settings.samples_dir / sample_id / "audit.json" if sample_id else None
        )
        if fixture_audit_path and fixture_audit_path.exists():
            cached_audit = json.loads(fixture_audit_path.read_text(encoding="utf-8"))
            source = fixture_audit_path.with_name("extract.json")
            original = Quote.model_validate_json(source.read_bytes())
            fixture_decisions = _fixture_decisions(quote, original, cached_audit.get("decisions", {}))
            row_flags, quote_flags = map_decisions_to_flags(quote, math_findings, fixture_decisions)
            if quote != original:
                for flag in row_flags:
                    if flag.label == "abstain" and f"{flag.row_id}_flag" not in fixture_decisions:
                        flag.message = "No matching demo assessment after edits. Review this line manually."
            events.append(
                make_event("Sarvam Prism", settings.prism_model, 0, source="fixture",
                           note=("Edited sample. Review abstained rows manually."
                                 if quote != original and any(f.label == "abstain" for f in row_flags)
                                 else "preloaded sample"))
            )
        else:
            row_flags, quote_flags = map_decisions_to_flags(quote, math_findings, {})
            events.append(
                make_event(
                    "Sarvam Prism",
                    settings.prism_model,
                    0,
                    source="abstain",
                    note="fixture mode without cached decisions",
                )
            )
    else:
        row_flags, quote_flags = audit_quote_with_prism(quote, math_findings, events=events)

    # 3. Deterministic India consumer & billing rules
    rule_findings = audit_india_rules(quote, row_flags)

    # 4. Polite diagnostic questions (105B live; deterministic template fallback)
    if blank_entry or (sample_id and settings.require_https_origins and settings.bhaav_mode == "live"):
        questions = template_questions(quote, math_findings, row_flags, quote_flags, lang=lang)
        events.append(make_event("Billing checks", "template questions", 0, source="template"))
    else:
        questions = generate_questions(quote, math_findings, row_flags, quote_flags, lang=lang, events=events)

    # 5. Deterministic copy-ready WhatsApp counter-messages (EN / HI / Hinglish)
    composer = build_whatsapp_composer(quote, math_findings, rule_findings, row_flags, quote_flags)

    return AuditResult(
        resolved_sector=quote.vendor_type, sector_reason=sector_reason,
        **audit_totals(quote, math_findings, row_flags),
        verdict_en=build_verdict_text(quote, math_findings, math_status, rule_findings, lang="en-IN"),
        verdict_hi=build_verdict_text(quote, math_findings, math_status, rule_findings, lang="hi-IN"),
        math_findings=math_findings,
        math_status=math_status,
        rule_findings=rule_findings,
        row_flags=row_flags,
        quote_flags=quote_flags,
        questions=questions,
        whatsapp_composer=composer,
        whatsapp_drafts=composer.drafts(),
        telemetry=events,
    )


@app.get("/api/health")
def health() -> dict[str, object]:
    settings = get_settings()
    return {
        "status": "ok",
        "mode": settings.bhaav_mode,
        "key_configured": settings.key_configured,
        "bundled_samples": settings.require_https_origins or settings.bhaav_mode == "fixture",
        "call_practice": True,
        "call_audio": settings.bhaav_mode == "live" and settings.key_configured,
        "sahaayak": True,
        "ask_available": True,
        "universal_bills": True,
        "budget_preview": True,
        "dictate_available": True,
        "token_factory_available": True,
        "content_studio_available": True,
        "content_studio_live": content_studio_live_available(settings),
        "content_studio_dubbing_available": False,
        "mcp_available": True,
        "samvaad_available": voice_available(settings),
        "languages_count": len(SUPPORTED_LANGUAGES),
    }


@app.get("/api/ready")
def ready() -> dict[str, str]:
    """Local readiness only. Health probes must never contact a paid provider."""
    settings = get_settings()
    if settings.bhaav_mode == "live" and not settings.key_configured:
        raise HTTPException(503, "Live mode requires a configured provider.")
    if settings.bhaav_mode == "live" and min(settings.max_daily_live_requests, settings.max_daily_provider_calls) <= 0:
        raise HTTPException(503, "Live requests are disabled by the configured budget.")
    if settings.bhaav_mode == "live" and settings.max_daily_spend_paise is not None and settings.max_daily_spend_paise <= 0:
        raise HTTPException(503, "Live requests are disabled by the configured spend budget.")
    validate_public_budget()
    for sample in ("synthetic_garage", "synthetic_landlord", "synthetic_contractor",
                   "synthetic_hospital", "synthetic_import", "synthetic_export"):
        for name in ("meta.json", "image.png", "preflight.json", "extract.json", "audit.json"):
            if not (settings.samples_dir / sample / name).is_file():
                raise HTTPException(503, "Bundled samples are incomplete.")
    return {"status": "ready", "mode": settings.bhaav_mode}


@app.get("/api/languages")
def list_languages() -> list[dict[str, str]]:
    return SUPPORTED_LANGUAGES


@app.get("/api/samples", response_model=list[SampleMeta])
def list_samples() -> list[SampleMeta]:
    return _list_sample_metas()


@app.get("/api/samples/{sample_id}/image")
def get_sample_image(sample_id: str) -> FileResponse:
    if "/" in sample_id or "\\" in sample_id or ".." in sample_id:
        raise HTTPException(status_code=400, detail="Invalid sample ID.")
    path = get_settings().samples_dir / sample_id / "image.png"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Sample not found.")
    return FileResponse(path, media_type="image/png")


@app.post("/api/preflight")
async def preflight_endpoint(
    request: Request,
    file: UploadFile = File(...),
    sample_id: str | None = Form(default=None),
    confirmation: str | None = Form(default=None),
) -> dict[str, object]:
    if sample_id is not None:
        raise HTTPException(status_code=400, detail="Use /api/analyze for bundled samples.")
    _confirm_public_upload(confirmation)
    data, _filename, mime = await _read_upload(file)
    events: list[TelemetryEvent] = []
    with live_concurrency_guard(request):
        check_and_increment_upload(request, op="extract")
        result: PreflightResult = await run_in_threadpool(run_preflight, data, mime, sample_id=sample_id, events=events)
    return {"preflight": result.model_dump(), "telemetry": [e.model_dump() for e in events]}


@app.post("/api/extract")
async def extract_endpoint(
    request: Request,
    file: UploadFile = File(...),
    sample_id: str | None = Form(default=None),
    confirmation: str | None = Form(default=None),
) -> dict[str, object]:
    if sample_id is not None:
        raise HTTPException(status_code=400, detail="Use /api/analyze for bundled samples.")
    _confirm_public_upload(confirmation)
    data, filename, mime = await _read_upload(file)
    events: list[TelemetryEvent] = []
    try:
        with live_concurrency_guard(request):
            check_and_increment_upload(request, op="extract")
            quote = await _extract_connected(request, data, filename, mime, sample_id, events)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"quote": quote.model_dump(), "telemetry": [e.model_dump() for e in events]}


@app.post("/api/audit", response_model=AuditResult)
def audit_endpoint(
    request: Request,
    quote: Quote,
    lang: LangCode = "hi-IN",
    sample_id: str | None = None,
) -> AuditResult:
    if sample_id is not None and sample_id not in {s.id for s in _list_sample_metas()}:
        raise HTTPException(status_code=400, detail="Unknown demo sample.")
    if sample_id and get_settings().require_https_origins:
        return _run_audit_pipeline(quote, lang=lang, sample_id=sample_id)
    # Manual entry creates an initial blank row before the user types anything.
    if (not sample_id and get_settings().require_https_origins and len(quote.line_items) == 1
            and quote.total_stated is None and quote.subtotal_stated is None
            and not quote.tax_lines and quote.discount is None
            and not quote.line_items[0].description.strip()
            and quote.line_items[0].amount is None and quote.line_items[0].rate is None):
        return _run_audit_pipeline(quote, lang=lang, blank_entry=True)
    with live_concurrency_guard(request):
        check_and_increment_upload(request, action="interaction", op="llm")
        return _run_audit_pipeline(quote, lang=lang, sample_id=sample_id)


async def _require_connected(request: Request) -> None:
    """Avoid starting another paid stage after the browser has left."""
    if await request.is_disconnected():
        raise HTTPException(status_code=499, detail="Client disconnected.")


async def _extract_connected(request: Request, data: bytes, filename: str, mime: str,
                             sample_id: str | None, events: list[TelemetryEvent]) -> Quote:
    return await run_in_threadpool(
        run_extract, data, filename, mime, sample_id=sample_id, events=events,
        check_connected=lambda: from_thread.run(_require_connected, request),
    )


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze_endpoint(
    request: Request,
    file: UploadFile | None = File(default=None),
    sample_id: str | None = Form(default=None),
    lang: Literal["hi-IN", "en-IN"] = Form(default="hi-IN"),
    force: bool = Form(default=False),
    confirmation: str | None = Form(default=None),
) -> AnalyzeResponse:
    settings = get_settings()
    events: list[TelemetryEvent] = []

    if sample_id:
        if "/" in sample_id or "\\" in sample_id or ".." in sample_id:
            raise HTTPException(status_code=400, detail="Invalid sample ID.")
        if file is not None or sample_id not in {s.id for s in _list_sample_metas()}:
            raise HTTPException(status_code=400, detail="Select a single bundled sample.")
        img_path = settings.samples_dir / sample_id / "image.png"
        if not img_path.exists():
            raise HTTPException(status_code=404, detail="Sample not found.")
        if settings.require_https_origins:
            # Keep public examples useful even if the live provider budget is exhausted.
            folder = img_path.parent
            quote = Quote.model_validate_json((folder / "extract.json").read_bytes())
            preflight = PreflightResult.model_validate_json((folder / "preflight.json").read_bytes())
            audit = await run_in_threadpool(_run_audit_pipeline, quote, lang=lang, sample_id=sample_id)
            return AnalyzeResponse(
                sample_id=sample_id, preflight=preflight, quote=quote, audit=audit,
                telemetry=[make_event("Document AI", "bundled example", 0, source="fixture"), *audit.telemetry],
            )
        data = img_path.read_bytes()
        filename = f"{sample_id}.png"
        mime = "image/png"
    elif file is not None:
        _confirm_public_upload(confirmation)
        data, filename, mime = await _read_upload(file)
    else:
        raise HTTPException(status_code=400, detail="Provide either a file upload or sample_id.")

    with live_concurrency_guard(request):
        await _require_connected(request)
        check_and_increment_upload(
            request, action="interaction" if sample_id else "upload", op="extract", also=("llm",)
        )
        preflight = await run_in_threadpool(run_preflight, data, mime, sample_id=sample_id, events=events)
        if not preflight.proceed_recommended and not force:
            return AnalyzeResponse(
                sample_id=sample_id,
                preflight=preflight,
                quote=Quote(),
                audit=AuditResult(telemetry=[]),
                telemetry=events,
            )

        await _require_connected(request)
        try:
            quote = await _extract_connected(request, data, filename, mime, sample_id, events)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        await _require_connected(request)
        audit = await run_in_threadpool(_run_audit_pipeline, quote, lang=lang, sample_id=sample_id)
    all_telemetry = events + audit.telemetry
    return AnalyzeResponse(
        sample_id=sample_id,
        preflight=preflight,
        quote=quote,
        audit=audit,
        telemetry=all_telemetry,
    )


# --- Upgrade B: Estimate vs Final Bill Compare ---

@app.post("/api/budget-preview")
def preview_budget(req: BudgetPreviewRequest) -> dict[str, str]:
    try:
        return budget_preview(req)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.post("/api/service-note")
def service_note(req: ServiceRequest) -> dict[str, str]:
    try:
        return prepare_service_note(req)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@app.post("/api/compare/receipt")
def receipt_endpoint(req: ReceiptRequest) -> JSONResponse:
    try:
        return JSONResponse(check_receipt(req), headers={"Cache-Control": "no-store"})
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422, headers={"Cache-Control": "no-store"})


@app.post("/api/compare", response_model=CompareResult)
def compare_endpoint(req: CompareRequest) -> CompareResult:
    try:
        return compare_quotes(req.estimate, req.final_bill, req.extra_limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _no_store_error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status_code, headers={"Cache-Control": "no-store"})


def _is_loopback_http(request: Request) -> bool:
    """Enforce loopback-only access for controlled local pilots (blocks proxy-forwarded public traffic)."""
    if any(k in request.headers for k in ("forwarded", "x-forwarded-for", "x-real-ip")):
        return False
    host_name = getattr(request.url, "hostname", "") or ""
    if host_name not in {"localhost", "127.0.0.1", "::1", "testserver"}:
        return False
    peer = request.client.host if request.client else ""
    if peer == "testclient":
        return True
    try:
        return ip_address(peer).is_loopback
    except ValueError:
        return False


@app.post("/api/compare/suggest-matches", response_model=CompareMatchResponse)
async def compare_suggest_matches_endpoint(request: Request, req: CompareMatchRequest) -> JSONResponse:
    if await request.is_disconnected():
        return _no_store_error(499, "Client disconnected.")
    try:
        with live_concurrency_guard(request):
            check_and_increment_upload(request, action="interaction", op="embeddings")
            if await request.is_disconnected():
                return _no_store_error(499, "Client disconnected.")
            result = await run_in_threadpool(suggest_compare_matches, req)
    except HTTPException as exc:
        return _no_store_error(exc.status_code, str(exc.detail))
    except ValueError as exc:
        return _no_store_error(422, str(exc))
    return JSONResponse(result.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@app.post("/api/content-studio/preview-script", response_model=FamilyVoicePreviewResponse)
def content_studio_preview_endpoint(req: FamilyVoicePreviewRequest) -> JSONResponse:
    try:
        result = preview_family_voice_script(req.quote, req.lang)
    except ValueError as exc:
        return _no_store_error(422, str(exc))
    return JSONResponse(result.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@app.post("/api/content-studio/family-voice")
async def content_studio_family_voice_endpoint(request: Request) -> JSONResponse:
    # Reject disabled/fixture or non-loopback requests BEFORE reading any body bytes.
    settings = get_settings()
    if not content_studio_live_available(settings) or not _is_loopback_http(request):
        return _no_store_error(
            503,
            "Self-voice verdict synthesis is disabled on this server (controlled local pilot only).",
        )
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_FAMILY_VOICE_BODY_BYTES:
                return _no_store_error(413, "Self-voice payload exceeds 960 KiB in-memory limit.")
        except ValueError:
            return _no_store_error(400, "Invalid Content-Length header.")

    # Bounded in-memory stream (< 1 MiB) guarantees zero Starlette multipart disk spooling.
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > MAX_FAMILY_VOICE_BODY_BYTES:
            return _no_store_error(413, "Self-voice payload exceeds 960 KiB in-memory limit.")
        buf.extend(chunk)
    try:
        parsed = FamilyVoiceRequest.model_validate_json(bytes(buf))
    except ValidationError:
        return _no_store_error(422, "Invalid self-voice request or missing explicit consent.")

    if await request.is_disconnected():
        return _no_store_error(499, "Client disconnected.")
    try:
        with live_concurrency_guard(request):
            check_and_increment_upload(request, action="interaction", op="tts")
            if await request.is_disconnected():
                return _no_store_error(499, "Client disconnected.")
            result = await run_in_threadpool(synthesize_family_voice, parsed)
    except HTTPException as exc:
        return _no_store_error(exc.status_code, str(exc.detail))
    except ValueError as exc:
        return _no_store_error(422, str(exc))
    return JSONResponse(result.model_dump(mode="json"), headers={"Cache-Control": "no-store"})


@app.get("/api/compare-samples")
def list_compare_samples() -> list[dict[str, Any]]:
    compare_dir = get_settings().samples_dir.parent / "compare"
    if not compare_dir.exists():
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(compare_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            out.append({"id": path.stem, **data})
        except (OSError, json.JSONDecodeError):
            continue
    return out


@app.post("/api/verdict/speak", response_model=VerdictSpeakResponse)
def verdict_speak_endpoint(
    request: Request,
    req: VerdictSpeakRequest,
    sample_only: bool = False,
) -> VerdictSpeakResponse:
    resolved, _ = resolve_sector(req.quote)
    math_findings, math_status = audit_math(resolved)
    rule_findings = audit_india_rules(resolved)
    if sample_only or get_settings().require_https_origins:
        recorded = _recorded_garage_verdict(resolved, req.lang, math_findings, math_status, rule_findings)
        if recorded is not None:
            return recorded
    if sample_only:
        lang = "hi-IN" if req.lang == "hi-IN" else "en-IN"
        return VerdictSpeakResponse(
            script=build_verdict_text(resolved, math_findings, math_status, rule_findings, lang=lang),
            lang=lang, source="abstain", telemetry=[],
        )
    with live_concurrency_guard(request):
        check_and_increment_upload(
            request, action="interaction", op="tts",
            also=("translate",) if req.lang not in {"en-IN", "hi-IN"} else (),
        )
        return speak_verdict(resolved, math_findings, math_status, rule_findings, lang=req.lang)


@app.post("/api/translate-draft", response_model=TranslateDraftResponse)
def translate_draft_endpoint(
    request: Request,
    req: TranslateDraftRequest,
) -> TranslateDraftResponse:
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Draft text cannot be empty.")
    if len(text) > 1800:
        raise HTTPException(status_code=400, detail="Draft text exceeds 1800 character limit.")
    events: list[TelemetryEvent] = []
    with live_concurrency_guard(request):
        check_and_increment_upload(request, action="interaction", op="translate")
        translated, src = translate_text(
            text,
            req.target_lang,
            source_lang="en-IN",
            mode="formal",
            events=events,
        )
    return TranslateDraftResponse(
        translated_text=translated,
        target_lang=req.target_lang,
        source=src,
        telemetry=events,
    )


# --- Upgrade E: Stage 2 Spoken Pushback Rehearsal ---

@app.post("/api/rehearse/call", response_model=CallScript)
def practice_call_endpoint(req: CallRequest) -> CallScript:
    return practice_call(req.model_copy(update={"quote": resolve_sector(req.quote)[0]}))


@app.post("/api/rehearse/call/voice/{index}")
def practice_voice_endpoint(index: int, req: CallRequest, request: Request) -> JSONResponse:
    settings = get_settings()
    if settings.bhaav_mode != "live" or not settings.key_configured:
        raise HTTPException(503, "Live practice audio is off.")
    if req.quote.ocr_review in ("pending", "amounts"):
        raise HTTPException(409, "Check the source before playing this call.")
    script = practice_call_endpoint(req)
    if not 0 <= index < len(script.turns) or (req.replies is not None and index % 2):
        raise HTTPException(422, "Choose an available practice line.")
    line = script.voice_lines[index]
    with live_concurrency_guard(request):
        check_and_increment_upload(request, action="interaction", op="tts")
        try:
            audio = practice_audio(line, req.lang, index)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(502, "Practice voice unavailable. Use the transcript.") from None
    return JSONResponse({"line": line, "audio_base64": audio}, headers={"Cache-Control": "no-store"})


@app.post("/api/rehearse/start", response_model=RehearseTurnResponse)
def rehearse_start_endpoint(request: Request, req: RehearseStartRequest) -> RehearseTurnResponse:
    if not req.generate_audio:
        return start_rehearsal(req)
    with live_concurrency_guard(request):
        check_and_increment_upload(request, action="interaction", op="tts")
        return start_rehearsal(req)


@app.post("/api/rehearse/turn", response_model=RehearseTurnResponse)
def rehearse_turn_endpoint(request: Request, req: RehearseTurnRequest) -> RehearseTurnResponse:
    if not req.user_text.strip():
        raise HTTPException(status_code=400, detail="Reply text cannot be empty.")
    with live_concurrency_guard(request):
        check_and_increment_upload(
            request, action="interaction", op="llm", also=("tts",) if req.generate_audio else (),
        )
        return step_rehearsal(req)


@app.post("/api/rehearse/transcribe", response_model=TranscribeResponse)
async def rehearse_transcribe_endpoint(
    request: Request,
    file: UploadFile = File(...),
) -> TranscribeResponse:
    settings = get_settings()
    content_type = (file.content_type or "audio/webm").lower().strip()
    if not any(content_type.startswith(p) for p in ALLOWED_AUDIO_PREFIXES):
        raise HTTPException(status_code=415, detail=f"Unsupported audio type: {content_type}")
    max_bytes = settings.max_audio_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Audio exceeds {settings.max_audio_mb} MB limit.")
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio clip.")
    with live_concurrency_guard(request):
        check_and_increment_upload(request, op="stt")
        return await run_in_threadpool(transcribe_rehearsal_audio, data, "clip." + content_type.split(";")[0].split("/")[-1], content_type)


@app.post("/api/dictate-items", response_model=DictateItemsResponse)
async def dictate_items_endpoint(
    request: Request,
    file: UploadFile | None = File(default=None),
    sample_text: str | None = Form(default=None),
    lang: str | None = Form(default=None),
) -> DictateItemsResponse:
    settings = get_settings()
    if file is None:
        text_in = (sample_text or "").strip()
        if not text_in:
            if settings.bhaav_mode == "fixture" or not settings.key_configured:
                text_in = DEFAULT_FIXTURE_SAMPLE
            else:
                raise HTTPException(status_code=400, detail="Record a short audio clip or provide sample text.")
        if len(text_in) > 600:
            raise HTTPException(status_code=400, detail="Dictated text exceeds 600 character limit.")
        return dictate_line_items(None, "sample.txt", "text/plain", sample_text=text_in, lang=lang)

    content_type = (file.content_type or "audio/webm").lower().strip()
    if not any(content_type.startswith(p) for p in ALLOWED_AUDIO_PREFIXES):
        raise HTTPException(status_code=415, detail=f"Unsupported audio type: {content_type}")
    max_bytes = settings.max_audio_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Audio exceeds {settings.max_audio_mb} MB limit.")
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio clip.")
    ext = content_type.split(";")[0].split("/")[-1]
    with live_concurrency_guard(request):
        check_and_increment_upload(request, action="interaction", op="stt")
        return await run_in_threadpool(dictate_line_items, data, f"dictate.{ext}", content_type, lang=lang)
