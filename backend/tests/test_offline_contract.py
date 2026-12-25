import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    with TestClient(app) as api:
        yield api


def test_independent_tax_checks(client):
    quote = dict(line_items=[dict(id="r1", description="Service", amount=100)],
                 subtotal_stated=100, total_stated=121, gstin_present=True,
                 tax_lines=[dict(label=label, taxable_base=100, rate_percent=9, amount=amount)
                            for label, amount in [("CGST", 10), ("SGST", 11)]])
    audit = client.post("/api/audit", json=quote).json()
    assert audit["math_discrepancy_total"] is None
    assert not audit["math_discrepancy_conflict"]
    assert "2 checks failed" in audit["verdict_en"]
    assert "2 जाँचें विफल" in audit["verdict_hi"]
    assert [f["tax_index"] for f in audit["math_findings"] if f["severity"] == "red"] == [0, 1]
    for lang in ("en", "hi"):
        result = client.post("/api/verdict/speak", json={"quote": quote, "lang": lang + "-IN"})
        assert result.json()["script"] == audit["verdict_" + lang]


@pytest.mark.parametrize("bad", [
    {"line_items": [{"id": "r1", "qty": 2, "rate": 100, "amount": 300}]},
    {"tax_lines": [{"label": "GST", "rate": 18}]},
    {"total": 123},
    {"private-sentinel": "private-sentinel"},
    {"total_stated": "private-sentinel"},
])
def test_invalid_contract_never_silently_passes_or_reflects_input(client, bad):
    for path, body in [("/api/audit", bad), ("/api/compare", {"estimate": {}, "final_bill": bad})]:
        res = client.post(path, json=body)
        assert res.status_code == 422
        assert "private-sentinel" not in res.text
        assert "input" not in res.json()["detail"][0]
        if "line_items" in bad:
            assert "quantity" in res.text


def test_valid_quantity_reaches_math_engine(client):
    row = dict(id="r1", description="Painting", quantity=2, rate=100, amount=300)
    data = client.post("/api/audit", json={"line_items": [row], "total_stated": 300}).json()
    assert data["math_discrepancy_total"] == "100.00"
