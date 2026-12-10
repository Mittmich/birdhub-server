from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    app_name: str = "Birdhub"
    database_url: str = "sqlite:///./sql_app.db"
    model_config = SettingsConfigDict(env_file=".env")
    upload_folder: str = "uploads"
    # Users and passwords for the pages, the API and pigeonator (htpasswd format).
    htpasswd_file: str = "nginx/.htpasswd"
    # Key that signs session cookies. Left empty, a random key is made and kept
    # in session_secret_file.
    session_secret: str = ""
    session_secret_file: str = "session_secret"


@lru_cache
def get_settings():
    return Settings()


def get_settings_test(upload_folder=None, htpasswd_file="missing.htpasswd"):
    extra = {"upload_folder": upload_folder} if upload_folder is not None else {}
    return Settings(
        app_name="Birdhub (test)",
        database_url="sqlite://",
        htpasswd_file=htpasswd_file,
        session_secret="test-secret",
        **extra,
    )
