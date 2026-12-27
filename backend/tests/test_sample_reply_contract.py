"""Catch drift between bundled reply references and the fixture audit pipeline."""
import json
from pathlib import Path

from app.config import get_settings
from app.main import _run_audit_pipeline
from app.schemas import Quote


def test_regional_reference_matches_fixture_composers(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "fixture")
    source = Path(__file__).resolve().parents[2] / "frontend/src/components/sampleReply.ts"
    text = source.read_text(encoding="utf-8").split("const otherSamples: Record<string, Sample> = ", 1)[1]
    samples, _ = json.JSONDecoder().raw_decode(text)
    assert len(samples) == 5
    for name, expected in samples.items():
        q = Quote.model_validate_json((settings.samples_dir / name / "extract.json").read_bytes())
        for lang in ("en-IN", "hi-IN"):
            c = _run_audit_pipeline(q, lang=lang, sample_id=name).whatsapp_composer
            assert c.opener.en == expected["opener"]
            assert (c.closer.en if c.closer else None) == expected["closer"]
            assert [(p.id, p.en) for p in c.points] == [(p[0], p[1]) for p in expected["points"]]
