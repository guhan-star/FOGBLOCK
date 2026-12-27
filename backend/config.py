"""Configuration settings for the FOGBLOCK backend and dashboard.

All sensitive values (such as optional API tokens) are read from environment
variables and never hardcoded in source files.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


class Config:
    """Central runtime configuration loaded from environment variables."""

    # Network settings
    HOST: str = os.environ.get("FOGBLOCK_HOST", "0.0.0.0")
    PORT: int = _env_int("FOGBLOCK_PORT", 5000)
    LAN_IP: str = os.environ.get("FOGBLOCK_LAN_IP", "192.168.1.3")
    API_BASE_URL: str = os.environ.get("FOGBLOCK_API_URL", f"http://127.0.0.1:{PORT}")

    # SQLite database path
    DB_PATH: Path = Path(os.environ.get("FOGBLOCK_DB_PATH", str(DATA_DIR / "fogblock.db")))

    # Optional API token for authenticating ESP32 / client requests
    # Leave unset in local prototype mode, or set FOGBLOCK_API_TOKEN in the environment.
    API_TOKEN: str = os.environ.get("FOGBLOCK_API_TOKEN", "").strip()

    # Live data staleness and dashboard refresh
    STALE_SECONDS: float = _env_float("FOGBLOCK_STALE_SECONDS", 15.0)
    DASHBOARD_REFRESH_SECONDS: int = _env_int("FOGBLOCK_REFRESH_SECONDS", 3)

    # Road block geometry standard
    BLOCK_LENGTH_METERS: float = _env_float("FOGBLOCK_BLOCK_LENGTH_M", 50.0)

    # Safety & environmental alert thresholds
    OBSTACLE_WARNING_CM: float = _env_float("FOGBLOCK_OBSTACLE_WARNING_CM", 100.0)
    OBSTACLE_CRITICAL_CM: float = _env_float("FOGBLOCK_OBSTACLE_CRITICAL_CM", 40.0)
    TILT_WARNING_DEG: float = _env_float("FOGBLOCK_TILT_WARNING_DEG", 15.0)
    TEMP_HIGH_C: float = _env_float("FOGBLOCK_TEMP_HIGH_C", 45.0)
    TEMP_LOW_C: float = _env_float("FOGBLOCK_TEMP_LOW_C", 5.0)
    HUMIDITY_HIGH_PERCENT: float = _env_float("FOGBLOCK_HUMIDITY_HIGH_PERCENT", 85.0)
