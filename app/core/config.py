from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "StockPilot API"
    database_url: str = "postgresql+psycopg://stockpilot:stockpilot@localhost:5432/stockpilot"
    secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    low_stock_threshold: int = 5

    # Optional: bootstrap the first admin account on startup.
    first_admin_email: str | None = None
    first_admin_password: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
