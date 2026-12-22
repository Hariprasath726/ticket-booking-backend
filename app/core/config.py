from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://tickets:tickets@localhost:5432/tickets"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    jwt_secret: str = Field(min_length=32)
    jwt_issuer: str = "ticket-booking"
    access_token_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_days: int = Field(default=7, ge=1, le=30)
    seat_hold_seconds: int = Field(default=420, ge=300, le=600)
    max_seats_per_booking: int = Field(default=6, ge=1, le=20)
    login_rate_limit: int = Field(default=10, ge=1)
    booking_rate_limit: int = Field(default=15, ge=1)
    rate_window_seconds: int = Field(default=60, ge=1)
    cache_ttl_seconds: int = Field(default=30, ge=1, le=300)
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_starttls: bool = False
    smtp_username: str = ""
    smtp_password: str = ""
    email_from: str = "tickets@example.test"

    @model_validator(mode="after")
    def validate_production(self) -> "Settings":
        if self.app_env == "production" and self.jwt_secret.startswith("replace-"):
            raise ValueError("Set a generated JWT_SECRET before production deployment")
        if self.razorpay_key_id and not self.razorpay_key_id.startswith("rzp_test_"):
            raise ValueError("This portfolio project accepts Razorpay TEST keys only")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
