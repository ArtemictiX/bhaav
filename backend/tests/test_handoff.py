import json
import re
from unittest.mock import Mock

from app.sarvam import questions
from app.schemas import Quote, RowFlag

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.numbers import parse_inr, parse_quantity


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    return TestClient(app)


@pytest.mark.parametrize("field,value", [
    ("description", "OEM oil filter, 1 unit, ABC brand"),
    ("amount", "2,401"),
    ("quantity", "2"),
])
def test_fixture_edits_invalidate_dependent_decisions(client, field, value):
    sample = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()
    quote = sample["quote"]
    original = quote["line_items"][2][field]
    quote["line_items"][2][field] = value
    url = "/api/audit?sample_id=synthetic_garage"
    result = client.post(url, json=quote).json()
    flags = {f["row_id"]: f for f in result["row_flags"]}
    assert flags["r3"]["label"] == flags["r4"]["label"] == "abstain"
    assert "Review abstained rows manually" in str(result["telemetry"])
    assert flags["r1"]["label"] == "cannot_judge"
    assert all(q["row_id"] != "r3" for q in result["questions"])
    for draft in result["whatsapp_drafts"].values():
        assert quote["line_items"][2]["description"] not in draft
    quote["line_items"][2][field] = original
    assert client.post(url, json=quote).json()["row_flags"] == sample["audit"]["row_flags"]


@pytest.mark.parametrize("vendor", ["garage", "landlord", "contractor"])
def test_copy_uses_descriptions(client, vendor):
    result = client.post("/api/analyze", data={"sample_id": "synthetic_" + vendor}).json()
    audit = result["audit"]
    names = {item["id"]: item["description"] for item in result["quote"]["line_items"]}
    drafts = audit["whatsapp_drafts"]
    assert 0 < len(audit["questions"]) <= 3
    for q in audit["questions"]:
        for text in (q["text_en"], q["text_local"]):
            assert not re.search(r"\br\d+\b", text)
            if q["row_id"]:
                assert names[q["row_id"]] in text
    for draft in drafts.values():
        assert not re.search(r"\br\d+\b", draft)
    if vendor == "landlord":
        for draft in drafts.values():
            points = draft.split("\n\n", 1)[1].splitlines()
            assert len(points) >= 2
            assert all(line.startswith(f"{i}. ") for i, line in enumerate(points, 1))
        assert "deposit refund" in drafts["en"]
        assert "जमा राशि" in drafts["hi"]
        assert "Deposit" in drafts["hinglish"]
        assert all(d.count("Geyser servicing") == 1 for d in drafts.values())
        assert "estimate" not in drafts["en"]


@pytest.mark.parametrize("raw", ["₹1,25,000/-", "125,000", "1,25,000.00"])
def test_grouped_audit(client, raw):
    response = client.post("/api/audit", json={
        "line_items": [{"id": "r1", "description": "Oil", "amount": raw}],
        "subtotal_stated": "125000",
    })
    assert response.json()["math_status"] == "ok"


@pytest.mark.parametrize("raw", ["123,45,678", "2,4,0", "2,,400", "1,000.0,1"])
def test_bad_grouping_rejected(client, raw):
    assert parse_inr(raw) is None
    assert parse_quantity(raw) is None
    response = client.post("/api/audit", json={"tax_lines": [{"label": "GST", "amount": raw}]})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "amount"


def test_gstin_only_edit(client):
    quote = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()["quote"]
    quote["gstin_present"] = not quote["gstin_present"]
    data = client.post("/api/audit?sample_id=synthetic_garage", json=quote).json()
    assert "Review abstained rows manually" not in str(data["telemetry"])


def test_part_codes_and_internal_ids(client, monkeypatch):
    from app.ratelimit import _http_budget_context

    sample = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()
    quote = Quote.model_validate(sample["quote"])
    flags = [RowFlag.model_validate(f) for f in sample["audit"]["row_flags"]]
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "mock")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    sdk = Mock()
    monkeypatch.setattr(questions, "get_client", lambda: sdk)
    choice = Mock()
    choice.message.content = json.dumps({"questions": [
        {"text_en": "Is R15 compatible with R22?"},
        {"text_en": "Check r1?"},
        {"text_en": "Check?", "text_local": "r3?"},
    ]})
    sdk.chat.completions_v2.return_value.choices = [choice]
    with _http_budget_context():
        result = questions.generate_questions(quote, [], flags, [])
    assert [q.text_en for q in result] == ["Is R15 compatible with R22?"]


@pytest.mark.parametrize("side", ["estimate", "final_bill"])
@pytest.mark.parametrize("field", ["subtotal_stated", "total_stated"])
def test_conflicts_block_delta(client, side, field):
    doc = {"line_items": [{"id": "r1", "description": "Oil", "amount": "18000"}]}
    body = {"estimate": doc, "final_bill": doc}
    body[side] = {**doc, field: "40,000"}
    data = client.post("/api/compare", json=body).json()
    assert data["has_conflict"]
    assert data["total_delta"] is data["total_pct_change"] is None
    assert data["estimate_computed"] == data["final_computed"] == "18000.00"
    assert [f["code"] for f in data["findings"]] == [field.split("_")[0].upper() + "_CONFLICT"]


def test_tax_discount_and_incomplete_tax(client):
    doc = {"line_items": [{"id": "r1", "description": "Oil", "amount": "100"}]}
    bill = {**doc, "tax_lines": [{"label": "GST", "amount": "5.50"}],
            "discount": "10", "total_stated": "95.50"}
    body = {"estimate": doc, "final_bill": bill}
    data = client.post("/api/compare", json=body).json()
    assert not data["has_conflict"]
    assert data["total_delta"] == "-4.50"
    bill["tax_lines"][0]["amount"] = None
    assert client.post("/api/compare", json=body).status_code == 422
