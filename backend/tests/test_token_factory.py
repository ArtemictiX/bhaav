from __future__ import annotations

import json
import math
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.sarvam import token_factory as tf


def _unit_vec(idx: int, idx2: int | None = None, w2: float = 0.0) -> list[float]:
    v = [0.0] * tf.EMBEDDING_DIM
    v[idx] = 1.0
    if idx2 is not None:
        v[idx2] = w2
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v]


class _FakeStreamCtx:
    def __init__(self, status_code: int, chunks: list[bytes]):
        self.status_code = status_code
        self._chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_bytes(self):
        yield from self._chunks


def test_health_exposes_token_factory_and_content_studio_flags():
    client = TestClient(app)
    health = client.get("/api/health").json()
    assert health["token_factory_available"] is True
    assert health["content_studio_available"] is True
    assert health["content_studio_live"] is False
    assert health["content_studio_dubbing_available"] is False


def test_fixture_compare_suggest_matches_unicode_units_and_sensitive_row_skip():
    client = TestClient(app)
    resp = client.post(
        "/api/compare/suggest-matches",
        json={
            "revision": "rev-42",
            "estimate_rows": [
                {"id": "e1", "description": "Wall putty double coat", "unit": "sq.ft", "quantity": "100"},
                {"id": "e2", "description": "Patient UHID 9981 biopsy", "unit": None, "quantity": None},
                {"id": "e3", "description": "Call 9876543210 for repair"},
                {"id": "e4", "description": "Mr. Rajesh Sharma visit"},
                {"id": "e5", "description": "Paint primer mix", "unit": "किलो"},
            ],
            "final_rows": [
                {"id": "f1", "description": "Wall putty coat finish", "unit": "sq.ft", "quantity": "100"},
                {"id": "f2", "description": "Wall putty coat finish", "unit": "hours", "quantity": "2"},
                {"id": "f3", "description": "Paint primer mix", "unit": "लीटर"},
            ],
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["revision"] == "rev-42"
    assert body["source"] == "fixture"
    assert set(body["skipped_row_ids"]) == {"e2", "e3", "e4"}
    # e1 matches f1 (f2 rejected for unit/qty); e5 must NOT match f3 (Devanagari किलो vs लीटर conflict!)
    assert len(body["matches"]) == 1
    assert body["matches"][0]["estimate_row_id"] == "e1"
    assert body["matches"][0]["final_row_id"] == "f1"
    assert "not proof" in body["note"].lower()


def test_rejects_duplicate_ids_and_extra_fields_with_no_store():
    client = TestClient(app)
    dup = client.post(
        "/api/compare/suggest-matches",
        json={
            "revision": "r1",
            "estimate_rows": [{"id": "e1", "description": "Oil"}, {"id": "e1", "description": "Filter"}],
            "final_rows": [{"id": "f1", "description": "Oil"}],
        },
    )
    assert dup.status_code == 422
    assert dup.headers.get("cache-control") == "no-store"

    extra = client.post(
        "/api/compare/suggest-matches",
        json={
            "revision": "r1",
            "estimate_rows": [{"id": "e1", "description": "Oil", "amount": "500"}],
            "final_rows": [{"id": "f1", "description": "Oil"}],
        },
    )
    assert extra.status_code == 422


def test_bidirectional_tie_never_returns_ambiguous_then_clear():
    from app.schemas import MatchRowInput

    est = [
        MatchRowInput(id="e1", description="A"),
        MatchRowInput(id="e2", description="B"),
    ]
    fin = [MatchRowInput(id="f1", description="X")]
    # Two estimate rows competing for one final row at 0.93 vs 0.92 (diff 0.01 < 0.05)
    matches = tf._pair_candidates(est, fin, [[0.93], [0.92]], 0.62)
    assert not any(not m.ambiguous for m in matches)
    assert len(matches) == 1 and matches[0].ambiguous is True
    fin.append(MatchRowInput(id="f2", description="Y"))
    matches = tf._pair_candidates(est, fin, [[0.98, 0.20], [0.96, 0.80]], 0.62)
    assert [(m.final_row_id, m.ambiguous) for m in matches] == [("f1", True)]


def test_live_embeddinggemma2_prefix_bilingual_matching_and_ambiguity(monkeypatch):
    captured: dict = {}

    def _fake_stream(self, method, url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        vecs = [
            _unit_vec(0),                 # e1: मज़दूरी
            _unit_vec(1),                 # e2: Putty work
            _unit_vec(0, 2, 0.2),         # f1: Fitting & labour (~0.98 cosine with e1)
            _unit_vec(1, 3, 0.3),         # f2: Wall putty A (~0.957 with e2)
            _unit_vec(1, 4, 0.31),        # f3: Wall putty B (~0.955 with e2 -> tie < 0.05 margin!)
        ]
        payload = {"data": [{"index": i, "embedding": v} for i, v in enumerate(vecs)], "usage": {"prompt_tokens": 42}}
        return _FakeStreamCtx(200, [json_bytes := __import__("json").dumps(payload).encode("utf-8")])

    from app import ratelimit

    live_cfg = SimpleNamespace(
        bhaav_mode="live",
        key_configured=True,
        sarvam_api_key="test-key",
        max_daily_provider_calls=10,
        max_daily_spend_paise=10_000,
        provider_call_ledger=None,
    )
    monkeypatch.setattr(httpx.Client, "stream", _fake_stream)
    monkeypatch.setattr(tf, "get_settings", lambda: live_cfg)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: live_cfg)

    from app.schemas import CompareMatchRequest

    req = CompareMatchRequest.model_validate({
        "revision": "rev-bilingual",
        "estimate_rows": [
            {"id": "e1", "description": "मज़दूरी"},
            {"id": "e2", "description": "Putty work"},
        ],
        "final_rows": [
            {"id": "f1", "description": "Fitting and labour"},
            {"id": "f2", "description": "Wall putty coat A"},
            {"id": "f3", "description": "Wall putty coat B"},
        ],
    })
    with ratelimit._http_budget_context():
        res = tf.suggest_compare_matches(req)
    assert captured["url"] == tf.EMBEDDINGS_URL
    assert 0 < captured["timeout"] <= 20.0
    assert tf._get_embeddings_client() is tf._get_embeddings_client()
    assert captured["json"]["model"] == "embeddinggemma-2"
    assert all(x.startswith("task: sentence similarity | query: ") for x in captured["json"]["input"])
    assert res.source == "live"
    assert res.revision == "rev-bilingual"
    by_est = {m.estimate_row_id: m for m in res.matches}
    assert by_est["e1"].final_row_id == "f1" and not by_est["e1"].ambiguous
    assert by_est["e2"].ambiguous is True
    assert len(by_est["e2"].alternatives) >= 1


@pytest.mark.parametrize(
    "status_code,chunks",
    [
        (302, [b"{}"]),  # non-2xx redirect rejected
        (200, [b"x" * (tf.MAX_EMBEDDINGS_RESPONSE_BYTES + 10)]),  # oversized stream rejected
        (200, [json.dumps({"data": []}).encode()]),  # incomplete
        (200, [json.dumps({"data": [{"index": 0, "embedding": [0.0] * tf.EMBEDDING_DIM}, {"index": 1, "embedding": _unit_vec(0)}]}).encode()]),
        (200, [json.dumps({"data": [{"index": 0, "embedding": [1e300] * tf.EMBEDDING_DIM}, {"index": 1, "embedding": _unit_vec(0)}]}).encode()]),  # 1e300 norm overflow rejected
        (200, [json.dumps({"data": [{"index": 0, "embedding": [1.0] * 10}, {"index": 1, "embedding": [1.0] * 10}]}).encode()]),
        (200, [json.dumps({"data": [{"index": 0, "embedding": _unit_vec(0)}, {"index": 0, "embedding": _unit_vec(1)}]}).encode()]),
    ],
)
def test_malformed_redirect_overflow_and_oversize_embeddings_abstain(monkeypatch, status_code, chunks):
    monkeypatch.setattr(
        httpx.Client,
        "stream",
        lambda self, method, url, headers=None, json=None, timeout=None: _FakeStreamCtx(status_code, chunks),
    )
    monkeypatch.setattr(
        tf,
        "get_settings",
        lambda: SimpleNamespace(
            bhaav_mode="live",
            key_configured=True,
            sarvam_api_key="test-key",
            max_daily_provider_calls=10,
            provider_call_ledger=None,
        ),
    )
    from app.schemas import CompareMatchRequest

    req = CompareMatchRequest.model_validate({
        "revision": "rev-bad",
        "estimate_rows": [{"id": "e1", "description": "Engine oil"}],
        "final_rows": [{"id": "f1", "description": "Engine oil"}],
    })
    res = tf.suggest_compare_matches(req)
    assert res.source == "abstain"
    assert res.matches == []


def test_embeddings_429_abstains_and_503_reraises(monkeypatch):
    monkeypatch.setattr(
        tf,
        "get_settings",
        lambda: SimpleNamespace(
            bhaav_mode="live",
            key_configured=True,
            sarvam_api_key="test-key",
        ),
    )
    from app.schemas import CompareMatchRequest

    req = CompareMatchRequest.model_validate({
        "revision": "rev-err",
        "estimate_rows": [{"id": "e1", "description": "Engine oil"}],
        "final_rows": [{"id": "f1", "description": "Engine oil"}],
    })

    monkeypatch.setattr(tf, "_call_embeddings", Mock(side_effect=HTTPException(429, "limit")))
    res = tf.suggest_compare_matches(req)
    assert res.source == "abstain" and res.matches == []

    monkeypatch.setattr(tf, "_call_embeddings", Mock(side_effect=HTTPException(503, "ledger down")))
    with pytest.raises(HTTPException) as exc:
        tf.suggest_compare_matches(req)
    assert exc.value.status_code == 503
