"""Application configuration loaded from environment variables and config.yaml."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = BACKEND_DIR / "config.yaml"


class RoverConfig(BaseModel):
    host: str = "127.0.0.1"
    ws_port: int = 8080
    stream_port: int = 8081
    heartbeat_interval_ms: int = 200


class DatabaseConfig(BaseModel):
    telemetry_sample_hz: int = 4
    batch_flush_interval_s: float = 1.0


class VisionConfig(BaseModel):
    yolo_weights: str = "../ml/weights/yolov8n.pt"
    confidence_threshold: float = 0.45
    imgsz: int = 320
    device: str = "auto"


class NavigationConfig(BaseModel):
    loop_hz: int = 20
    safe_stop_cm: float = 20.0
    caution_cm: float = 40.0
    default_cruise_speed: int = 60


class RecorderConfig(BaseModel):
    output_dir: str = "../ml/datasets"
    sample_hz: int = 10


class AppSettings(BaseSettings):
    """Top-level backend settings combining .env overrides and config.yaml defaults."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/mars_rover",
        alias="DATABASE_URL",
    )
    rover_host: str | None = Field(default=None, alias="ROVER_HOST")
    rover_ws_port: int | None = Field(default=None, alias="ROVER_WS_PORT")
    rover_stream_port: int | None = Field(default=None, alias="ROVER_STREAM_PORT")

    rover: RoverConfig = Field(default_factory=RoverConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    navigation: NavigationConfig = Field(default_factory=NavigationConfig)
    recorder: RecorderConfig = Field(default_factory=RecorderConfig)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Load and cache application settings from config.yaml and environment variables."""
    yaml_data = _load_yaml(DEFAULT_CONFIG_PATH)
    settings = AppSettings(**yaml_data)
    if settings.rover_host is not None:
        settings.rover.host = settings.rover_host
    if settings.rover_ws_port is not None:
        settings.rover.ws_port = settings.rover_ws_port
    if settings.rover_stream_port is not None:
        settings.rover.stream_port = settings.rover_stream_port
    return settings
