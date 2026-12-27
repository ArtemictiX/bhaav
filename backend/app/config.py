from functools import lru_cache
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    sarvam_api_key: str | None = None
    sarvam_voice_agent_api_key: SecretStr | None = None
    sarvam_voice_agent_org_id: str = ""
    sarvam_voice_agent_workspace_id: str = ""
    sarvam_voice_agent_app_id: str = ""
    samvaad_enabled: bool = False
    samvaad_session_limit: int = 0
    samvaad_ledger: Path | None = None
    content_studio_enabled: bool = False
    bhaav_mode: Literal["fixture", "live"] = "fixture"

    prism_model: str = "sarvam-prism"
    clef_model: str = "clef"
    llm_model: str = "sarvam-105b"
    translate_model: str = "mayura:v1"
    extract_mode: Literal["basic", "advanced"] = "basic"

    flag_threshold: float = 0.70
    evaluable_threshold: float = 0.60

    max_uploads_per_ip_per_day: int = 10
    max_daily_live_requests: int = 200
    max_daily_provider_calls: int = 400
    max_daily_spend_paise: int | None = None
    provider_call_ledger: Path | None = None
    spend_store_url: str | None = None
    spend_store_token: SecretStr | None = None
    max_lifetime_spend_paise: int | None = None
    max_daily_extract_requests: int = 60
    max_daily_llm_requests: int = 120
    max_daily_tts_requests: int = 80
    max_daily_stt_requests: int = 60
    max_daily_translate_requests: int = 120
    max_daily_embeddings_requests: int = 80
    max_concurrent_live_per_ip: int = 2
    max_upload_mb: int = 8
    max_audio_mb: int = 2

    # Deployment & reverse-proxy configuration (comma-separated)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    trusted_proxy_ips: str = ""
    require_https_origins: bool = False

    @model_validator(mode="after")
    def validate_hosted_origins(self) -> "Settings":
        if self.bhaav_mode == "live" and os.getenv("RENDER") == "true":
            if not self.require_https_origins or not self.spend_store_url or self.provider_call_ledger is not None:
                raise ValueError("Render live mode requires HTTPS origins and an external spending ledger.")
        if not self.require_https_origins:
            return self
        if not self.cors_origins_list:
            raise ValueError("Configure CORS_ORIGINS for the hosted frontend")
        for origin in self.cors_origins_list:
            parts = urlsplit(origin)
            if (not parts.hostname or parts.scheme != "https" or parts.username is not None
                    or parts.hostname in {"localhost", "127.0.0.1", "::1"}
                    or "*" in origin or any(ch.isspace() for ch in origin)
                    or origin != f"https://{parts.netloc}" or parts.port == 0
                    or parts.netloc.endswith(":") or "\\" in parts.netloc):
                raise ValueError("CORS_ORIGINS requires explicit HTTPS origins without paths")
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def trusted_proxy_set(self) -> set[str]:
        return {ip.strip() for ip in self.trusted_proxy_ips.split(",") if ip.strip()}

    @property
    def key_configured(self) -> bool:
        if not self.sarvam_api_key:
            return False
        stripped = self.sarvam_api_key.strip()
        return bool(stripped) and stripped != "your_sarvam_api_key_here"

    @property
    def samples_dir(self) -> Path:
        return BACKEND_DIR / "fixtures" / "samples"

    @property
    def cache_dir(self) -> Path:
        return BACKEND_DIR / ".cache"

    @property
    def raw_fixtures_dir(self) -> Path:
        return BACKEND_DIR / "fixtures" / "raw"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
