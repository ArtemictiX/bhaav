import json
from decimal import Decimal

import pytest
from PIL import Image, PngImagePlugin

from app.sarvam.extract import strip_pii_fields
from scripts import benchmark as b
from scripts.privacy_preflight import preflight, verify_png


def test_preflight_and_fixture_controls(capsys):
    preflight()
    b.demo()
    assert "No OCR" in capsys.readouterr().out
    data = {"amount": "9876543210", "description": "R15 R22", "emailAddress": "private"}
    assert strip_pii_fields(data) == {"amount": "9876543210", "description": "R15 R22"}


@pytest.mark.parametrize("kind", ["metadata", "alpha", "appended", "truncated"])
def test_unsafe_rasters(tmp_path, kind):
    path = tmp_path / "A.png"
    info = PngImagePlugin.PngInfo()
    if kind == "metadata":
        info.add_text("Author", "private")
    Image.new("RGBA" if kind == "alpha" else "RGB", (10, 10)).save(path, pnginfo=info)
    if kind == "appended":
        path.write_bytes(path.read_bytes() + b"private")
    if kind == "truncated":
        path.write_bytes(path.read_bytes()[:-10])
    with pytest.raises(ValueError):
        verify_png(path)


@pytest.fixture
def suite(tmp_path):
    b.initialize(tmp_path)
    manifest = tmp_path / "manifest.json"
    with pytest.raises(FileExistsError):
        b.initialize(tmp_path)
    with pytest.raises(b.Blocked):
        b.checked(tmp_path)
    slots = json.loads(manifest.read_bytes())
    for n, (key, case) in enumerate(slots.items()):
        path = tmp_path / f"{key}.png"
        Image.new("RGB", (10, 10), (n, 0, 0)).save(path)
        case.update(consent=True, visually_redacted=True, reviewed_sha256=verify_png(path))
        case["gold"].update(rows=[[1, 100, 100, True]], subtotal=100, total=100)
    manifest.write_text(json.dumps(slots))
    return tmp_path


@pytest.mark.parametrize("issue", ["consent", "visually_redacted", "duplicate", "changed", "private", "nocontrol"])
def test_manifest_checks(suite, issue):
    manifest = suite / "manifest.json"
    slots = json.loads(manifest.read_bytes())
    if issue == "duplicate":
        (suite / "B.png").write_bytes((suite / "A.png").read_bytes())
        slots["B"]["reviewed_sha256"] = slots["A"]["reviewed_sha256"]
    elif issue == "changed":
        slots["A"]["reviewed_sha256"] = "0" * 64
    elif issue == "nocontrol":
        for case in slots.values():
            case["gold"]["flags"] = ["TOTAL_MISMATCH"]
    else:
        slots["A"][issue] = False
    manifest.write_text(json.dumps(slots))
    with pytest.raises(b.Blocked):
        b.checked(suite)


def test_paired_results_include_failures_and_refuse_stale_data(suite):
    cases, digest = b.checked(suite)
    for mode in ("basic", "advanced"):
        for key, case in cases.items():
            run = b.Run(mode=mode, image_sha256=case.reviewed_sha256, manifest_sha256=digest,
                        elapsed_ms=45, cost_inr=Decimal("0.03"), corrections=0,
                        abstentions=0, failure=None, observed=case.gold.model_copy(deep=True))
            if mode == "basic" and key == "B":
                run.observed = None
                run.failure = "timeout"
                run.cost_inr = None
            if mode == "basic" and key == "C":
                run.observed.flags.append("TOTAL_MISMATCH")
                run.observed.rows.append((None, None, None, False))
            (suite / f"{key}.{mode}.json").write_text(run.model_dump_json())
    result = b.paired(suite, cases, digest)
    assert result["advanced"]["overall"]["cost_inr"] == "0.27"
    basic = result["basic"]["overall"]
    assert basic["cost_inr"] is None
    assert (basic["row_slots"], basic["exact_rows"], basic["exact_totals"]) == (10, 8, 8)
    assert basic["false_flags"] == basic["extra_rows"] == basic["missing_rows"] == 1
    assert result["basic"]["handwritten"]["failures"] == {"timeout": 1}
    with pytest.raises(ValueError):
        b.paired(suite, cases, "0" * 64)


def test_missed_flag_and_same_code_on_wrong_row():
    gold = b.Reading(rows=[(1, 100, 120, True), (1, 50, 50, True)], taxes=[],
                     subtotal=170, total=170, discount=None, flags=["ROW_ARITHMETIC_MISMATCH:1"])
    run = b.Run(mode="advanced", image_sha256="1"*64, manifest_sha256="0"*64,
                elapsed_ms=12, cost_inr=None, corrections=None, abstentions=None, failure=None,
                observed=gold.model_copy(update={"flags": ["ROW_ARITHMETIC_MISMATCH:2"]}))
    report = b.score([(gold, run)])
    assert report["missed_flags"] == report["false_flags"] == 1
    assert report["matched_flags"] == report["corrections_reported"] == 0
