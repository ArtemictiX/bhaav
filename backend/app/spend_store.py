"""One atomic reservation per public HTTP submission. No document or client data."""
from datetime import datetime, timezone
import re

import httpx
from fastapi import HTTPException

from app.config import Settings

KEY = "bhaav:provider:v1"
# Initialise once with SET ... NX outside the application. Never recreate a lost
# ledger on the first request after a restart, eviction or credential change.
SCRIPT = """
local state = redis.call('GET', KEYS[1])
if not state then return -1 end
local day,calls,spent,total = string.match(state, '^(%d%d%d%d%d%d%d%d):(%d+):(%d+):(%d+)$')
if not day or day > ARGV[1] then return -1 end
calls,spent,total = tonumber(calls),tonumber(spent),tonumber(total)
if spent > total then return -1 end
if day < ARGV[1] then calls,spent = 0,0 end
local price = tonumber(ARGV[2])
if calls >= tonumber(ARGV[3]) or spent+price > tonumber(ARGV[4])
   or total+price > tonumber(ARGV[5]) then return 0 end
redis.call('SET', KEYS[1], table.concat({ARGV[1],calls+1,spent+price,total+price}, ':'))
return 1
"""


def configured(settings: Settings) -> bool:
    if not any(getattr(settings, field, None) is not None for field in
               ("spend_store_url", "spend_store_token", "max_lifetime_spend_paise")):
        return False
    limits = (settings.max_daily_provider_calls, settings.max_daily_spend_paise,
              settings.max_lifetime_spend_paise)
    if (settings.provider_call_ledger is not None
            or not re.fullmatch(r"https://[a-z0-9-]+\.upstash\.io/?", settings.spend_store_url or "")
            or not settings.spend_store_token
            or not settings.spend_store_token.get_secret_value().strip()
            or any(type(n) is not int or not 0 < n <= 10**10 for n in limits)):
        raise HTTPException(503, "External provider budget configuration is incomplete.")
    return True


def reserve(settings: Settings, paise: int) -> None:
    if not configured(settings) or type(paise) is not int or paise < 0:
        raise HTTPException(503, "Invalid provider reservation.")
    command = ["EVAL", SCRIPT, "1", KEY, datetime.now(timezone.utc).strftime("%Y%m%d"),
               str(paise), str(settings.max_daily_provider_calls),
               str(settings.max_daily_spend_paise), str(settings.max_lifetime_spend_paise)]
    try:
        response = httpx.post(
            settings.spend_store_url, json=command, timeout=2.0, follow_redirects=False,
            headers={"Authorization": "Bearer " + settings.spend_store_token.get_secret_value()},
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "Provider allowance storage unavailable.") from None
    if isinstance(body, dict) and "error" not in body and type(body.get("result")) is int:
        if body["result"] == 1:
            return
        if body["result"] == 0:
            raise HTTPException(429, "Provider allowance reached.")
    raise HTTPException(503, "Provider allowance could not be verified.")
