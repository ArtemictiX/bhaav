from decimal import Decimal
from unittest.mock import MagicMock, patch

from app.config import get_settings
from app.ratelimit import _http_budget_context
from app.sarvam.decisions import decide, map_decisions_to_flags, normalize_decisions_response
from app.schemas import LineItem, MathFinding, Quote


def test_normalize_system_one_response_types():
    raw = {
        "r1_evaluable": {"type": "noul", "noul": 0.41},
        "r3_flag": {
            "type": "choice",
            "choice": "vague_lump_sum",
            "confidence": 0.88,
            "probabilities": {"clear": 0.04, "vague_lump_sum": 0.88, "missing_spec_or_brand": 0.06, "possible_overlap_double_bill": 0.02},
        },
        "clarity": {
            "type": "score",
            "score": 2.0,
            "confidence": 0.71,
            "legend": {"1": "poor", "2": "partial", "3": "clear"},
            "probabilities": {"1": 0.2, "2": 0.71, "3": 0.09},
        },
    }
    norm = normalize_decisions_response(raw, source="sarvam-prism")
    assert norm["r1_evaluable"]["top"] == "no"
    assert norm["r1_evaluable"]["confidence"] == 0.41
    assert norm["r3_flag"]["top"] == "vague_lump_sum"
    assert norm["r3_flag"]["confidence"] == 0.88
    assert norm["clarity"]["top"] == 2.0
    assert norm["clarity"]["source"] == "sarvam-prism"


def test_decide_retries_once_then_falls_back_to_abstain(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    questions = {
        "r1_flag": {
            "type": "choice",
            "instructions": "Classify r1",
            "criteria": {"clear": "ok", "vague_lump_sum": "vague"},
        }
    }
    mock_client = MagicMock()
    mock_client.decisions.create.side_effect = TimeoutError("504 timeout")
    mock_client.chat.completions_v2.side_effect = RuntimeError("LLM down")

    with patch("app.sarvam.decisions.get_client", return_value=mock_client), _http_budget_context():
        result = decide("sarvam-prism", "{}", questions)

    # 2 attempts on Prism (initial + 1 retry) before fallback
    assert mock_client.decisions.create.call_count == 2
    assert mock_client.chat.completions_v2.call_count == 1
    assert result["r1_flag"]["source"] == "abstain"
    assert result["r1_flag"]["top"] is None


def test_decide_falls_back_to_105b_json(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    questions = {
        "r1_evaluable": {
            "type": "noul",
            "instructions": "Evaluable?",
        }
    }
    fake_msg = MagicMock()
    fake_msg.content = '{"answers": {"r1_evaluable": {"noul": 0.25}}}'
    fake_choice = MagicMock()
    fake_choice.message = fake_msg
    fake_resp = MagicMock()
    fake_resp.choices = [fake_choice]

    mock_client = MagicMock()
    mock_client.decisions.create.side_effect = ValueError("bad status")
    mock_client.chat.completions_v2.return_value = fake_resp

    with patch("app.sarvam.decisions.get_client", return_value=mock_client), _http_budget_context():
        result = decide("sarvam-prism", "{}", questions)

    assert result["r1_evaluable"]["source"] == "fallback-105b"
    assert result["r1_evaluable"]["confidence"] == 0.25


def test_map_decisions_applies_abstention_and_red_elevation():
    quote = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(id="r1", description="Clutch overhaul", amount=Decimal("8500"), item_type="part"),
            LineItem(id="r2", description="Misc consumables", amount=Decimal("2400"), item_type="fee"),
            LineItem(id="r3", description="Blurry row", amount=None, readable=False),
        ],
    )
    math_findings = [
        MathFinding(
            code="ROW_ARITHMETIC_MISMATCH",
            severity="red",
            row_ids=["r2"],
            expected=Decimal("2000"),
            actual=Decimal("2400"),
            delta=Decimal("400"),
            message="Mismatch",
        )
    ]
    decisions = {
        "r1_flag": {"type": "choice", "top": "missing_spec_or_brand", "confidence": 0.78, "probs": {}, "source": "fixture"},
        "r1_evaluable": {"type": "noul", "top": "no", "confidence": 0.41, "probs": {}, "source": "fixture"},
        "r2_flag": {"type": "choice", "top": "vague_lump_sum", "confidence": 0.88, "probs": {}, "source": "fixture"},
        "r2_evaluable": {"type": "noul", "top": "yes", "confidence": 0.75, "probs": {}, "source": "fixture"},
        "missing_old_part_return": {"type": "noul", "top": "yes", "confidence": 0.92, "probs": {}, "source": "fixture"},
    }
    row_flags, quote_flags = map_decisions_to_flags(quote, math_findings, decisions)
    by_id = {rf.row_id: rf for rf in row_flags}

    assert by_id["r1"].severity == "grey"
    assert by_id["r1"].label == "cannot_judge"
    assert by_id["r2"].severity == "red"  # elevated by math finding
    assert by_id["r3"].severity == "grey"
    assert by_id["r3"].label == "unreadable"
    assert any(qf.code == "missing_old_part_return" for qf in quote_flags)
