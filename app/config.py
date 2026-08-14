from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration, loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""

    database_url: str = "sqlite+pysqlite:///./local.db"
    supabase_url: str = ""
    supabase_service_key: str = ""

    renewal_window_days: int = 30
    public_base_url: str = ""
    import_api_key: str = ""
    dashboard_password: str = ""

    # Log outbound texts instead of sending them. For rehearsing the missed-call
    # flow without a Twilio account, spending money, or texting a real person.
    sms_dry_run: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
