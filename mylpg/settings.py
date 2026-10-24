from pathlib import Path
from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MYLPG_", env_file=".env", extra="ignore")
    data_dir: Path = Path("./data")
    base_url: str = "https://www.mylpg.eu"
    country_path: str = "/stations/germany"
    expected_regions: int = Field(16, ge=1, le=100)
    timeout_seconds: float = Field(35, gt=0, le=120)
    request_delay_seconds: float = Field(1, ge=0, le=60)
    retries: int = Field(3, ge=1, le=5)
    http_client: Literal["httpx", "curl"] = "httpx"
    user_agent: str = "mylpg-safrano9999/1.0 (personal LPG station search)"
    litellm_url: str = "http://litellm-database:4000"
    litellm_bearer: str = ""
    google_server_id: str = ""
    waze_server_id: str = ""
    webui_enabled: bool = True


settings = Settings()
