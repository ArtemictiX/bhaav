from app.math_engine import audit_math, build_verdict_text
from app.sarvam.extract import normalize_extracted_payload, strip_pii_fields
from app.schemas import LineItem, Quote


def test_clean_quote_does_not_request_a_correction():
    quote = Quote(line_items=[LineItem(id="a", description="Oil", amount=100)], total_stated=100)
    findings, status = audit_math(quote)
    assert status == "ok"
    assert "corrected bill" not in build_verdict_text(quote, findings, status, [], lang="en-IN")
    assert "सही बिल" not in build_verdict_text(quote, findings, status, [], lang="hi-IN")


def test_free_text_identifiers_and_alternate_key_spellings():
    token = "29abcde1234f1zx"
    payload = {"line_items": [{"description": f"Service_{token}", "amount": "100"}],
               "annotations": [{"GSTIN Number": "discard", "phoneNumber": "discard"}],
               "gstin_present": True}
    clean = strip_pii_fields(payload)
    assert clean["annotations"] == [{}]
    assert clean["gstin_present"] is True
    assert token not in normalize_extracted_payload(payload).model_dump_json()
