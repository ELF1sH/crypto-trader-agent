"""Settings from environment variables. See .env.example for what each one means."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(frozen=True)

    database_url: SecretStr
    symbol: str = "BTCUSDT"
    log_level: str = "INFO"

    binance_rest_url: str = "https://fapi.binance.com"
    binance_stream_url: str = "wss://fstream.binance.com"
    binance_archive_url: str = "https://data.binance.vision/data/futures/um"
    fear_greed_url: str = "https://api.alternative.me"

    heartbeat_file: Path = Path("/tmp/engine-heartbeat")  # noqa: S108 - inside the container
    disk_path: Path = Path("/")
    """A folder on the disk whose free space is reported in data health."""


class ApiSettings(Settings):
    admin_api_key: SecretStr = Field(min_length=32)
