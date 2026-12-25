from app.sarvam.rehearse import is_valid_tts_script, start_rehearsal, step_rehearsal
from app.schemas import RehearseStartRequest, RehearseTurnRequest


def test_script_validator_blocks_romanized_hindi():
    assert is_valid_tts_script("अरे सर, इसमें OEM पार्ट डाला है।", "hi-IN") is True
    assert is_valid_tts_script("Arre sir, isme original part dala hai, kam nahi hoga", "hi-IN") is False
    assert is_valid_tts_script("Sir, this is our standard workshop rate.", "en-IN") is True


def test_rehearsal_start_and_polite_specific_turn_unlocks_concession():
    start = start_rehearsal(
        RehearseStartRequest(
            vendor_type="garage",
            row_id="r3",
            row_description="Misc consumables",
            row_amount="2400",
            flag_label="vague_lump_sum",
            lang="hi-IN",
        )
    )
    assert start.vendor_reply
    assert is_valid_tts_script(start.vendor_reply, "hi-IN")
    assert len(start.suggested_replies) >= 1

    turn = step_rehearsal(
        RehearseTurnRequest(
            vendor_type="garage",
            row_id="r3",
            row_description="Misc consumables",
            row_amount="2400",
            flag_label="vague_lump_sum",
            lang="hi-IN",
            user_text="कृपया सर, Misc consumables का छोटा आइटमाइज्ड ब्रेकअप और बिल दिखा दीजिए।",
        )
    )
    assert turn.meters is not None
    assert turn.meters.outcome == "conceding"
    assert turn.meters.politeness_kept >= 0.8
    assert turn.meters.spec_requested >= 0.8


def test_rehearsal_rude_turn_triggers_defensive_vendor():
    turn = step_rehearsal(
        RehearseTurnRequest(
            vendor_type="garage",
            row_id="r3",
            row_description="Misc consumables",
            row_amount="2400",
            lang="en-IN",
            user_text="This is a total scam and fraud, you are cheating me!",
        )
    )
    assert turn.meters is not None
    assert turn.meters.outcome == "defensive"
    assert turn.meters.politeness_kept < 0.4
