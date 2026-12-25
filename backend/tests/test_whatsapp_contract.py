"""The chat composer and the full draft must describe the same audit."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    with TestClient(app) as client:
        def run(**fields):
            quote = {
                "line_items": [{"id": "r1", "description": "Service", "amount": "100"}],
                "gstin_present": True,
                "subtotal_stated": "100",
                **fields,
            }
            response = client.post("/api/audit", json=quote)
            assert response.status_code == 200
            return response.json()
        yield run


@pytest.mark.parametrize("total", ["120", "80"])
def test_total_only_all_languages(audit, total):
    result = audit(total_stated=total)
    points = result["whatsapp_composer"]["points"]
    assert [p["id"] for p in points] == ["math:TOTAL_MISMATCH"]
    for lang in ("en", "hi", "hinglish"):
        assert "₹100.00" in points[0][lang] and f"₹{total}.00" in points[0][lang]
        assert "1. " + points[0][lang] in result["whatsapp_drafts"][lang]


def test_tax_only_uses_actual_taxable_base_and_preserves_identity(audit):
    tax = {"label": "GST", "taxable_base": "50", "rate_percent": "18", "amount": "12"}
    extra = {"label": "Other", "taxable_base": "100", "rate_percent": "5", "amount": "6"}
    result = audit(tax_lines=[tax], total_stated="112")
    point, = result["whatsapp_composer"]["points"]
    assert point["id"].startswith("math:TAX_RATE_MISMATCH:")
    for lang in ("en", "hi", "hinglish"):
        assert all(s in point[lang] for s in ("GST", "18%", "₹9.00", "₹12.00"))
        assert point[lang] in result["whatsapp_drafts"][lang]
    reordered = audit(tax_lines=[extra, tax, tax])["whatsapp_composer"]["points"]
    taxes = [p for p in reordered if p["id"].startswith("math:TAX_RATE_MISMATCH:")]
    assert taxes[1] == point
    assert len({p["id"] for p in taxes}) == 3


def test_mixed_rates_without_bases_do_not_invent_tax_errors(audit):
    result = audit(tax_lines=[
        {"label": "GST", "rate_percent": "18", "amount": "12"},
        {"label": "Other", "rate_percent": "5", "amount": "6"},
    ])
    assert "TAX_INCONCLUSIVE" in {f["code"] for f in result["math_findings"]}
    assert not any(p["id"].startswith("math:TAX_RATE_MISMATCH:")
                   for p in result["whatsapp_composer"]["points"])


def test_dependent_subtotal_does_not_dispute_correct_final_total(audit):
    result = audit(subtotal_stated="120", total_stated="100")
    assert result["math_discrepancy_conflict"]
    assert [p["id"] for p in result["whatsapp_composer"]["points"]] == ["math:SUBTOTAL_MISMATCH"]
    assert all("₹40" not in draft for draft in result["whatsapp_drafts"].values())


def test_clean_fallback_does_not_invent_concerns(audit):
    result = audit(total_stated="100")
    composer = result["whatsapp_composer"]
    assert composer["points"] == []
    assert composer["opener"] == result["whatsapp_drafts"]


def test_point_ids_follow_source_rows_across_reordering(audit):
    rows = [{"id": key, "description": label, "quantity": 2, "rate": 20, "amount": 50}
            for key, label in (("r1", "R15"), ("r2", "Labour"))]
    def by_id(items):
        points = audit(line_items=items)["whatsapp_composer"]["points"]
        assert len(points) == 2
        return {p["id"]: p["en"] for p in points}
    assert by_id(rows) == by_id(rows[::-1])


@pytest.mark.parametrize("sample", ["garage", "landlord", "contractor"])
def test_fixture_drafts_match_full_selection(monkeypatch, sample):
    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    with TestClient(app) as client:
        result = client.post("/api/analyze", data={"sample_id": f"synthetic_{sample}"}).json()["audit"]
    composer = result["whatsapp_composer"]
    points = composer["points"]
    assert len({p["id"] for p in points}) == len(points) > 0
    for lang in ("en", "hi", "hinglish"):
        numbered = "\n".join(f"{i}. {p[lang]}" for i, p in enumerate(points, 1))
        sections = [composer["opener"][lang], numbered]
        if composer["closer"]:
            sections.append(composer["closer"][lang])
        assert "\n\n".join(sections) == result["whatsapp_drafts"][lang]
