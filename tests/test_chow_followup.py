"""After a CHOW split the old account stays exactly as it is, on every later sync. Mock CRM only."""
import pytest
from fastapi.testclient import TestClient

from conftest import FIX, PARENT, make_settings
from mock_crm import MockCRM
from bellhaven_sync.app import create_app
from bellhaven_sync.matcher import build_proposals
from bellhaven_sync.models import CRMAccount

MARIETTA, TIFFIN = "001A34WFSUYHCRBLFT", "001U6RW32TY0WSXZZB"
SLUGS = {MARIETTA: "bellhaven-of-marietta", TIFFIN: "bellhaven-of-tiffin"}


def _live_client(tmp_path, mock):
    # site_pages has no crm_accounts.json, so each sync reads accounts from the mock's current state.
    app = create_app(make_settings(tmp_path, "live"), crm_transport=mock.transport(),
                     fixtures_dir=str(FIX / "site_pages"))
    return TestClient(app)


def _sync(c):
    r = c.post("/api/sync", json={"source": "fixtures"})
    assert r.status_code == 200, r.text
    return r.json()


def _touches(p, account_id):
    return account_id in p["target_account_ids"] or any(s["path"].endswith(account_id) for s in p["steps"])


@pytest.mark.parametrize("old_ids", [[MARIETTA], [TIFFIN], [MARIETTA, TIFFIN]])
def test_resync_after_live_chow_leaves_old_account_alone(tmp_path, locations, old_ids):
    mock = MockCRM()
    c = _live_client(tmp_path, mock)
    assert _sync(c)["proposals_total"] == 27
    original = {i: dict(mock.accounts[i]) for i in old_ids}
    new_ids = {}
    for old_id in old_ids:
        p = next(p for p in c.get("/api/proposals").json()
                 if p["category"] == "chow_split" and old_id in p["target_account_ids"])
        res = c.post(f"/api/proposals/{p['id']}/approve", json={}).json()
        assert res["status"] == "approved"
        new_ids[old_id] = res["execution"]["captured"]["created_account_id"]
    before = {p["id"] for p in c.get("/api/proposals").json()}
    writes = len(mock.writes)

    for _ in range(2):
        summary = _sync(c)
        assert summary["crm_accounts"] == 121 + len(old_ids)  # the sync really saw the new accounts
        assert summary["persistence"]["new"] == 0
    # Full matcher output on the post-CHOW CRM state, including anything persistence would filter out.
    out = build_proposals(locations, [CRMAccount.model_validate(a) for a in mock.accounts.values()], PARENT)
    assert not [p.title for p in out.proposals for i in old_ids if _touches(p.model_dump(), i)]
    matches = {(m.website_slug, m.account_id) for m in out.confident_matches}
    assert {(SLUGS[o], n) for o, n in new_ids.items()} <= matches
    assert {p["id"] for p in c.get("/api/proposals").json()} == before
    assert len(mock.writes) == writes

    for old_id in old_ids:
        old = mock.accounts[old_id]
        changed = {k for k in old if old[k] != original[old_id].get(k)}
        assert changed == {"chow_current_account", "note"}


def test_resync_after_approving_everything_proposes_nothing_new(tmp_path):
    mock = MockCRM()
    c = _live_client(tmp_path, mock)
    _sync(c)
    for p in c.get("/api/proposals").json():
        assert c.post(f"/api/proposals/{p['id']}/approve", json={}).json()["status"] == "approved"
    assert _sync(c)["persistence"]["new"] == 0


def _acct(loc, account_id, **kw):
    base = dict(account_id=account_id, name=loc.name, parent_id="001OTHER", parent_name="Other Operator",
                billing_street=loc.address, billing_city=loc.city, billing_state=loc.state,
                billing_zip=loc.zip, status="Active", phone=loc.phone)
    return CRMAccount(**{**base, **kw})


def _marietta(locations):
    return next(l for l in locations if l.slug == "bellhaven-of-marietta")


@pytest.mark.parametrize("extra, expect_duplicate", [
    ({}, True),  # control: a $0/$0 unlinked copy is still a duplicate
    ({"chow_current_account": "SURVIVOR"}, False),
    ({"lifetime_revenue": 100}, False),
    ({"outstanding_ar": 100}, False),
    ({"lifetime_revenue": 100, "outstanding_ar": 100}, False),
])
@pytest.mark.parametrize("old_parent", ["001OTHER", PARENT])
def test_duplicate_guard_at_survivor_address(locations, extra, expect_duplicate, old_parent):
    loc = _marietta(locations)
    survivor = _acct(loc, "SURVIVOR", parent_id=PARENT)
    # A different name keeps the survivor choice unambiguous when both are under Bellhaven.
    old = _acct(loc, "OLD", name="Old Name", parent_id=old_parent, **extra)
    out = build_proposals([loc], [old, survivor], PARENT)
    assert [m.account_id for m in out.confident_matches] == ["SURVIVOR"]
    assert [(p.category, p.target_account_ids) for p in out.proposals] == \
        ([("duplicate", ["OLD"])] if expect_duplicate else [])


@pytest.mark.parametrize("parent", ["001OTHER", PARENT])
def test_chow_predecessor_never_targeted_without_a_survivor(locations, parent):
    loc = _marietta(locations)
    old = _acct(loc, "OLD", parent_id=parent, chow_current_account="GONE", lifetime_revenue=5, outstanding_ar=5)
    listed = build_proposals([loc], [old], PARENT)  # not chow_split / reparent / field_fix
    unlisted = build_proposals([], [old], PARENT)  # not missing_from_website
    assert not [p for p in listed.proposals + unlisted.proposals if _touches(p.model_dump(), "OLD")]


def test_consolidation_never_inactivates_legacy_record_with_billing(locations):
    loc = _marietta(locations)
    out = build_proposals([loc], [_acct(loc, "BILLED", lifetime_revenue=100), _acct(loc, "EMPTY")], PARENT)
    assert [p.category for p in out.proposals] == ["kettering"]
    p = out.proposals[0]
    assert [s.path for s in p.steps] == ["/accounts", "/accounts/EMPTY"]
    assert "BILLED" not in p.steps[0].body["note"]
    assert any("BILLED" in f for f in p.flags)
