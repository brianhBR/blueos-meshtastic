"""Runtime settings for the mesh extension."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MESH_")

    host: str = "0.0.0.0"
    port: int = 8096
    data_dir: Path = Path("/data")
    blueos_address: str = "http://host.docker.internal"
    wifi_port: int = 9000
    serial_port: str = "/dev/ttyAMA0"
    ble_pin: str = "123456"
    long_name_limit: int = 25
    short_name_limit: int = 4


settings = Settings()
