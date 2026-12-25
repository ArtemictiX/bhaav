from __future__ import annotations

import pytest

from app.config import get_settings
from app.ratelimit import reset_rate_limits


@pytest.fixture(autouse=True)
def _force_offline_fixture_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee unit tests NEVER hit live paid Sarvam APIs even when backend/.env has a live key."""
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "fixture")
    monkeypatch.setattr(settings, "sarvam_api_key", None)
    reset_rate_limits()
