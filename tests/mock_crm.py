"""In-memory mock of the Bellhaven CRM API for write tests. Never touches the network."""
import copy
import json
import time

import httpx

from conftest import FIX


class MockCRM:
    def __init__(self, reject_needs_review: bool = False, post_delay: float = 0):
        self.post_delay = post_delay  # widens the race window in concurrency tests
        self.accounts = {a["account_id"]: copy.deepcopy(a) for a in json.loads((FIX / "crm_accounts.json").read_text())}
        self.writes: list[tuple[str, str, dict]] = []
        self.reads = 0
        self.reject_needs_review = reject_needs_review
        self._n = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET":
            self.reads += 1
            if path.endswith("/accounts"):
                page = int(request.url.params.get("page", 1))
                size = min(int(request.url.params.get("page_size", 50)), 200)
                rows = list(self.accounts.values())
                return httpx.Response(200, json={"data": rows[(page - 1) * size: page * size], "page": page,
                                                 "page_size": size, "total": len(rows)})
            aid = path.rsplit("/", 1)[-1]
            if aid in self.accounts:
                return httpx.Response(200, json=self.accounts[aid])
            return httpx.Response(404, json={"detail": "Account not found"})
        body = json.loads(request.content or b"{}")
        self.writes.append((request.method, path, body))
        if request.method == "POST" and path.endswith("/accounts"):
            time.sleep(self.post_delay)
            self._n += 1
            aid = f"001NEW{self._n:012d}"
            rec = {"account_id": aid, "parent_name": "", "lifetime_revenue": 0, "outstanding_ar": 0,
                   "chow_current_account": "", "duplicate_of_account": "", "note": "", "created_by_candidate": True}
            rec.update(body)
            self.accounts[aid] = rec
            return httpx.Response(201, json=rec)
        if request.method == "PATCH":
            aid = path.rsplit("/", 1)[-1]
            if aid not in self.accounts:
                return httpx.Response(404, json={"detail": "Account not found"})
            if self.reject_needs_review and body.get("status") == "Needs Review":
                return httpx.Response(422, json={"detail": [{"loc": ["body", "status"],
                                                            "msg": "Input should be 'Active' or 'Inactive'",
                                                            "type": "enum"}]})
            self.accounts[aid].update(body)
            return httpx.Response(200, json=self.accounts[aid])
        return httpx.Response(405, json={"detail": "method not allowed"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)
