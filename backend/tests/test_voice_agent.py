import pytest
import json
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app

api = TestClient(app)
CALL = "/api/rehearse/call"


def sample(name="garage"):
    return api.post("/api/analyze", data={"sample_id": f"synthetic_{name}"}).json()["quote"]


@pytest.mark.parametrize("name, gap, target, direction", [
    ("garage", "₹400", "₹15,600", "lower"),
    ("import", "₹4,500", "₹22,500", "higher"),
    ("export", "₹3,000", "₹2,15,000", "lower"),
])
def test_playback_matches_manual_readback(name, gap, target, direction):
    q = sample(name)
    script = api.post(CALL, json={"quote": q}).json()
    intro, offer, readback, confirm = script["turns"]
    assert "AI billing assistant" in intro and gap in intro and direction in intro
    assert offer == target and target in readback and target in script["recap"]
    assert "saved" not in str(script)
    for replies, count in (([], 1), ([offer], 3), ([offer, confirm], 4)):
        part = api.post(CALL, json={"quote": q, "replies": replies}).json()
        assert part["turns"] == script["turns"][:count]
        assert bool(part["recap"]) == (count == 4)
        assert part["suggestion"] == (script["turns"][count] if count < 4 else None)


def test_health_advertises_call_practice():
    assert api.get("/api/health").json()["call_practice"] is True


def test_hindi_digits_and_confirmation():
    call = api.post(CALL, json={"quote": sample(), "lang": "hi-IN", "replies": ["१५,६०० रुपये", "हाँ"]}).json()
    assert "एआई" in call["turns"][0] and "₹15,600" in call["recap"]


@pytest.mark.parametrize("replies", [
    ["Yes"], ["₹400"], ["not ₹15,600"], ["₹15,600 and ₹50"], ["15600.001"],
    ["1,5600"], ["USD 15600"], ["-15600"], ["15600", "Yes but ₹20 extra"],
    ["15600", "I do not confirm"], ["15600", "Yes?"], ["yes", "15600"],
])
def test_do_not_infer_or_echo_vendor_intent(replies):
    response = api.post(CALL, json={"quote": sample(), "replies": replies})
    assert response.status_code == 409 and "recap" not in response.text
    assert replies[-1] not in response.text


def test_no_recognition_of_old_quote_or_injected_ticks():
    q = sample()
    assert api.post(CALL, json={"quote": q, "confirmed": True}).status_code == 422
    q["line_items"][0]["amount"] = "8900"
    assert api.post(CALL, json={"quote": q, "replies": ["15600", "yes"]}).status_code == 409


@pytest.mark.parametrize("sector", ["contractor", "landlord"])
def test_incomplete_or_duplicate_is_not_a_correction(sector):
    assert api.post(CALL, json={"quote": sample(sector)}).status_code == 409


def test_hospital_only_requests_documentation():
    q = sample("hospital")
    script = api.post(CALL, json={"quote": q}).json()
    assert script["kind"] == "package" and "exclusions" in script["recap"] and "₹" not in str(script)
    assert api.post(CALL, json={"quote": q, "replies": ["12000", "yes"]}).status_code == 409
    assert api.post(CALL, json={"quote": q, "replies": script["turns"][1::2]}).json() == script


@pytest.mark.parametrize("lang", ["en-IN", "hi-IN"])
@pytest.mark.parametrize("sector", ["garage", "hospital", "import", "export"])
def test_recorded_voice_matches_exact_role_and_audited_line(lang, sector):
    root = Path(__file__).resolve().parents[2] / "frontend"
    manifest = json.loads((root / "src/examples/practiceClips.json").read_text(encoding="utf8"))
    script = api.post(CALL, json={"quote": sample(sector), "lang": lang}).json()
    assert len(script["voice_lines"]) == 4
    for index, line in enumerate(script["voice_lines"]):
        matches = [r for r in manifest if (r["lang"], r["index"], r["line"]) == (lang, index, line)]
        assert len(matches) == 1
        assert (root / "public/examples/practice" / matches[0]["file"]).stat().st_size > 1000
        if index % 2 == 0:
            assert line == script["turns"][index]
    if sector != "hospital":
        assert script["turns"][1] in script["voice_lines"][1]


def test_practice_voice_limits(monkeypatch):
    from app.config import get_settings
    from app.sarvam import client
    settings = get_settings()
    body = {"quote": sample()}
    url = CALL + "/voice/"
    monkeypatch.setattr(settings, "bhaav_mode", "fixture")
    assert api.post(url+"0", json=body).status_code == 503
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 0)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 0)
    assert api.post(url+"0", json={**body, "text":"custom text"}).status_code == 422
    assert api.post(url+"1", json={**body, "replies":[]}).status_code == 422
    assert api.post(url+"4", json=body).status_code == 422
    assert api.post(url+"0", json={"quote":{**body["quote"], "ocr_review":"pending"}}).status_code == 409
    from types import SimpleNamespace
    fake = SimpleNamespace(convert=lambda **kw: pytest.fail("Paid request"))
    monkeypatch.setattr(client, "get_client", lambda: SimpleNamespace(text_to_speech=fake))
    assert api.post(url+"0", json=body).status_code in (429, 503)


def test_practice_spoken_amounts():
    from app.sarvam.voice_agent import spoken_text
    assert spoken_text("₹1,23,000.05, ₹1.", "en-IN") == "123000 rupees and 5 paise, 1 rupee."
    assert spoken_text("₹15,600.50", "hi-IN") == "15600 रुपये और 50 पैसे"
