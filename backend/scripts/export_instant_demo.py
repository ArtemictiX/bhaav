"""Rebuild only public synthetic examples with the production arithmetic engine."""
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient


def main():
    os.environ.update(BHAAV_MODE="fixture", SARVAM_API_KEY="", SARVAM_VOICE_AGENT_API_KEY="",
                      MAX_DAILY_PROVIDER_CALLS="0", MAX_DAILY_SPEND_PAISE="0")
    from app.main import app

    root = Path(__file__).resolve().parents[1]
    out = root.parent / "frontend/public/examples"
    out.mkdir(parents=True, exist_ok=True)

    def save(name, payload):
        dest = root.parent / "frontend/src/examples" if name in {"garage.json", "pairs.json"} else out
        dest.mkdir(parents=True, exist_ok=True)
        (dest / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with TestClient(app) as client:
        def post(url, **params):
            response = client.post("/api/" + url, **params)
            response.raise_for_status()
            return response.json()

        health = client.get("/api/health").json()
        assert health["mode"] == "fixture" and not health["key_configured"]
        garage = post("analyze", data={"sample_id": "synthetic_garage", "lang": "hi-IN"})
        assert garage["sample_id"] == "synthetic_garage"
        garage["telemetry"] = []
        garage["preflight"]["raw"] = {}
        save("garage.json", garage)
        sample = root / "fixtures/samples/synthetic_garage"
        (out / "garage.png").write_bytes((sample / "image.png").read_bytes())
        for locale in json.loads((sample / "verdicts/manifest.json").read_text(encoding="utf-8")):
            if locale == "_meta":
                continue
            verdict = post("verdict/speak?sample_only=true", json={"quote": garage["quote"], "lang": locale})
            assert verdict["source"] == "recorded_sample" and verdict["lang"] == locale
            verdict["telemetry"] = []
            save(locale + ".json", verdict)

        pairs = []
        for pair in client.get("/api/compare-samples").json():
            if pair["id"] not in {"garage_vs_final", "service_visit"}:
                continue
            args = {k: pair[k] for k in ("estimate", "final_bill")}
            if pair["id"] == "service_visit":
                args["extra_limit"] = "0"
            pairs.append(dict(sample=pair, result=post("compare", json=args)))
        assert len(pairs) == 2
        save("pairs.json", pairs)


if __name__ == "__main__":
    main()
