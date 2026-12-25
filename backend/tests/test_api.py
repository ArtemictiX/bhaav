from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import LineItem, Quote, TaxLine

client = TestClient(app)


def test_health_ok():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["mode"] in {"fixture", "live"}
    assert isinstance(body["key_configured"], bool)


def test_samples_lists_all_three_synthetic_samples():
    resp = client.get("/api/samples")
    assert resp.status_code == 200
    samples = resp.json()
    ids = {s["id"] for s in samples}
    assert {"synthetic_garage", "synthetic_landlord", "synthetic_contractor"}.issubset(ids)

    for sid in ("synthetic_garage", "synthetic_landlord", "synthetic_contractor"):
        img_resp = client.get(f"/api/samples/{sid}/image")
        assert img_resp.status_code == 200
        assert img_resp.headers["content-type"] == "image/png"


def test_compare_samples_and_compare_endpoint():
    resp = client.get("/api/compare-samples")
    assert resp.status_code == 200
    pairs = resp.json()
    assert len(pairs) >= 1
    pair = pairs[0]
    cmp_resp = client.post(
        "/api/compare",
        json={"estimate": pair["estimate"], "final_bill": pair["final_bill"]},
    )
    assert cmp_resp.status_code == 200
    body = cmp_resp.json()
    codes = {f["code"] for f in body["findings"]}
    assert "UNAPPROVED_NEW_ITEM" in codes
    assert "PRICE_CREEP" in codes


def test_rehearse_endpoints_fixture():
    s = client.post(
        "/api/rehearse/start",
        json={
            "vendor_type": "garage",
            "row_id": "r3",
            "row_description": "Misc consumables",
            "row_amount": "2400",
            "lang": "en-IN",
        },
    )
    assert s.status_code == 200
    assert s.json()["vendor_reply"]

    t = client.post(
        "/api/rehearse/turn",
        json={
            "vendor_type": "garage",
            "row_id": "r3",
            "row_description": "Misc consumables",
            "row_amount": "2400",
            "lang": "en-IN",
            "user_text": "Could you please share an itemized breakdown of the consumables?",
        },
    )
    assert t.status_code == 200
    assert t.json()["meters"]["outcome"] == "conceding"


def test_audit_returns_whatsapp_drafts_and_india_rules():
    resp = client.post("/api/analyze", data={"sample_id": "synthetic_landlord", "lang": "hi-IN"})
    assert resp.status_code == 200
    body = resp.json()
    audit = body["audit"]
    assert set(audit["whatsapp_drafts"].keys()) == {"en", "hi", "hinglish"}
    rule_codes = {r["code"] for r in audit["rule_findings"]}
    assert "UNITEMIZED_DEPOSIT_DEDUCTION" in rule_codes
    assert "GST_WITHOUT_GSTIN" in rule_codes


def test_audit_canonical_quote_fixture():
    quote = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(id="r1", description="Clutch overhaul", quantity=Decimal("1"), rate=Decimal("8500"), amount=Decimal("8500"), item_type="part"),
            LineItem(id="r2", description="Labour", quantity=Decimal("1"), rate=Decimal("3200"), amount=Decimal("3200"), item_type="labour"),
            LineItem(id="r3", description="Misc consumables", amount=Decimal("2400"), item_type="fee"),
            LineItem(id="r4", description="Clutch fitting", quantity=Decimal("1"), rate=Decimal("1500"), amount=Decimal("1500"), item_type="labour"),
        ],
        subtotal_stated=Decimal("16000"),
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("2880"))],
        total_stated=Decimal("18880"),
    )
    resp = client.post("/api/audit?sample_id=synthetic_garage&lang=hi-IN", json=quote.model_dump(mode="json"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["math_status"] == "issues"
    sub = [f for f in body["math_findings"] if f["code"] == "SUBTOTAL_MISMATCH"]
    assert len(sub) == 1
    assert Decimal(sub[0]["delta"]) == Decimal("400")
    assert len(body["questions"]) <= 3
    assert len(body["questions"]) >= 1


def test_analyze_synthetic_sample_fixture():
    resp = client.post("/api/analyze", data={"sample_id": "synthetic_garage", "lang": "en-IN"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["preflight"]["proceed_recommended"] is True
    assert body["audit"]["math_status"] == "issues"
    assert len(body["telemetry"]) >= 3


def test_upload_oversize_rejected():
    too_big = b"0" * (8 * 1024 * 1024 + 10)
    resp = client.post(
        "/api/preflight",
        files={"file": ("big.png", too_big, "image/png")},
    )
    assert resp.status_code == 413


def test_upload_unsupported_type_rejected():
    resp = client.post(
        "/api/preflight",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert resp.status_code == 415
