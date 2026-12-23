"""CRM API client.

Reads (GET) are always allowed. Writes (POST/PATCH) are refused unless the client was
constructed with dry_run=False, which only happens when SYNC_MODE=live. In dry-run mode a
write returns a simulated response and no HTTP request is sent.
"""
from __future__ import annotations

from typing import Any

import httpx

from .models import CRMAccount

PAGE_SIZE = 200
MAX_PAGES = 100


class CRMError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, body: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class WriteBlocked(RuntimeError):
    pass


class CRMClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        dry_run: bool = True,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30,
    ):
        self.base_url = base_url.rstrip("/")
        self.dry_run = dry_run
        headers = {"Accept": "application/json", "User-Agent": "bellhaven-sync/1.0"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(base_url=self.base_url, headers=headers, timeout=timeout, transport=transport)
        self.write_attempts: list[tuple[str, str]] = []

    def close(self) -> None:
        self.http.close()

    # ---------- reads ----------
    def _get(self, path: str, params: dict | None = None) -> Any:
        r = self.http.get(path, params=params)
        if r.status_code >= 400:
            raise CRMError(f"GET {path} failed: HTTP {r.status_code}", r.status_code, _body(r))
        return r.json()

    def list_accounts(self, **filters: Any) -> list[CRMAccount]:
        out: list[CRMAccount] = []
        page = 1
        while page <= MAX_PAGES:
            data = self._get("/accounts", params={**filters, "page": page, "page_size": PAGE_SIZE})
            rows = data.get("data", []) if isinstance(data, dict) else data
            out.extend(CRMAccount.model_validate(x) for x in rows)
            total = data.get("total", len(out)) if isinstance(data, dict) else len(out)
            if not rows or len(out) >= total:
                break
            page += 1
        return out

    def get_account(self, account_id: str) -> CRMAccount:
        return CRMAccount.model_validate(self._get(f"/accounts/{account_id}"))

    # ---------- writes (gated) ----------
    def create_account(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._write("POST", "/accounts", body)

    def update_account(self, account_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._write("PATCH", f"/accounts/{account_id}", body)

    def _write(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        self.write_attempts.append((method, path))
        if self.dry_run:
            return {"dry_run": True, "simulated": True, "method": method, "path": path, "body": body, "status_code": None}
        r = self.http.request(method, path, json=body)
        payload = _body(r)
        if r.status_code >= 400:
            raise CRMError(f"{method} {path} failed: HTTP {r.status_code}", r.status_code, payload)
        return {"dry_run": False, "status_code": r.status_code, "body": payload}


def _body(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return r.text
