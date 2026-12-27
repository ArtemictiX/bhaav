"""Regression tests for integer-paise pricing, PDF page counting, BatchBudgetGuard
(with and without SQLite), smoke CLI binding, standalone submission blocking,
public live readiness, and fail-closed unknown pricing safeguards.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import pricing, ratelimit, telemetry
from app.config import BACKEND_DIR, get_settings
from app.main import app
from app.pricing import BatchCharge, UnknownPricingError
from app.sarvam import extract as extract_mod
from app.sarvam.extract import PDFPageCountError, count_pdf_pages


def _make_uncompressed_pdf(num_pages: int) -> bytes:
    from io import BytesIO
    from PIL import Image

    page = Image.new("RGB", (40, 40), "white")
    buf = BytesIO()
    page.save(buf, "PDF", save_all=True, append_images=[page] * (num_pages - 1))
    return buf.getvalue()


def test_mode_specific_extract_paise_pricing():
    assert pricing.estimate_extract_paise("basic", pages=1) == 100
    assert pricing.estimate_extract_paise("advanced", pages=1) == 250
    assert pricing.estimate_extract_paise("basic", pages=12) == 1200
    assert pricing.estimate_extract_paise("advanced", pages=12) == 3000
    assert pricing.format_paise_inr(4200) == "₹42.00"
    assert pricing.format_paise_inr(95735) == "₹957.35"


def test_variable_token_ceilings_match_documented_context_windows():
    assert pricing.estimate_operation_paise("prism", mode="sarvam-prism") == 14
    assert pricing.estimate_operation_paise("prism", mode="sarvam-prism", input_tokens=32_768) == 14
    assert pricing.estimate_operation_paise("clef", mode="clef") == 132
    assert pricing.estimate_operation_paise("clef", mode="clef", input_tokens=65_536) == 132


def test_telemetry_fails_closed_on_missing_or_unknown_extract_mode():
    assert telemetry.estimate_cost_inr("sarvam-vision", pages=1, mode="basic") == 1.0
    assert telemetry.estimate_cost_inr("sarvam-vision", pages=1, mode="advanced") == 2.5
    assert telemetry.estimate_cost_inr("sarvam-vision", pages=12, mode="advanced") == 30.0
    assert telemetry.estimate_cost_inr("sarvam-vision", pages=1, mode=None) is None
    assert telemetry.estimate_cost_inr("sarvam-vision", pages=1, mode="ultra") is None


@pytest.mark.parametrize(
    ("op", "kwargs"),
    [
        ("extract", {"mode": None, "pages": 1}),
        ("extract", {"mode": "basic", "pages": None}),
        ("extract", {"mode": "turbo", "pages": 1}),
        ("extract", {"mode": "basic", "pages": 0}),
        ("extract", {"mode": "basic", "pages": -1}),
        ("extract", {"mode": "basic", "pages": True}),
        ("digitize", {"mode": None, "pages": 1}),
        ("digitize", {"mode": "digitize", "pages": None}),
        ("clef", {"mode": None}),
        ("prism", {"mode": None}),
        ("tts", {"mode": None, "chars": 100}),
        ("tts", {"mode": "bulbul:v4-flash", "chars": None}),
        ("tts", {"mode": "bulbul:v9", "chars": 100}),
        ("translate", {"mode": "mayura:v1", "chars": None}),
        ("translate", {"mode": "unknown-model", "chars": 100}),
        ("stt", {"mode": "whisper"}),
        ("stt", {"mode": "saaras:v4", "audio_secs": float("nan")}),
        ("dictate", {"mode": None}),
        ("llm", {"mode": "unknown-llm"}),
        ("embeddings", {"mode": "unknown-embed"}),
        ("voice_clone", {"mode": "unknown-clone"}),
        ("samvaad", {"mode": "unknown-agent"}),
        ("mystery_api", {"mode": "v1"}),
        (None, {}),
    ],
)
def test_unknown_or_omitted_pricing_fails_closed(op, kwargs):
    with pytest.raises(UnknownPricingError):
        pricing.estimate_operation_paise(op, **kwargs)


def test_pdf_page_counting_valid_and_fail_closed_cases():
    assert count_pdf_pages(_make_uncompressed_pdf(1)) == 1
    assert count_pdf_pages(_make_uncompressed_pdf(2)) == 2
    assert count_pdf_pages(_make_uncompressed_pdf(5)) == 5

    # Stream payloads containing fake /Type /Page tokens must not skew the real page count.
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject
    writer = PdfWriter()
    page = writer.add_blank_page(100, 100)
    stream = DecodedStreamObject()
    stream.set_data(b"/Type /Page /Count 99")
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = BytesIO()
    writer.write(buf)
    with_stream = buf.getvalue()
    assert count_pdf_pages(with_stream) == 1

    # Fail closed on malformed, truncated, encrypted, compressed object-stream, inconsistent, or >20-page PDFs.
    bad_pdfs = [
        b"not a pdf",
        b"%PDF-1.4\n1 0 obj << /Type /Pages /Count 1 >> endobj\n",  # missing %%EOF
        _make_uncompressed_pdf(1).replace(b"/Catalog", b"/Catalog /Encrypt 9 0 R"),
        _make_uncompressed_pdf(1).replace(b"/Catalog", b"/Catalog /ObjStm 9 0 R"),
        _make_uncompressed_pdf(2).replace(b"/Count 2", b"/Count 1"),  # tree vs leaf mismatch
        _make_uncompressed_pdf(21),  # exceeds MAX_PDF_PAGES=20
    ]
    for bad in bad_pdfs:
        with pytest.raises(PDFPageCountError):
            count_pdf_pages(bad)


@pytest.mark.parametrize("route", ["/api/extract", "/api/analyze"])
@pytest.mark.parametrize(("mode", "cost_2p"), [("basic", 200), ("advanced", 500)])
def test_two_page_pdf_reserves_full_mode_cost_and_blocks_underfunded_or_malformed(
    monkeypatch, route, mode, cost_2p
):
    pdf_2p = _make_uncompressed_pdf(2)
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(settings, "extract_mode", mode)
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)

    calls = 0

    class FakeDocAI:
        def extract(self, **kwargs):
            nonlocal calls
            calls += 1
            return SimpleNamespace(job_id="j1", run_id="r1")

        def get_status(self, job_id, run_id=None, **kwargs):
            return SimpleNamespace(status="completed")

        def get_results(self, job_id, run_id=None, **kwargs):
            return SimpleNamespace(
                result={"line_items": [{"description": "Oil", "amount": "500"}], "total": "500"},
                annotations=None,
                usage=SimpleNamespace(pages_succeeded=2),
            )

    monkeypatch.setattr(extract_mod, "get_client", lambda: SimpleNamespace(doc_ai=FakeDocAI()))
    monkeypatch.setattr(extract_mod.time, "sleep", lambda _: None)
    api = TestClient(app)

    # 1. One paisa short (and single-page budget 250p for 2p advanced) blocks BEFORE mock SDK submission!
    ratelimit.reset_rate_limits()
    monkeypatch.setattr(settings, "max_daily_spend_paise", cost_2p - 1)
    r_short = api.post(route, files={"file": ("bill.pdf", pdf_2p, "application/pdf")})
    assert r_short.status_code == 429
    assert calls == 0

    # 2. Malformed / encrypted PDF rejected with 422 BEFORE any provider call!
    ratelimit.reset_rate_limits()
    monkeypatch.setattr(settings, "max_daily_spend_paise", cost_2p + 500)
    bad_pdf = pdf_2p.replace(b"/Catalog", b"/Catalog /ObjStm 9 0 R")
    r_bad = api.post(route, files={"file": ("bad.pdf", bad_pdf, "application/pdf")})
    assert r_bad.status_code == 422
    assert calls == 0

    # 3. Exact 2-page budget passes /api/extract and reserves full mode-specific 2-page cost.
    for data, mime in [(pdf_2p, "image/png"), (pdf_2p.replace(b"/Catalog", b"/Missing"), "application/pdf")]:
        response = api.post(route, files={"file": ("upload", data, mime)})
        assert response.status_code == 422
        assert calls == 0
    ratelimit.reset_rate_limits()
    monkeypatch.setattr(settings, "max_daily_spend_paise", cost_2p)
    r_ok = api.post(route, files={"file": ("bill.pdf", pdf_2p, "application/pdf")})
    assert r_ok.status_code == 200
    assert calls == 1
    assert ratelimit.current_spend_paise() == cost_2p


def test_upfront_batch_refuses_12_basic_plus_12_advanced_under_2400_paise():
    """Reproduces the 27 Dec 2026 overrun: 12 Basic (₹12) + 12 Advanced (₹30) = ₹42 > ₹24."""
    charges = (
        [BatchCharge("extract", mode="basic", pages=1) for _ in range(12)]
        + [BatchCharge("extract", mode="advanced", pages=1) for _ in range(12)]
    )
    planned_paise, planned_attempts = pricing.plan_batch_paise(charges)
    assert planned_paise == 4200
    assert planned_attempts == 24

    with pytest.raises(HTTPException) as exc:
        ratelimit.BatchBudgetGuard(charges, budget_paise=2400)
    assert exc.value.status_code == 429
    assert "₹42.00" in exc.value.detail
    assert "0 jobs started" in exc.value.detail


def test_batch_guard_enforces_per_operation_primary_retry_and_daily_limits_without_sqlite():
    """Reproduces Astra's in-memory probe: 1 Basic planned, max_daily_calls=1, max_daily_paise=100, budget=400, no ledger."""
    basic = BatchCharge("extract", mode="basic", pages=1)
    guard = ratelimit.BatchBudgetGuard(
        [basic],
        budget_paise=400,
        ledger_path=None,
        max_daily_calls=1,
        max_daily_paise=100,
    )
    assert guard.reserve_attempt(basic) == 100
    # Second primary attempt MUST fail even with budget=400 and no SQLite ledger.
    with pytest.raises(HTTPException) as second:
        guard.reserve_attempt(basic)
    assert second.value.status_code == 429
    assert guard.attempts_used == 1 and guard.spent_paise == 100

    # Retry slot cannot be consumed when max_retries=0, and unplanned operations are blocked.
    with pytest.raises(HTTPException) as retry_exc:
        guard.reserve_attempt(basic, is_retry=True)
    assert retry_exc.value.status_code == 429

    guard2 = ratelimit.BatchBudgetGuard(
        [BatchCharge("extract", mode="basic", pages=1, max_retries=1)],
        budget_paise=200,
    )
    # Primary cannot steal retry slot; unplanned advanced mode is rejected.
    with pytest.raises(HTTPException) as unplanned:
        guard2.reserve_attempt(BatchCharge("extract", mode="advanced", pages=1))
    assert unplanned.value.status_code == 429
    assert guard2.reserve_attempt(basic, is_retry=False) == 100
    with pytest.raises(HTTPException) as extra_primary:
        guard2.reserve_attempt(basic, is_retry=False)
    assert extra_primary.value.status_code == 429
    # Explicit retry uses the single planned retry slot cleanly.
    assert guard2.reserve_attempt(basic, is_retry=True) == 100
    assert guard2.retries_used == 1 and guard2.attempts_used == 2


def test_upfront_batch_accounts_for_retries_and_tracks_runtime_retries(tmp_path):
    charges = [BatchCharge("extract", mode="advanced", pages=1, max_retries=1) for _ in range(2)]
    with pytest.raises(HTTPException) as underfunded:
        ratelimit.BatchBudgetGuard(charges, budget_paise=750)
    assert underfunded.value.status_code == 429

    ledger = tmp_path / "batch.db"
    guard = ratelimit.BatchBudgetGuard(
        charges,
        budget_paise=1000,
        ledger_path=ledger,
        max_daily_paise=1000,
        max_daily_calls=4,
    )
    assert guard.reserve_attempt(charges[0]) == 250
    assert guard.reserve_attempt(charges[0], is_retry=True) == 250
    assert guard.reserve_attempt(charges[1]) == 250
    assert guard.reserve_attempt(charges[1], is_retry=True) == 250
    assert (guard.spent_paise, guard.attempts_used, guard.retries_used, guard.remaining_paise) == (1000, 4, 2, 0)

    with pytest.raises(HTTPException) as exhausted:
        guard.reserve_attempt(charges[1], is_retry=True)
    assert exhausted.value.status_code == 429
    assert ratelimit._read_disk_usage(ledger) == (4, 1000)


def test_batch_guard_checks_existing_ledger_balance_upfront(tmp_path):
    ledger = tmp_path / "daily.db"
    ratelimit._reserve_on_disk(ledger, limit=20, paise=2000, max_paise=2400, attempts=8)
    charges = [BatchCharge("extract", mode="advanced", pages=1) for _ in range(2)]
    with pytest.raises(HTTPException) as exc:
        ratelimit.BatchBudgetGuard(
            charges,
            budget_paise=2400,
            ledger_path=ledger,
            max_daily_paise=2400,
            max_daily_calls=20,
        )
    assert exc.value.status_code == 429
    assert ratelimit._read_disk_usage(ledger) == (8, 2000)


def test_sqlite_ledger_atomic_paise_and_rollback_across_threads(tmp_path):
    ledger = tmp_path / "atomic.db"

    def reserve_advanced(_):
        try:
            ratelimit._reserve_on_disk(ledger, limit=10, paise=250, max_paise=750)
            return 200
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(6) as pool:
        results = sorted(pool.map(reserve_advanced, range(8)))
    assert results == [200] * 3 + [429] * 5
    assert ratelimit._read_disk_usage(ledger) == (3, 750)


def test_standalone_submission_blocked_without_budget_context():
    # Polling (submission=False) stays allowed; paid submission without budget context is blocked!
    assert ratelimit.provider_timeout(10, submission=False) == 10
    with pytest.raises(HTTPException) as blocked:
        ratelimit.provider_timeout(10, submission=True, operation="extract", mode="basic", pages=1)
    assert blocked.value.status_code == 429

    # Unknown pricing fails closed 503 even outside a budget context.
    with pytest.raises(HTTPException) as bad_price:
        ratelimit.provider_timeout(10, submission=True, operation="extract", mode="mystery", pages=1)
    assert bad_price.value.status_code == 503


def test_smoke_cli_rehearsal_plan_requires_explicit_limits_and_binds_without_double_charge(monkeypatch, tmp_path):
    from scripts import smoke_test

    settings = get_settings()
    rehearse_plan = smoke_test.build_smoke_plan(["rehearse"], settings)
    total_paise, total_attempts = pricing.plan_batch_paise(rehearse_plan)
    # 14 primary (6 v4-flash + 4 prism + 4 105b-conversations) + 4 compat retries + 4 Prism retries + 10 fallback branches = 32 worst-case attempts
    assert len(rehearse_plan) == 24
    assert total_attempts == 32
    assert total_paise == 1912
    assert any(c.mode == "sarvam-105b-conversations" and c.max_retries == 1 for c in rehearse_plan)

    # Missing explicit --max-calls or --max-paise is rejected by argparse.
    with pytest.raises(SystemExit):
        smoke_test.main(["--layer", "extract"])
    with pytest.raises(SystemExit):
        smoke_test.main(["--layer", "extract", "--max-calls", "1"])

    # Live-mocked CLI extract binds BatchBudgetGuard directly: reserves 1 call / 100p ONCE, polling stays free.
    ledger = tmp_path / "cli.db"
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 500)
    monkeypatch.setattr(settings, "provider_call_ledger", ledger)
    monkeypatch.setattr(type(settings), "raw_fixtures_dir", property(lambda self: tmp_path / "raw"))

    sdk_calls = {"extract": 0, "status": 0, "results": 0}

    class FakeDocAI:
        def extract(self, **kwargs):
            sdk_calls["extract"] += 1
            return SimpleNamespace(job_id="j1", run_id="r1")

        def get_status(self, job_id, run_id=None, **kwargs):
            sdk_calls["status"] += 1
            return SimpleNamespace(status="completed")

        def get_results(self, job_id, run_id=None, **kwargs):
            sdk_calls["results"] += 1
            return SimpleNamespace(result={"line_items": []})

    monkeypatch.setattr(smoke_test, "get_client", lambda: SimpleNamespace(doc_ai=FakeDocAI()))
    monkeypatch.setattr(smoke_test.time, "sleep", lambda _: None)

    # 1. Underfunded --max-paise 99 refuses upfront with 0 SDK calls and 0 ledger writes.
    with pytest.raises(HTTPException) as under:
        smoke_test.main(["--layer", "extract", "--max-calls", "1", "--max-paise", "99"])
    assert under.value.status_code == 429
    assert sdk_calls["extract"] == 0
    assert not ledger.exists()

    # 2. Exact --max-paise 100 runs cleanly, charges exactly 1 call / 100 paise (zero double charge), polling free.
    smoke_test.main(["--layer", "extract", "--max-calls", "1", "--max-paise", "100"])
    assert sdk_calls == {"extract": 1, "status": 1, "results": 1}
    assert ratelimit._read_disk_usage(ledger) == (1, 100)


def test_provider_timeout_enforces_paise_cap_fails_closed_on_unknown_and_persists(tmp_path, monkeypatch):
    ledger = tmp_path / "route.db"
    settings = SimpleNamespace(
        max_daily_provider_calls=10,
        max_daily_spend_paise=350,
        provider_call_ledger=ledger,
    )
    monkeypatch.setattr(ratelimit, "get_settings", lambda: settings)
    ratelimit.reset_rate_limits()
    with ratelimit._http_budget_context(timeout_seconds=30):
        # Polling (submission=False) consumes 0 calls and 0 paise.
        ratelimit.provider_timeout(10, submission=False)
        assert ratelimit.current_spend_paise() == 0
        assert not ledger.exists()

        # Unpriced or unknown mode fails closed with 503 when spend cap is active.
        with pytest.raises(HTTPException) as missing_op:
            ratelimit.provider_timeout(10, submission=True)
        assert missing_op.value.status_code == 503

        with pytest.raises(HTTPException) as unknown_mode:
            ratelimit.provider_timeout(10, submission=True, operation="extract", mode="enterprise", pages=1)
        assert unknown_mode.value.status_code == 503

        # 1 Advanced (250p) + 1 Basic (100p) = 350p exact.
        ratelimit.provider_timeout(10, submission=True, operation="extract", mode="advanced", pages=1)
        ratelimit.provider_timeout(10, submission=True, operation="extract", mode="basic", pages=1)
        assert ratelimit.current_spend_paise() == 350
        assert ratelimit._read_disk_usage(ledger) == (2, 350)

        # Next submission blocked with 429 in-process AND after simulated restart.
        with pytest.raises(HTTPException) as over_mem:
            ratelimit.provider_timeout(10, submission=True, operation="extract", mode="basic", pages=1)
        assert over_mem.value.status_code == 429

        ratelimit.reset_rate_limits()
        with pytest.raises(HTTPException) as over_disk:
            ratelimit.provider_timeout(10, submission=True, operation="extract", mode="basic", pages=1)
        assert over_disk.value.status_code == 429
        assert ratelimit._read_disk_usage(ledger) == (2, 350)


def test_ledger_rejects_relative_and_repo_paths_fail_closed():
    with pytest.raises(HTTPException) as rel_exc:
        ratelimit._reserve_on_disk(Path("relative.db"), 5, paise=100, max_paise=500)
    assert rel_exc.value.status_code == 503

    inside = BACKEND_DIR / ".cache" / "spend_blocked.db"
    with pytest.raises(HTTPException) as repo_exc:
        ratelimit._reserve_on_disk(inside, 5, paise=100, max_paise=500)
    assert repo_exc.value.status_code == 503
    assert not inside.exists()


def test_live_readiness_public_live_requirements_and_render_zero_spend_cap(monkeypatch, tmp_path):
    render_path = Path(__file__).resolve().parents[2] / "render.yaml"
    service, = yaml.safe_load(render_path.read_text(encoding="utf-8"))["services"]
    env = {e["key"]: e.get("value") for e in service["envVars"]}
    assert env["MAX_DAILY_SPEND_PAISE"] == "0"

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 0)
    api = TestClient(app)
    assert api.get("/api/ready").status_code == 503
    assert api.post("/api/audit", json={}).status_code == 429

    # Public live mode (require_https_origins=True) rejects unset spend cap or missing/repo-inside ledger!
    monkeypatch.setattr(settings, "require_https_origins", True)
    monkeypatch.setattr(settings, "max_daily_spend_paise", None)
    monkeypatch.setattr(settings, "provider_call_ledger", None)
    assert api.get("/api/ready").status_code == 503

    monkeypatch.setattr(settings, "max_daily_spend_paise", 2400)
    assert api.get("/api/ready").status_code == 503  # still missing persistent ledger

    monkeypatch.setattr(settings, "provider_call_ledger", BACKEND_DIR / ".cache" / "bad.db")
    assert api.get("/api/ready").status_code == 503  # ledger inside repo rejected

    monkeypatch.setattr(settings, "provider_call_ledger", tmp_path / "valid.db")
    assert api.get("/api/ready").status_code == 200


def test_timeout_alone_and_price_override_never_authorize_spend():
    with pytest.raises(HTTPException) as empty:
        with ratelimit.budget_context():
            pytest.fail("unpriced context")
    assert empty.value.status_code == 429
    with ratelimit._http_budget_context():
        with pytest.raises(HTTPException) as override:
            ratelimit.provider_timeout(5, operation="extract", mode="advanced", pages=2, cost_paise=1)
    assert override.value.status_code == 503


def test_four_prism_timeouts_preserve_later_turns(monkeypatch):
    from app.sarvam import decisions
    from scripts.smoke_test import build_smoke_plan

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    sdk = Mock()
    sdk.decisions.create.side_effect = TimeoutError("offline")
    sdk.chat.completions_v2.side_effect = RuntimeError("offline")
    monkeypatch.setattr(decisions, "get_client", lambda: sdk)
    plan = build_smoke_plan(["rehearse"], settings)
    with pytest.raises(HTTPException) as short:
        ratelimit.BatchBudgetGuard(plan, budget_paise=1911)
    assert short.value.status_code == 429 and not sdk.mock_calls
    guard = ratelimit.BatchBudgetGuard(plan, budget_paise=1912)
    with ratelimit.budget_context(guard=guard):
        for _ in range(4):
            decisions.decide("sarvam-prism", "test", {"a": {"type": "noul"}})
    assert sdk.decisions.create.call_count == 8
    assert sdk.chat.completions_v2.call_count == 4
    assert guard.retries_used == 4 and guard.spent_paise == 8 * 14 + 4 * 50


@pytest.mark.parametrize("cap", [None, 100])
def test_public_live_request_rejects_missing_safeguards(monkeypatch, cap):
    settings = get_settings()
    for name, value in dict(bhaav_mode="live", require_https_origins=True,
                            max_daily_spend_paise=cap, provider_call_ledger=None).items():
        monkeypatch.setattr(settings, name, value)
    response = TestClient(app).post("/api/audit", json={})
    assert response.status_code == 503


def test_direct_http_context_rejects_public_live_missing_safeguards(monkeypatch):
    settings = get_settings()
    for name, value in dict(
        bhaav_mode="live",
        require_https_origins=True,
        max_daily_spend_paise=100,
        provider_call_ledger=None,
    ).items():
        monkeypatch.setattr(settings, name, value)
    with ratelimit._http_budget_context():
        with pytest.raises(HTTPException) as direct:
            ratelimit.provider_timeout(10, submission=True, operation="prism", mode="sarvam-prism")
        assert direct.value.status_code == 503


def test_adaptive_ocr_polling_respects_schedule_deadline_and_free_status_checks(monkeypatch):
    from PIL import Image
    import io

    buf = io.BytesIO()
    Image.new("RGB", (820, 820), "white").save(buf, format="PNG")
    png = buf.getvalue()

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(settings, "extract_mode", "basic")

    sleeps: list[float] = []
    now = [100.0]

    def fake_perf():
        return now[0]

    def fake_sleep(s: float):
        sleeps.append(round(s, 2))
        now[0] += s

    statuses = iter(["running", "running", "running", "running", "completed"])

    class FakeDocAI:
        def extract(self, **kwargs):
            return SimpleNamespace(job_id="j1", run_id="r1")

        def get_status(self, job_id, run_id=None, **kwargs):
            return SimpleNamespace(status=next(statuses))

        def get_results(self, job_id, run_id=None, **kwargs):
            return SimpleNamespace(
                result={"line_items": [{"description": "Oil", "amount": "500"}], "total": "500"},
                annotations=None,
                usage=SimpleNamespace(pages_succeeded=1),
            )

    monkeypatch.setattr(extract_mod, "get_client", lambda: SimpleNamespace(doc_ai=FakeDocAI()))
    monkeypatch.setattr(extract_mod.time, "perf_counter", fake_perf)
    monkeypatch.setattr(extract_mod.time, "sleep", fake_sleep)

    plan = [BatchCharge("extract", mode="basic", pages=1)]
    guard = ratelimit.BatchBudgetGuard(plan, budget_paise=100, max_daily_calls=1, max_daily_paise=100)
    with ratelimit.budget_context(guard=guard):
        q = extract_mod.run_extract(png, "bill.png", "image/png")
    assert len(q.line_items) == 1
    assert sleeps == [0.35, 0.6, 1.0, 1.5, 1.5]
    assert q.ocr_review == "pending"
    # 5 status reads + 1 results read stayed 100% free; only 1 submission / 100 paise charged.
    assert guard.attempts_used == 1 and guard.spent_paise == 100


@pytest.mark.parametrize("stop", ["submit", "status", "results", "deadline"])
def test_extract_stops_before_next_read_or_charge(monkeypatch, stop):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(settings, "extract_mode", "basic")
    png = (settings.samples_dir / "synthetic_garage" / "image.png").read_bytes()
    sdk = Mock()
    sdk.doc_ai.extract.return_value = SimpleNamespace(job_id="j", run_id="r")
    now = [0.0]
    monkeypatch.setattr(extract_mod, "get_client", lambda: sdk)
    monkeypatch.setattr(extract_mod, "time", SimpleNamespace(
        perf_counter=lambda: now[0], sleep=lambda _: now.__setitem__(0, 179.75)))
    phases = iter(["submit", "status", "results"])

    def connected():
        if next(phases) == stop:
            raise HTTPException(499, "Client disconnected.")

    def status(*args, **kwargs):
        assert kwargs["request_options"]["timeout_in_seconds"] == 0.25
        if stop == "deadline":
            now[0] = 181
        return SimpleNamespace(status="completed")

    sdk.doc_ai.get_status.side_effect = status
    guard = ratelimit.BatchBudgetGuard([BatchCharge("extract", mode="basic", pages=1)], budget_paise=100)
    with ratelimit.budget_context(guard=guard), pytest.raises(HTTPException) as failure:
        extract_mod.run_extract(png, "bill.png", "image/png", check_connected=connected)
    assert failure.value.status_code == (504 if stop == "deadline" else 499)
    assert sdk.doc_ai.extract.call_count == guard.attempts_used == int(stop != "submit")
    assert sdk.doc_ai.get_status.call_count == int(stop in {"results", "deadline"})
    sdk.doc_ai.get_results.assert_not_called()


def test_rehearse_rejects_overlong_reply_exceeding_tts_plan_ceiling(monkeypatch):
    from app.sarvam import rehearse as r_mod
    from app.schemas import RehearseMeters, RehearseTurnRequest

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(
        r_mod,
        "_score_turn_live",
        lambda req, events: RehearseMeters(
            anchor_held=0.8, politeness_kept=0.9, spec_requested=0.8, outcome="conceding", source="sarvam-prism"
        ),
    )
    tts_texts: list[str] = []
    monkeypatch.setattr(r_mod, "_synthesize_tts", lambda text, *a, **kw: (tts_texts.append(text), (None, None))[1])

    verbose = "Sure sir, " * 55  # 550 chars > 400 char ceiling
    sdk = Mock()
    sdk.chat.completions_v2.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=verbose))]
    )
    monkeypatch.setattr(r_mod, "get_client", lambda: sdk)

    plan = [BatchCharge("llm", mode="sarvam-105b-conversations")]
    guard = ratelimit.BatchBudgetGuard(plan, budget_paise=50)
    req = RehearseTurnRequest(
        vendor_type="garage",
        row_id="r3",
        row_description="Misc consumables",
        row_amount="2400",
        flag_label="vague_lump_sum",
        lang="en-IN",
        history=[],
        user_text="Please share an itemized breakup.",
        generate_audio=True,
    )
    with ratelimit.budget_context(guard=guard):
        res = r_mod.step_rehearsal(req)
    assert len(res.vendor_reply) <= 400
    assert tts_texts and len(tts_texts[0]) <= 400
    assert any("overlong" in (e.note or "") for e in res.telemetry)
