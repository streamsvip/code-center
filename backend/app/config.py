from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite:///./codecenter.db"
    secret_key: str = "cambia-esta-clave-larga-y-aleatoria"
    base_url: str = "http://localhost:8000"
    google_client_id: str = ""
    google_client_secret: str = ""
    admin_email: str = "admin@codecenter.local"
    admin_password: str = "Admin12345!"
    poll_seconds: int = 5
    poll_max_seconds: int = 120
    rate_limit_per_minute: int = 60

    @field_validator("database_url")
    @classmethod
    def _fix_pg(cls, v: str) -> str:
        # Algunos hostings entregan postgres://; SQLAlchemy necesita postgresql://
        return "postgresql://" + v[len("postgres://"):] if v.startswith("postgres://") else v


settings = Settings()
