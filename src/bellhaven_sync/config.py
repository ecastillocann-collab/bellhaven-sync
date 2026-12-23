"""Runtime configuration. Defaults keep the app read-only (SYNC_MODE=dry_run)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SITE = "https://analyst-assessment-production.up.railway.app"
DEFAULT_CRM = DEFAULT_SITE + "/api/v1"
DEFAULT_PARENT = "0015QAPLGS3FVYEEEM"


def _first(*names: str, default: str = "") -> str:
    """First non-empty env var among names (supports the assessment's BELLHAVEN_* names)."""
    for n in names:
        v = os.getenv(n)
        if v:
            return v.strip()
    return default


@dataclass(frozen=True)
class Settings:
    crm_base_url: str
    crm_api_token: str
    website_url: str
    bellhaven_parent_id: str
    sync_mode: str
    db_path: str
    host: str
    port: int

    @property
    def dry_run(self) -> bool:
        return self.sync_mode != "live"


def load_settings(env_file: str | os.PathLike | None = None) -> Settings:
    load_dotenv(env_file or REPO_ROOT / ".env", override=False)
    mode = _first("SYNC_MODE", default="dry_run").lower().replace("-", "_")
    if mode not in ("dry_run", "live"):
        mode = "dry_run"
    db_path = _first("DB_PATH", default=str(REPO_ROOT / "data" / "bellhaven_sync.db"))
    if not Path(db_path).is_absolute():
        db_path = str(REPO_ROOT / db_path)
    return Settings(
        crm_base_url=_first("CRM_BASE_URL", "BELLHAVEN_API_BASE", default=DEFAULT_CRM).rstrip("/"),
        crm_api_token=_first("CRM_API_TOKEN", "BELLHAVEN_API_TOKEN"),
        website_url=_first("BELLHAVEN_WEBSITE_URL", "BELLHAVEN_WEBSITE", default=DEFAULT_SITE).rstrip("/"),
        bellhaven_parent_id=_first("BELLHAVEN_PARENT_ID", default=DEFAULT_PARENT),
        sync_mode=mode,
        db_path=db_path,
        host=_first("HOST", default="127.0.0.1"),
        port=int(_first("PORT", default="8000")),
    )
