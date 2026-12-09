from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator
import secrets


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    db_host:     str = "localhost"
    db_port:     int = Field(default=3306,ge=1,le=65535)
    db_name:     str = "lpg_distribution"   # <- was "booking_restrictions" — fixed
    db_user:     str = "root"
    db_password: str = ""

    secret_key:       str = ""
    qr_validity_days: int = 7
    app_host:         str = "0.0.0.0"
    app_port:         int = 8000
    environment: str = "development"
    cors_origins: list[str] = []
    db_pool_size: int = Field(default=5,ge=1,le=32)
    payment_mode: str = "sandbox"
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    delivery_otp_minutes: int = Field(default=15,ge=1,le=60)
    reset_token_minutes: int = Field(default=20,ge=5,le=60)
    public_base_url: str = "http://127.0.0.1:8000"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    private_upload_dir: str = "private_uploads"
    trust_proxy_headers: bool = False
    trusted_proxy_hosts: str = "127.0.0.1"

    @model_validator(mode="after")
    def validate_environment(self):
        if self.environment == "production" and len(self.secret_key) < 32:
            raise ValueError("Production SECRET_KEY must have at least 32 characters.")
        if not self.secret_key:
            self.secret_key = secrets.token_urlsafe(48)
        if self.payment_mode not in ("sandbox", "razorpay_test"):
            raise ValueError("Only sandbox and razorpay_test payments are supported.")
        if self.razorpay_key_id and not self.razorpay_key_id.startswith("rzp_test_"):
            raise ValueError("Only Razorpay test keys are supported.")
        return self


settings = Settings()
