import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
FIX = ROOT / "tests" / "fixtures"


def _live_guard(request):
    """Hard guard: tests may never send POST/PUT/PATCH/DELETE to the live CRM host."""
    if request.url.host == "analyst-assessment-production.up.railway.app" and request.method != "GET":
        raise AssertionError(f"Blocked live write in tests: {request.method} {request.url}")


import httpx  # noqa: E402

_orig_send = httpx.Client.send


def _guarded_send(self, request, *a, **kw):
    _live_guard(request)
    return _orig_send(self, request, *a, **kw)


httpx.Client.send = _guarded_send


from bellhaven_sync.config import Settings  # noqa: E402
from bellhaven_sync.models import CRMAccount  # noqa: E402
from bellhaven_sync.scraper import FixtureFetcher, scrape_locations  # noqa: E402

PARENT = "0015QAPLGS3FVYEEEM"


def make_settings(tmp_path, mode="dry_run") -> Settings:
    return Settings(
        crm_base_url="https://mock-crm.test/api/v1",
        crm_api_token="test-token",
        website_url="https://mock-site.test",
        bellhaven_parent_id=PARENT,
        sync_mode=mode,
        db_path=str(tmp_path / "test.db"),
        host="127.0.0.1",
        port=8000,
    )


@pytest.fixture
def locations():
    return scrape_locations(FixtureFetcher(FIX / "site_pages"), "https://mock-site.test")


@pytest.fixture
def accounts():
    return [CRMAccount.model_validate(a) for a in json.loads((FIX / "crm_accounts.json").read_text())]


@pytest.fixture
def classification():
    return json.loads((FIX / "classification.json").read_text())
