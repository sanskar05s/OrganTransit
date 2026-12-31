from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    supabase_url: str
    supabase_service_role_key: str
    gemini_api_key: str
    gemini_model: str = "gemini-3.8-flash"
    ors_api_key: str | None = None
    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    env: str = "dev"
    run_poller_in_api: bool = False
    blynk_backend_profile: str = "bench"
    blynk_upload_interval_s: int = 5
    blynk_poll_interval_s: int = 5
    vitals_interval_s: int = Field(default=2, ge=1)
    hospital_name: str | None = None
    hospital_lat: float | None = Field(default=None, ge=-90, le=90)
    hospital_lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("supabase_url")
    @classmethod
    def valid_supabase_url(cls, value):
        if not value.startswith(("http://", "https://")):
            raise ValueError("SUPABASE_URL must start with http:// or https://")
        return value.rstrip("/")

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, value):
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def validate_environment(self):
        if self.env not in {"dev", "prod"}:
            raise ValueError("ENV must be dev or prod")
        if self.env == "prod" and any(origin == "*" or not origin.startswith("https://") for origin in self.allowed_origins):
            raise ValueError("prod ALLOWED_ORIGINS must contain only explicit https:// origins")
        if self.blynk_upload_interval_s < 1 or self.blynk_poll_interval_s < self.blynk_upload_interval_s:
            raise ValueError("BLYNK_POLL_INTERVAL_S must be at least BLYNK_UPLOAD_INTERVAL_S")
        if (self.hospital_lat is None) != (self.hospital_lng is None):
            raise ValueError("HOSPITAL_LAT and HOSPITAL_LNG must be set together")
        return self


settings = Settings()
