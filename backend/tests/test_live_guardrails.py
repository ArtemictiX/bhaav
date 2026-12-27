from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.numbers import extract_currency_amounts, normalize_indic_digits, parse_inr, parse_percent, parse_quantity
from app.ratelimit import _http_budget_context, live_concurrency_guard, reset_rate_limits
from app.sarvam import questions as q_mod
from app.sarvam import rehearse as r_mod
from app.schemas import LineItem, MathFinding, Quote, RehearseMeters, RehearseTurnRequest


def test_pan_indian_indic_digit_normalization():
    # Devanagari, Bengali, Gujarati, Gurmukhi, Odia, Tamil, Telugu, Kannada, Malayalam
    assert normalize_indic_digits("₹१०,०००") == "₹10,000"
    assert normalize_indic_digits("₹১০,০০০") == "₹10,000"
    assert parse_inr("₹२,४००/-") == Decimal("2400")
    assert parse_inr("₹১,৪৫,০০০.৫০") == Decimal("145000.50")
    assert parse_inr("₹૨,૫૦૦") == Decimal("2500")
    assert parse_percent("१८%") == Decimal("18")
    assert parse_quantity("४ bags") == Decimal("4")
    assert extract_currency_amounts("बिल में ₹२,४०० और Rs. 400 लिखा है") == [
        Decimal("2400.00"),
        Decimal("400.00"),
    ]


def test_questions_rejects_ungrounded_rupee_amount_and_no_double_retry(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-live-key")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)

    calls: list[dict] = []

    class FakeChat:
        def completions_v2(self, **kwargs):
            calls.append(kwargs)
            # LLM invents ₹9999 (not in quote or findings) -> must be rejected and fall back cleanly
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='{"questions":[{"row_id":"r1","text_en":"Why is the fee ₹9999?","text_local":"₹९९९९ क्यों है?"}]}'
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=30),
            )

    monkeypatch.setattr(q_mod, "get_client", lambda: SimpleNamespace(chat=FakeChat()))

    quote = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Misc consumables", amount=Decimal("2400"))],
        subtotal_stated=Decimal("2800"),
        total_stated=Decimal("2800"),
    )
    findings = [
        MathFinding(
            code="SUBTOTAL_MISMATCH",
            severity="red",
            message="Subtotal mismatch",
            expected=Decimal("2400.00"),
            actual=Decimal("2800.00"),
            delta=Decimal("400.00"),
        )
    ]

    with _http_budget_context():
        qs = q_mod.generate_questions(quote, findings, [], [], lang="hi-IN")
    assert len(calls) == 1
    assert calls[0]["reasoning_effort"] == "none"
    assert calls[0]["max_tokens"] == 500
    # Ungrounded ₹9999 rejected -> fell back to deterministic template at zero extra paid calls
    assert all(q.source == "template" for q in qs)
    assert all("9999" not in q.text_en and "९९९९" not in q.text_local for q in qs)


def test_questions_does_not_retry_on_upstream_http_error(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-live-key")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)

    call_count = 0

    class FailingChat:
        def completions_v2(self, **kwargs):
            nonlocal call_count
            call_count += 1
            raise RuntimeError("503 upstream overloaded")

    monkeypatch.setattr(q_mod, "get_client", lambda: SimpleNamespace(chat=FailingChat()))
    quote = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Misc", amount=Decimal("100"))],
        subtotal_stated=Decimal("120"),
    )
    findings = [
        MathFinding(
            code="SUBTOTAL_MISMATCH",
            severity="red",
            message="Subtotal mismatch",
            expected=Decimal("100.00"),
            actual=Decimal("120.00"),
            delta=Decimal("20.00"),
        )
    ]
    with _http_budget_context():
        qs = q_mod.generate_questions(quote, findings, [], [], lang="en-IN")
    assert call_count == 1  # Zero silent double-paid retry!
    assert qs and qs[0].source == "template"


@pytest.mark.parametrize("reply", ["9500", "₹24,00", "USD 2400", "- ₹2,400", "₹2,400k", "₹2400 or 35",
                                   "₹2,400.001", "९५००", "fifty rupees", "चार सौ रुपये", "₹2400 and ₹100"])
def test_reject_unverified_spoken_amounts(reply):
    assert not r_mod._grounded_reply(reply, "2400")


def test_accept_exact_row_citation():
    for reply in ("Charge is ₹2,400.", "Rs. 2400.00", "₹२४०० की मद", "I'll send the bill."):
        assert r_mod._grounded_reply(reply, "2400")


def test_advisory_meters_only_use_applicable_prism_answers(monkeypatch):
    calls = []

    def fake_decide(model, state, questions, events):
        calls.append(set(questions))
        return {key: {"type": "noul", "confidence": 0.8, "source": "sarvam-prism"}
                for key in questions if key != "escalation_risk"}

    monkeypatch.setattr(r_mod, "decide", fake_decide)
    req = RehearseTurnRequest(row_id="r1", row_description="Labour", row_amount="2400",
                              user_text="Please itemise ₹2400.",
                              history=[{"role": "vendor", "text": "I will send the calculation in writing."}])
    meters = r_mod._score_turn_live(req, [])
    assert meters.amount_grounding == meters.prior_vendor_commitment == 0.8
    assert meters.escalation_risk is None and len(calls) == 1
    req.history = []
    req.user_text = "Please itemise."
    r_mod._score_turn_live(req, [])
    assert not calls[-1].intersection({"amount_grounding", "prior_vendor_commitment"})
    monkeypatch.setattr(r_mod, "decide", lambda *a, **kw: {})
    abstained = r_mod._score_turn_live(req, [])
    assert abstained.source == "abstain" and abstained.outcome == "neutral"


def test_rehearse_rejects_ungrounded_vendor_price_and_no_double_retry(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-live-key")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)

    monkeypatch.setattr(
        r_mod,
        "_score_turn_live",
        lambda req, events: RehearseMeters(
            anchor_held=0.85, politeness_kept=0.90, spec_requested=0.85, outcome="conceding", source="sarvam-prism"
        ),
    )
    monkeypatch.setattr(r_mod, "_synthesize_tts", lambda *a, **kw: (None, None))

    calls = 0

    class FakeChat:
        def completions_v2(self, **kwargs):
            nonlocal calls
            calls += 1
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="ठीक है सर, मैं ₹9,500 कम करके नया बिल भेज देता हूँ।"
                        )
                    )
                ]
            )

    monkeypatch.setattr(r_mod, "get_client", lambda: SimpleNamespace(chat=FakeChat()))

    req = RehearseTurnRequest(
        vendor_type="garage",
        row_id="r3",
        row_description="Misc consumables",
        row_amount="2400",
        flag_label="vague_lump_sum",
        lang="hi-IN",
        history=[],
        user_text="सर कृपया इसका ब्रेकअप दिखा दीजिए।",
        generate_audio=False,
    )
    with _http_budget_context():
        res = r_mod.step_rehearsal(req)
    assert calls == 1
    assert "9,500" not in res.vendor_reply
    assert any("ungrounded rupee figure" in (e.note or "") for e in res.telemetry)


def test_per_operation_budget_and_audio_size_precheck(monkeypatch):
    reset_rate_limits()
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "max_daily_live_requests", 100)
    monkeypatch.setattr(settings, "max_daily_provider_calls", 100)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    monkeypatch.setattr(settings, "max_daily_stt_requests", 1)
    monkeypatch.setattr(settings, "max_audio_mb", 2)

    client = TestClient(app)
    # 2 MiB + 1 byte audio is rejected BEFORE spending STT quota
    oversized = b"0" * (2 * 1024 * 1024 + 1)
    r1 = client.post("/api/rehearse/transcribe", files={"file": ("clip.webm", oversized, "audio/webm")})
    assert r1.status_code == 413

    # Valid small audio passes size pre-check and consumes the 1 STT slot
    monkeypatch.setattr(
        "app.main.transcribe_rehearsal_audio",
        lambda data, fn, mime: {"transcript": "ok", "language_code": "hi-IN", "source": "live", "telemetry": []},
    )
    r2 = client.post("/api/rehearse/transcribe", files={"file": ("clip.webm", b"RIFF1234", "audio/webm")})
    assert r2.status_code == 200

    # Second STT request hits per-op daily STT cap (429) without starving extract/llm
    r3 = client.post("/api/rehearse/transcribe", files={"file": ("clip.webm", b"RIFF1234", "audio/webm")})
    assert r3.status_code == 429
    assert "stt" in r3.json()["detail"].lower()
    reset_rate_limits()


def test_live_concurrency_guard_blocks_overlapping_ip_calls(monkeypatch):
    reset_rate_limits()
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "max_concurrent_live_per_ip", 2)

    fake_req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    with live_concurrency_guard(fake_req):
        with live_concurrency_guard(fake_req):
            with pytest.raises(Exception) as exc:
                with live_concurrency_guard(fake_req):
                    pass
            assert getattr(exc.value, "status_code", None) == 429
    # Slot cleanly released after context exit
    with live_concurrency_guard(fake_req):
        pass
    reset_rate_limits()


def test_extract_omits_invalid_model_and_wraps_sdk_errors(monkeypatch):
    from app.sarvam import extract as ex_mod

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-live-key")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)

    seen_kwargs: dict = {}

    class FakeDocAi:
        def extract(self, **kwargs):
            seen_kwargs.update(kwargs)
            err = ValueError("boom")
            err.status_code = 400  # type: ignore[attr-defined]
            err.body = {"code": "MODEL_INVALID"}  # type: ignore[attr-defined]
            raise err

    monkeypatch.setattr(ex_mod, "get_client", lambda: SimpleNamespace(doc_ai=FakeDocAi()))
    with pytest.raises(RuntimeError) as exc:
        with _http_budget_context():
            ex_mod.run_extract(Path(__file__).parents[1].joinpath("fixtures/samples/synthetic_garage/image.png").read_bytes(), "bill.png", "image/png")
    assert "model" not in seen_kwargs
    assert "400 MODEL_INVALID" in str(exc.value)

