"""Runs the real billingBadge() from static/app.js in node with a stubbed DOM."""
import json
import shutil
import subprocess

import pytest

from conftest import PARENT, ROOT
from bellhaven_sync.matcher import build_proposals

APP_JS = ROOT / "src" / "bellhaven_sync" / "static" / "app.js"
NODE = shutil.which("node")
HARNESS = """
const fs = require("fs"), vm = require("vm");
const el = {};
const ctx = vm.createContext({
  document: { querySelector: () => el, querySelectorAll: () => [] },
  fetch: () => new Promise(() => {}),  // never resolves: no network, no rendering
  setTimeout: () => 0,
});
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const proposals = JSON.parse(fs.readFileSync(0, "utf8"));
console.log(JSON.stringify(proposals.map((p) => ctx.billingBadge(p))));
"""
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed; cannot execute app.js")


def _badges(proposals):
    r = subprocess.run([NODE, "-e", HARNESS, str(APP_JS)], input=json.dumps(proposals),
                       encoding="utf-8", capture_output=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _is_chow_wording(html):
    return any(t in html for t in ("CHOW", "trigger", "keep old account", "create new"))


def _proposal(category, revenue, ar):
    return {"category": category, "evidence": {"crm": [
        {"name": "X", "account_id": "A1", "lifetime_revenue": revenue, "outstanding_ar": ar}]}}


def test_badges_on_audited_proposals(locations, accounts):
    props = [p.model_dump() for p in build_proposals(locations, accounts, PARENT).proposals]
    badges = _badges(props)
    for p, html in zip(props, badges):
        assert _is_chow_wording(html) == (p["category"] == "chow_split"), (p["title"], html)
    sandusky = next(h for p, h in zip(props, badges) if p["target_account_ids"] == ["001SXSF4ELF0Z2LGDM"])
    assert "<b>Billing</b>" in sandusky
    assert "$130,000" in sandusky and "$5,200" in sandusky
    assert "billing history: review before any status change" in sandusky
    marietta = next(h for p, h in zip(props, badges) if p["target_account_ids"] == ["001A34WFSUYHCRBLFT"])
    assert 'class="chow-badge trigger"' in marietta and "<b>CHOW billing trigger</b>" in marietta
    assert "keep old account, create new under Bellhaven" in marietta


def test_only_chow_split_gets_trigger_wording_when_both_positive():
    cats = ["chow_split", "reparent", "missing_from_website", "duplicate", "kettering"]
    for cat, html in zip(cats, _badges([_proposal(c, 10, 20) for c in cats])):
        assert _is_chow_wording(html) == (cat == "chow_split"), cat
        assert "$10" in html and "$20" in html


def test_missing_from_website_note_only_with_billing_history():
    cases = [(0, 0), (5, 0), (0, 5)]
    notes = ["billing history" in h for h in _badges([_proposal("missing_from_website", r, a) for r, a in cases])]
    assert notes == [False, True, True]
