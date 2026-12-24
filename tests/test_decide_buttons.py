"""Runs the real decide()/renderDetail() from static/app.js in node with a small DOM and a controllable fetch."""
import json
import subprocess

import pytest

from test_billing_badge import APP_JS, NODE

HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const els = {};
function makeEl(text = "") {
  let html = "";
  const el = { textContent: text, value: "", disabled: false, dataset: {}, attrs: {}, style: {},
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; },
    querySelector: () => makeEl() };
  Object.defineProperty(el, "innerHTML", { configurable: true, get: () => html, set: (v) => { html = v; } });
  return el;
}
const DECISION = ["approve", "reject", "fallback", "op-note"];
// Rendering #detail replaces the decision controls, as in a browser.
els["detail"] = makeEl();
Object.defineProperty(els["detail"], "innerHTML", { get: () => "", set: (v) => {
  for (const id of DECISION) delete els[id];
  for (const m of v.matchAll(/<(?:button|input)[^>]*id="([\w-]+)"[^>]*>([^<]*)/g)) els[m[1]] = makeEl(m[2]);
} });
const querySelector = (s) => {
  const id = s.slice(1);
  if (!els[id] && !DECISION.includes(id)) els[id] = makeEl();
  return els[id] || null;
};
const calls = [];
const fetch = (path, opts) => new Promise((resolve, reject) => calls.push({ path, opts, resolve, reject }));
const reply = (call, status, data) => call.resolve({ ok: status < 400, status, statusText: "err", json: async () => data });
const flush = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
const ctx = vm.createContext({ document: { querySelector, querySelectorAll: () => [] }, fetch, setTimeout: () => 0 });
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);

const click = (id) => { if (!els[id].disabled) els[id].onclick(); };
const snap = () => Object.fromEntries(["approve", "reject", "fallback"].filter((id) => els[id]).map((id) =>
  [id, { disabled: els[id].disabled, text: els[id].textContent, busy: els[id].attrs["aria-busy"] === "true" }]));
const posts = () => calls.filter((c) => c.opts && c.opts.method === "POST");
const proposal = (id, status) => ({ id, status, category: "create", title: "T" + id, reason: "", steps: [], evidence: {},
  execution: status === "failed" ? { mode: "live", steps: [{ fallback_available: {} }] } : null });
const STATUS = { dry_run: false, by_status: {}, pending_by_category: {}, latest_run: null };

(async () => {
  const { button, outcome } = JSON.parse(fs.readFileSync(0, "utf8"));
  const out = {};
  const serveLoad = async (rows) => {
    reply(calls[calls.length - 1], 200, STATUS); await flush();
    reply(calls[calls.length - 1], 200, rows); await flush();
  };
  vm.runInContext("state.selected = 1", ctx);
  await serveLoad([proposal(1, "failed"), proposal(2, "pending")]);
  out.idle = snap();

  const handler = els[button].onclick;
  click(button);
  out.inFlight = snap();
  for (const id of ["approve", "reject", "fallback"]) click(id);
  handler();  // bypasses the disabled attribute: only the guard flag can stop this one
  await flush();
  out.postsInFlight = posts().length;
  ctx.renderDetail(proposal(2, "pending"));
  out.otherProposal = snap();
  click("approve");
  ctx.renderDetail(proposal(1, "failed"));
  out.rerendered = snap();

  if (outcome === "http_error") reply(posts()[0], 500, { detail: "boom" });
  else if (outcome === "network_error") posts()[0].reject(new Error("offline"));
  else {
    reply(posts()[0], 200, proposal(1, "approved")); await flush();
    out.duringReload = snap();
    await serveLoad([proposal(1, "approved"), proposal(2, "pending")]);
    ctx.renderDetail(proposal(2, "pending"));
  }
  await flush();
  out.after = snap();
  out.toast = els["toast"].textContent;
  out.path = posts()[0].path;
  out.body = JSON.parse(posts()[0].opts.body);
  const before = posts().length;
  click("approve");
  await flush();
  out.newPosts = posts().length - before;
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed; cannot execute app.js")


def _run(button, outcome):
    r = subprocess.run([NODE, "-e", HARNESS, str(APP_JS)], input=json.dumps({"button": button, "outcome": outcome}),
                       encoding="utf-8", capture_output=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _assert_busy(snapshot, clicked):
    assert set(snapshot) == {"approve", "reject", "fallback"}
    for name, b in snapshot.items():
        assert b["disabled"], name
        assert b["busy"] == (name == clicked) and (b["text"] == "Working…") == (name == clicked), name


@pytest.mark.parametrize("outcome, message", [("http_error", "boom"), ("network_error", "offline")])
@pytest.mark.parametrize("button", ["approve", "reject", "fallback"])
def test_buttons_locked_in_flight_and_restored_on_error(button, outcome, message):
    out = _run(button, outcome)
    assert not any(b["disabled"] or b["busy"] for b in out["idle"].values())
    _assert_busy(out["inFlight"], button)
    _assert_busy(out["rerendered"], button)
    assert all(b["disabled"] and not b["busy"] for b in out["otherProposal"].values())
    assert out["postsInFlight"] == 1
    assert out["path"] == f"/api/proposals/1/{'reject' if button == 'reject' else 'approve'}"
    assert out["body"]["fallback"] is (button == "fallback")
    assert out["after"] == out["idle"]
    assert message in out["toast"]
    assert out["newPosts"] == 1  # retry works


def test_buttons_stay_locked_until_reload_finishes_on_success():
    out = _run("approve", "success")
    _assert_busy(out["duringReload"], "approve")
    assert out["toast"] == "Proposal #1 approved"
    assert set(out["after"]) == {"approve", "reject"}
    assert not any(b["disabled"] for b in out["after"].values())
    assert out["newPosts"] == 1
