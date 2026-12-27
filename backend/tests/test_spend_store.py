from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app import ratelimit, spend_store
from app.config import get_settings


@pytest.fixture
def store(monkeypatch):
    settings = get_settings()
    for name, value in dict(
        bhaav_mode="live", require_https_origins=True, provider_call_ledger=None,
        spend_store_url="https://testing.upstash.io", spend_store_token=SecretStr("test-only"),
        max_daily_provider_calls=3, max_daily_spend_paise=500, max_lifetime_spend_paise=700,
    ).items():
        monkeypatch.setattr(settings, name, value)
    post = Mock()
    monkeypatch.setattr(httpx, "post", post)
    return settings, post


def attempt():
    with ratelimit._http_budget_context():
        return ratelimit.provider_timeout(5, operation="extract", mode="basic", pages=2)


@pytest.mark.parametrize("field,value", [
    ("spend_store_url", "https://testing.upstash.io@other.example"),
    ("spend_store_url", "https://testing.upstash.io/token"),
    ("spend_store_url", "http://testing.upstash.io"),
    ("spend_store_token", None), ("max_lifetime_spend_paise", None),
    ("max_daily_spend_paise", 0), ("max_daily_provider_calls", 0),
    ("provider_call_ledger", "other"),
])
def test_partial_or_ambiguous_configuration_blocks_before_network(store, field, value):
    settings, post = store
    setattr(settings, field, value)
    with pytest.raises(HTTPException) as failure:
        ratelimit.validate_public_budget()
    assert failure.value.status_code == 503
    post.assert_not_called()


@pytest.mark.parametrize("payload", [None, [], {}, {"result": True}, {"result": -1},
                                    {"result": "1"}, {"result": 1, "error": "invalid"}])
def test_missing_or_uncertain_reservation_blocks(store, payload):
    _, post = store
    post.return_value.json.return_value = payload
    with pytest.raises(HTTPException) as failure:
        attempt()
    assert failure.value.status_code == 503
    assert post.call_count == 1


def test_no_retry_or_secret_on_timeout(store):
    _, post = store
    post.side_effect = httpx.ReadTimeout("test-only")
    with pytest.raises(HTTPException) as failure:
        attempt()
    assert failure.value.status_code == 503
    assert "test-only" not in str(failure.value)
    assert post.call_count == 1


def test_remote_denial_survives_local_reset_and_polling_is_free(store):
    _, post = store
    post.return_value.json.side_effect = [{"result": 1}, {"result": 0}]
    assert attempt() > 0
    args = post.call_args.kwargs
    assert args["follow_redirects"] is False
    assert args["json"][:4] == ["EVAL", spend_store.SCRIPT, "1", spend_store.KEY]
    assert args["json"][5:] == ["200", "3", "500", "700"]
    ratelimit.reset_rate_limits()
    with pytest.raises(HTTPException) as failure:
        attempt()
    assert failure.value.status_code == 429
    assert ratelimit.provider_timeout(5, submission=False) == 5
    assert post.call_count == 2
