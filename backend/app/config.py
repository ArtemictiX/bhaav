from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    sarvam_api_key: str | None = None
    bhaav_mode: Literal["fixture", "live"] = "fixture"

    prism_model: str = "sarvam-prism"
    clef_model: str = "clef"
    llm_model: str = "sarvam-105b"
    extract_mode: Literal["basic", "advanced"] = "basic"

    flag_threshold: float = 0.70
    evaluable_threshold: float = 0.60

    max_uploads_per_ip_per_day: int = 10
    max_daily_live_requests: int = 200
    max_daily_extract_requests: int = 60
    max_daily_llm_requests: int = 120
    max_daily_tts_requests: int = 80
    max_daily_stt_requests: int = 60
    max_concurrent_live_per_ip: int = 2
    max_upload_mb: int = 8
    max_audio_mb: int = 2

    # Deployment & reverse-proxy configuration (comma-separated)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    trusted_proxy_ips: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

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
