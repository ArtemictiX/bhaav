import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
path = "/api/compare/receipt"


@pytest.fixture
def pair():
    sample = Path(__file__).parents[1] / "fixtures/compare/service_visit.json"
    bill = json.loads(sample.read_text(encoding="utf8"))["final_bill"]
    receipt = json.loads(json.dumps(bill))
    receipt["line_items"][2].update(rate="0", amount="0")
    receipt.update(total_stated="1700", subtotal_stated="1700")
    return dict(invoice=bill, receipt=receipt, paid="1,700", same_work=True)


def test_waived_fee_and_reordered_rows(pair):
    pair["receipt"]["line_items"].reverse()
    response = client.post(path, json=pair)
    assert response.json() == dict(invoice="2000.00", paid="1700.00", reduction="300.00")
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("price,paid,reduction", [
    ("299.99", "1999.99", "0.01"), ("300", "2000", "0.00"), ("301", "2001", "0.00"),
])
def test_paise_and_no_reduction(pair, price, paid, reduction):
    receipt = pair["receipt"]
    receipt["line_items"][2].update(rate=price, amount=price)
    receipt.update(total_stated=paid, subtotal_stated=paid)
    pair["paid"] = paid
    assert client.post(path, json=pair).json()["reduction"] == reduction


@pytest.mark.parametrize("change", [
    lambda p: p.update(same_work=False),
    lambda p: p.update(same_work="true"),
    lambda p: p.update(paid="1699.99"),
    lambda p: p["receipt"]["line_items"].pop(),
    lambda p: p["receipt"]["line_items"][2].update(quantity="2"),
    lambda p: p["receipt"]["line_items"][2].update(unit="kg"),
    lambda p: p["receipt"]["line_items"][2].update(rate="-1"),
    lambda p: p["receipt"]["line_items"][2].update(amount="0.001"),
    lambda p: p["invoice"]["line_items"][0].update(rate="9"*60),
    lambda p: p["receipt"]["line_items"][2].update(description="Electrical materials"),
    lambda p: p["receipt"]["line_items"][2].update(description="Visit fees"),
    lambda p: p["receipt"]["line_items"][2].update(readable=False),
    lambda p: p["receipt"].update(ocr_review="pending"),
    lambda p: p["invoice"].update(ocr_review="amounts"),
    lambda p: p["invoice"].update(total_stated=None),
    lambda p: p["invoice"].update(total_stated="2000.01"),
])
def test_no_unsubstantiated_reduction(pair, change):
    change(pair)
    assert client.post(path, json=pair).status_code == 422


def test_hospital_advance(pair):
    pair["invoice"]["vendor_type"] = pair["receipt"]["vendor_type"] = "hospital"
    pair["receipt"].update(discount="100", total_stated="1600")
    pair["paid"] = "1600"
    assert "advances" in client.post(path, json=pair).json()["detail"]


def test_non_hospital_advance_row_and_pending_invoice_blocked(pair):
    # A contractor/electrician "Advance paid" discount row must never count as a price reduction.
    pair["receipt"]["line_items"].append(
        dict(id="adv", description="Advance paid", item_type="discount", quantity="1", rate="200", amount="200", readable=True)
    )
    pair["receipt"].update(total_stated="1500", subtotal_stated="1700")
    pair["paid"] = "1500"
    resp = client.post(path, json=pair)
    assert resp.status_code == 422 and "advances" in resp.json()["detail"].lower()


def test_pending_invoice_and_zero_payment_blocked(pair):
    pending = json.loads(json.dumps(pair))
    pending["invoice"]["ocr_review"] = "pending"
    assert client.post(path, json=pending).status_code == 422

    zero_paid = json.loads(json.dumps(pair))
    for row in zero_paid["receipt"]["line_items"]:
        row.update(rate="0", amount="0")
    zero_paid["receipt"].update(total_stated="0", subtotal_stated="0")
    zero_paid["paid"] = "0"
    assert client.post(path, json=zero_paid).status_code == 422
