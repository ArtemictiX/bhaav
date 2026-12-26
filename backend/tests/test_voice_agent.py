import pytest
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
