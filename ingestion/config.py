"""Runtime settings, read from environment variables (and a local .env file if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(REPO_ROOT / ".env", override=False)


def _path(env: str, default: str) -> Path:
    value = Path(os.environ.get(env, default))
    return value if value.is_absolute() else REPO_ROOT / value


@dataclass(frozen=True)
class Settings:
    api_key: str
    data_dir: Path
    duckdb_path: Path

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"


def get_settings() -> Settings:
    return Settings(
        api_key=os.environ.get("DATA_GOV_IN_API_KEY", ""),
        data_dir=_path("MANDI_DATA_DIR", "data"),
        duckdb_path=_path("MANDI_DUCKDB_PATH", "data/warehouse/mandi.duckdb"),
    )
