from __future__ import annotations

from decimal import Decimal
import pytest
from PIL import Image, PngImagePlugin
from pydantic import ValidationError

from app.config import Settings
from app.sarvam.decisions import map_decisions_to_flags, normalize_decisions_response
from app.sarvam.extract import _extract_row_annotation, strip_pii_fields
from app.schemas import LineItem, Quote, QuoteTerms
from scripts.privacy_preflight import verify_png
from scripts.sanitize_png import sanitize_to_strict_rgb_png


def test_extract_prefers_tight_bbox_norm_over_table_region_norm():
    # Mirrors real live Sarvam Vision Extract annotation output where description/quantity carry tight
    # per-row bbox_norm while rate/amount/raw_text carry coarse table-wide region_norm.
    ann = {
        "description": {
            "confidence": 1.0,
            "sources": [
                {
                    "page_num": 1,
                    "bbox_norm": [0.1511, 0.2868, 0.3156, 0.3018],
                    "region_norm": [0.0512, 0.2108, 0.9510, 0.6568],
                }
            ],
        },
        "quantity": {
            "confidence": 0.9311,
            "sources": [
                {
                    "page_num": 1,
                    "bbox_norm": [0.6167, 0.2886, 0.6267, 0.3018],
                    "region_norm": [0.0512, 0.2108, 0.9510, 0.6568],
                }
            ],
        },
        "amount": {
            "confidence": 1.0,
            "sources": [
                {
                    "page_num": 1,
                    "region_norm": [0.0512, 0.2108, 0.9510, 0.6568],
                }
            ],
        },
    }
    conf, bbox = _extract_row_annotation(ann)
    assert conf == 0.931
    assert bbox == [0.1511, 0.2868, 0.6267, 0.3018]
    # Height must remain tight (~1.5% of page), NOT the 45% table region
    assert (bbox[3] - bbox[1]) < 0.05


def test_rto_prefix_redacts_indian_plates_but_preserves_part_codes():
    cleaned = strip_pii_fields(
        {
            "description": "Part XZ-02-AB-1234 and HD-12-VA-1000 for vehicle KA 01 AB 1234 / MH12DE1433",
        }
    )
    assert "XZ-02-AB-1234" in cleaned["description"]
    assert "HD-12-VA-1000" in cleaned["description"]
    assert "KA 01 AB 1234" not in cleaned["description"]
    assert "MH12DE1433" not in cleaned["description"]


def test_quote_terms_forbids_unknown_fields():
    with pytest.raises(ValidationError):
        QuoteTerms.model_validate({"warranty": "6 months", "unknown_term": "x"})


def test_live_prism_uses_calibrated_class_probability_not_entropy_margin():
    # Mirrors real live Sarvam Prism output (backend/fixtures/raw/prism.json) where `confidence`
    # is entropy-margin (0.405) while calibrated P(vague_lump_sum)=0.554 and P(clear)=0.062.
    raw = {
        "r3_flag": {
            "type": "choice",
            "choice": "vague_lump_sum",
            "confidence": 0.40515,
            "probabilities": {
                "clear": 0.0625,
                "vague_lump_sum": 0.5539,
                "missing_spec_or_brand": 0.3657,
                "possible_overlap_double_bill": 0.0179,
            },
        },
        "r3_evaluable": {
            "type": "noul",
            "noul": 0.1047,
        },
    }
    norm = normalize_decisions_response(raw, source="sarvam-prism")
    assert round(norm["r3_flag"]["confidence"], 4) == 0.5539

    quote = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r3", description="Misc consumables", amount=Decimal("2400"))],
    )
    row_flags, _ = map_decisions_to_flags(quote, [], norm)
    assert len(row_flags) == 1
    assert row_flags[0].label == "vague_lump_sum"
    assert row_flags[0].severity == "amber"


def test_cors_origins_strips_trailing_slashes():
    s = Settings(cors_origins="https://bhaav.vercel.app/, http://localhost:5173/ ")
    assert s.cors_origins_list == ["https://bhaav.vercel.app", "http://localhost:5173"]


def test_sanitize_png_flattens_rgba_and_metadata_to_pass_verify_png(tmp_path):
    src = tmp_path / "phone_screenshot.png"
    dst = tmp_path / "A.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("Software", "SnippingTool")
    Image.new("RGBA", (24, 24), (255, 255, 255, 255)).save(src, pnginfo=info, dpi=(144, 144))

    with pytest.raises(ValueError):
        verify_png(src)

    digest = sanitize_to_strict_rgb_png(src, dst)
    assert len(digest) == 64
    assert verify_png(dst) == digest


@pytest.mark.parametrize("plate", ["24 BH 1234 AB", "22-bh-4321-XY", "25BH5678PQ", "TG 01 AB 2345"])
def test_registration_in_free_text_is_removed_without_losing_part_codes(plate):
    assert strip_pii_fields(f"R15 / {plate}") == "R15 / [REDACTED]"


@pytest.mark.parametrize("bad", [
    [0.9, 0.2, 0.1, 0.3], [0, 0, 1, 0], [0, False, 1, 1],
    [0, float("nan"), 1, 1], [0, 0, 1, 1.5], [0, 0, 1, 0.00001],
])
def test_invalid_tight_box_does_not_mask_valid_region(bad):
    region = [0.1, 0.2, 0.8, 0.3]
    source = {"bbox_norm": bad, "region_norm": region}
    assert _extract_row_annotation({"sources": [source]}) == (None, region)
    assert _extract_row_annotation({"sources": [{"bbox_norm": bad}]}) == (None, None)


@pytest.mark.parametrize("disconnect_at", [0, 1, 2])
def test_abandoned_analysis_skips_remaining_provider_stages(monkeypatch, disconnect_at):
    import asyncio
    from contextlib import nullcontext
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app import main
    from app.schemas import PreflightResult

    calls = []
    request = AsyncMock()
    request.is_disconnected.side_effect = [False] * disconnect_at + [True]
    monkeypatch.setattr(main, "check_and_increment_upload", lambda *a, **kw: None)
    monkeypatch.setattr(main, "live_concurrency_guard", lambda req: nullcontext())
    monkeypatch.setattr(main, "run_preflight", lambda *a, **kw: calls.append("preflight") or PreflightResult())
    monkeypatch.setattr(main, "run_extract", lambda *a, **kw: calls.append("extract") or Quote())
    monkeypatch.setattr(main, "_run_audit_pipeline", lambda *a, **kw: pytest.fail("unexpected audit"))
    with pytest.raises(HTTPException) as err:
        asyncio.run(main.analyze_endpoint(request, file=None, sample_id="synthetic_garage", lang="en-IN", force=False))
    assert err.value.status_code == 499
    assert calls == ["preflight", "extract"][:disconnect_at]


def test_sarvam_client_connection_pool_cache_and_shared_helpers(monkeypatch):
    from app.config import get_settings
    from app.numbers import quantize_inr
    from app.sarvam import client as c_mod

    c_mod._cached_client.cache_clear()
    created: list[str] = []

    class DummySDK:
        def __init__(self, api_subscription_key: str) -> None:
            created.append(api_subscription_key)
            self.key = api_subscription_key

    monkeypatch.setattr(c_mod, "SarvamAI", DummySDK)
    settings = get_settings()
    monkeypatch.setattr(settings, "sarvam_api_key", "key-alpha")

    c1 = c_mod.get_client()
    c2 = c_mod.get_client()
    assert c1 is c2
    assert created == ["key-alpha"]

    monkeypatch.setattr(settings, "sarvam_api_key", "key-beta")
    c3 = c_mod.get_client()
    assert c3 is not c1
    assert created == ["key-alpha", "key-beta"]
    c_mod._cached_client.cache_clear()

    assert c_mod.strip_json_fences("```json\n{\"ok\": true}\n```") == '{"ok": true}'
    assert quantize_inr(Decimal("12.345")) == Decimal("12.35")



def test_sanitizer_hides_transparent_pixels_and_preserves_existing_slot(tmp_path):
    src, dst = tmp_path / "source.png", tmp_path / "A.png"
    image = Image.new("RGBA", (12, 12), (0, 0, 0, 0))
    image.putpixel((1, 1), (12, 34, 56, 255))
    image.save(src)
    digest = sanitize_to_strict_rgb_png(src, dst)
    with Image.open(dst) as result:
        assert result.getpixel((0, 0)) == (255, 255, 255)
        assert result.getpixel((1, 1)) == (12, 34, 56)
    with pytest.raises(FileExistsError):
        sanitize_to_strict_rgb_png(src, dst)
    assert verify_png(dst) == digest


@pytest.mark.parametrize("invalid", [
    {"choice": "clear", "probabilities": {"clear": float("nan")}},
    {"choice": "clear", "confidence": 1.3},
    {"choice": "clear", "probabilities": ["clear"]},
    {"choice": "unknown", "confidence": 0.98},
    {"type": "noul", "noul": 0.99},
    {"type": "choice"},
])
def test_one_bad_decision_keeps_other_rows_without_paid_fallback(monkeypatch, invalid):
    from unittest.mock import Mock
    from app.config import get_settings
    from app.ratelimit import _http_budget_context
    from app.sarvam import decisions

    settings = get_settings()
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    client = Mock()
    client.decisions.create.return_value.answers = {
        "r1_flag": invalid,
        "r2_flag": {"choice": "clear", "probabilities": {"clear": 0.95}},
        "r2_evaluable": {"noul": "nan"},
    }
    monkeypatch.setattr(decisions, "get_client", lambda: client)
    quote = Quote(line_items=[LineItem(id="r1"), LineItem(id="r2")])
    with _http_budget_context():
        flags, _ = decisions.audit_quote_with_prism(quote, [])
    assert flags[0].label == "abstain"
    assert flags[1].label == "cannot_judge"
    assert flags[1].confidence == 0.95
    client.decisions.create.assert_called_once()
    client.chat.completions_v2.assert_not_called()
