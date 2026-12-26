from decimal import Decimal

import pytest

from app.diff_engine import budget_preview
from app.sarvam.dictate import parse_dictated_lines
from app.schemas import BudgetPreviewRequest


@pytest.mark.parametrize("join", ["and", "aur", "और", "आणि", "আর", "மற்றும்", "మరియు", "અને", "ಮತ್ತು", "കൂടാതെ", "ਅਤੇ", "ଏବଂ"])
def test_spoken_pairs(join):
    rows = parse_dictated_lines(f"Pick and drop १,२०० {join} visit fee ৮০০.৫০")
    assert [(r.description, r.amount) for r in rows] == [
        ("Pick and drop", Decimal("1200")), ("visit fee", Decimal("800.50"))]


@pytest.mark.parametrize("text", ["Cable 3 kg", "Paint 5 ltr", "Flooring 100 sqft", "Rice 2 किलो",
                                  "Brake pads 2 x 400", "Filter R15", "Oil 2.345",
                                  "GST 18%", "Discount 200", "छूट 200", "தள்ளுபடி 200", "ছাড় 200",
                                  "Return −₹400", "Refund (400)", "Work 1,00"])
def test_never_fill_uncertain_charge(text):
    row, = parse_dictated_lines(text)
    assert row.needs_review and row.amount is None


def test_reserve_exceeding_budget_floors_spendable_and_computes_full_funding_gap():
    request = BudgetPreviewRequest.model_validate({
        "quote": {"vendor_type": "electrician", "total_stated": "2000",
                  "line_items": [{"id": "a", "description": "Wiring", "amount": "2000"}]},
        "target": "1000", "reserve": "1500", "reconsider": []})
    result = budget_preview(request)
    assert result["spendable"] == "0.00"
    assert result["shortfall"] == "2000.00"
    assert result["funding_gap"] == "2500.00"
    assert result["monthly_3"] == "833.34"
    assert "1000" not in result["message"] and "1500" not in result["message"]


@pytest.mark.parametrize("text", ["OIL 5 L", "கம்பி 3 மீட்டர்", "তেল ৫ লিটার", "Cable 2 metres"])
def test_quantity_alone_never_sets_price(text):
    row, = parse_dictated_lines(text)
    assert row.amount is None and row.needs_review


def test_no_partial_import():
    rows = parse_dictated_lines("\n".join(["Work 400"] * 21))
    assert len(rows) == 1 and rows[0].needs_review and rows[0].amount is None


def test_full_goal_includes_unconfirmed_work_and_reserve():
    request = BudgetPreviewRequest.model_validate({
        "quote": {"vendor_type": "electrician", "total_stated": "2000",
                  "line_items": [{"id": "a", "description": "Wiring", "amount": "1700"},
                                 {"id": "b", "description": "Visit", "amount": "300"}]},
        "target": "1900", "reserve": "100", "reconsider": ["b"]})
    result = budget_preview(request)
    assert result["shortfall"] == "0.00"
    assert result["funding_gap"] == "200.00"
    assert result["monthly_3"] == "66.67"
    assert result["monthly_12"] == "16.67"
    assert "66.67" not in result["message"]
    request.target = Decimal("2400")
    assert budget_preview(request)["funding_gap"] == "0.00"
