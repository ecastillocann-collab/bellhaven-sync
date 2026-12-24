const LABELS = {
  chow_split: "CHOW Split", reparent: "Re-Parent", field_fix: "Field Fix", create: "Create",
  duplicate: "Duplicate", kettering: "Kettering 3-Way", missing_from_website: "Missing from Website",
};
const TABS = [["all", "All"], ["chow_split", "CHOW Split"], ["reparent", "Re-Parent"], ["field_fix", "Field Fix"],
  ["create", "Create"], ["duplicate", "Duplicate"], ["kettering", "Kettering 3-Way"],
  ["missing_from_website", "Missing from Website"], ["simulated", "Simulated"], ["decided", "Decided"]];
const FIELDS = [["name", "Name"], ["parent_name", "Parent"], ["street", "Street"], ["city", "City"], ["state", "State"],
  ["zip", "ZIP"], ["care", "Care type"], ["status", "Status"], ["phone", "Phone"], ["lifetime_revenue", "Lifetime revenue"],
  ["outstanding_ar", "Outstanding AR"], ["account_id", "Account ID"]];

const isOpen = (p) => ["pending", "failed", "simulated"].includes(p.status);
const isUndecided = (p) => isOpen(p) || p.status === "approving"; // approving: another request is writing it now
let state = { status: null, proposals: [], tab: "all", selected: null };
let deciding = null; // { id, button } while an approve/reject request is in flight
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (v) => "$" + Number(v || 0).toLocaleString("en-US");

async function api(path, opts) {
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail ? JSON.stringify(data.detail) : r.statusText);
  return data;
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden"); setTimeout(() => t.classList.add("hidden"), 5000); }

async function load() {
  state.status = await api("/api/status");
  state.proposals = await api("/api/proposals");
  renderHeader(); renderKpis(); renderTabs(); renderList();
  if (state.selected) renderDetail(state.proposals.find((p) => p.id === state.selected));
}

function renderHeader() {
  const dry = state.status.dry_run;
  const b = $("#mode-badge");
  b.textContent = dry ? "DRY-RUN" : "LIVE";
  b.className = "mode " + (dry ? "dry" : "live");
  const banner = $("#mode-banner");
  banner.className = "banner " + (dry ? "dry" : "live");
  banner.textContent = dry
    ? "DRY-RUN mode: Approve marks a proposal as simulated. No POST/PATCH is sent to the CRM, and the proposal stays open until it is approved in live mode (SYNC_MODE=live) or rejected."
    : "LIVE mode: Approve sends the previewed POST/PATCH calls to the CRM immediately.";
}

function renderKpis() {
  const s = state.status.by_status || {};
  const run = state.status.latest_run && state.status.latest_run.summary;
  const k = [
    ["Pending", (s.pending || 0) + (s.failed || 0) + (s.simulated || 0) + (s.approving || 0)],
    ["Simulated (still pending)", s.simulated || 0], ["Approved", s.approved || 0], ["Rejected", s.rejected || 0],
    ["Confident matches (no-op)", run ? run.confident_matches_noop : "–"],
  ];
  for (const key of Object.keys(LABELS)) k.push([LABELS[key] + " pending", (state.status.pending_by_category || {})[key] || 0]);
  $("#kpis").innerHTML = k.map(([l, n]) => `<div class="kpi"><div class="n">${esc(n)}</div><div class="l">${esc(l)}</div></div>`).join("");
}

function visible() {
  if (state.tab === "all") return state.proposals.filter(isUndecided);
  if (state.tab === "simulated") return state.proposals.filter((p) => p.status === "simulated");
  if (state.tab === "decided") return state.proposals.filter((p) => !isUndecided(p));
  return state.proposals.filter((p) => isUndecided(p) && p.category === state.tab);
}

function renderTabs() {
  $("#tabs").innerHTML = TABS.map(([k, l]) => `<button class="tab ${state.tab === k ? "active" : ""}" data-tab="${k}">${l}</button>`).join("");
  document.querySelectorAll(".tab").forEach((b) => b.onclick = () => { state.tab = b.dataset.tab; renderTabs(); renderList(); });
}

function renderList() {
  const items = visible();
  $("#list").innerHTML = items.length ? items.map((p) => `
    <div class="item ${p.category} ${p.id === state.selected ? "selected" : ""}" data-id="${p.id}">
      <div class="t">${esc(p.title)}</div>
      <div class="m"><span class="pill">${esc(LABELS[p.category] || p.category)}</span>${p.status === "simulated" ? statusPill(p.status) : esc(p.status)} · #${p.id}</div>
    </div>`).join("") : `<p class="muted">Nothing here.</p>`;
  document.querySelectorAll(".item").forEach((el) => el.onclick = () => {
    state.selected = Number(el.dataset.id); renderList(); renderDetail(state.proposals.find((p) => p.id === state.selected));
  });
}

function statusPill(s) { return `<span class="pill status-${esc(s)}">${esc(s)}</span>`; }

function webRow(w) {
  if (!w) return null;
  return { name: w.name, parent_name: "", street: w.street, city: w.city, state: w.state, zip: w.zip,
    care: (w.care_offerings || []).join("; "), status: "", phone: w.phone, lifetime_revenue: "", outstanding_ar: "", account_id: "" };
}

function evidenceTable(p) {
  const ev = p.evidence || {};
  const w = webRow(ev.website);
  const crms = (ev.crm || []).concat(ev.survivor ? [Object.assign({ _survivor: true }, ev.survivor)] : []);
  if (!w && !crms.length) return "";
  const cols = (w ? ["Website"] : []).concat(crms.map((c) => (c._survivor ? "CRM survivor " : "CRM ") + c.account_id));
  const rows = FIELDS.map(([k, label]) => {
    const vals = (w ? [w[k]] : []).concat(crms.map((c) => (k === "care" ? c.care_type : c[k])));
    const cells = vals.map((v, i) => {
      let diff = false;
      if (w && i > 0 && ["name", "street", "zip"].includes(k)) {
        const wk = k === "street" ? "billing_street" : k === "zip" ? "billing_zip" : "name";
        diff = !!(ev.diffs && ev.diffs[wk]);
      }
      const shown = ["lifetime_revenue", "outstanding_ar"].includes(k) && v !== "" ? money(v) : v;
      return `<td class="${diff ? "diff" : ""}">${esc(shown)}</td>`;
    }).join("");
    return `<tr><th>${label}</th>${cells}</tr>`;
  }).join("");
  return `<h3>Evidence</h3><table><thead><tr><th></th>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>`;
}

function billingBadge(p) {
  const ev = p.evidence || {};
  const accts = (ev.crm || []);
  if (!["chow_split", "reparent", "missing_from_website", "duplicate", "kettering"].includes(p.category)) return "";
  return accts.map((c) => {
    const rev = Number(c.lifetime_revenue) > 0, ar = Number(c.outstanding_ar) > 0;
    const trig = p.category === "chow_split" && rev && ar;
    const note = trig ? " — both &gt; 0: keep old account, create new under Bellhaven"
      : p.category === "missing_from_website" && (rev || ar) ? " — billing history: review before any status change" : "";
    return `<div class="chow-badge ${trig ? "trigger" : ""}"><b>${trig ? "CHOW billing trigger" : "Billing"}</b> · ${esc(c.name)} (${esc(c.account_id)}): lifetime revenue <b>${money(c.lifetime_revenue)}</b>, outstanding AR <b>${money(c.outstanding_ar)}</b>${note}</div>`;
  }).join("");
}

function stepsPreview(p) {
  return `<h3>Write payload preview</h3>` + p.steps.map((s) => `
    <div class="step-title"><b>Step ${s.step}</b> · ${esc(s.method)} /api/v1${esc(s.path)} · ${esc(s.description)}</div>
    <pre>${esc(JSON.stringify(s.body, null, 2))}</pre>
    ${s.fallback_body ? `<div class="step-title muted">Fallback if the API rejects the status (422):</div><pre>${esc(JSON.stringify(s.fallback_body, null, 2))}</pre>` : ""}`).join("");
}

function executionView(p) {
  if (!p.execution) return "";
  return `<h3>${p.execution.mode === "dry_run" ? "Simulated execution" : "Execution"} (${esc(p.execution.mode)})</h3><pre>${esc(JSON.stringify(p.execution, null, 2))}</pre>`;
}

function renderDetail(p) {
  if (!p) { $("#detail").innerHTML = `<p class="muted">Select a proposal.</p>`; return; }
  const open = isOpen(p);
  const alreadySimulated = p.status === "simulated" && state.status.dry_run;
  const needsFallback = p.status === "failed" && p.execution && (p.execution.steps || []).some((s) => s.fallback_available);
  $("#detail").innerHTML = `
    <div><span class="pill">${esc(LABELS[p.category] || p.category)}</span>${statusPill(p.status)}
      ${(p.flags || []).map((f) => `<span class="pill flag">${esc(f)}</span>`).join("")}</div>
    <h2>${esc(p.title)}</h2>
    <p>${esc(p.reason)}</p>
    ${billingBadge(p)}
    ${evidenceTable(p)}
    ${stepsPreview(p)}
    ${executionView(p)}
    ${p.operator_note ? `<p class="muted">Operator note: ${esc(p.operator_note)}</p>` : ""}
    ${open ? `<div class="decide">
        <input id="op-note" placeholder="Optional operator note">
        ${alreadySimulated ? `<span class="muted">Simulated, not applied. Approve in live mode to write.</span>`
          : `<button class="btn" id="approve">${state.status.dry_run ? "Approve (dry-run)" : "Approve &amp; write to CRM"}</button>`}
        ${needsFallback ? `<button class="btn" id="fallback">Approve with note-only fallback</button>` : ""}
        <button class="btn danger" id="reject">Reject</button>
      </div>` : ""}
    ${p.status === "approving" ? `<p class="muted">Approval in progress. If it was interrupted, it comes back as failed after about 5 minutes and can be retried.</p>` : ""}`;
  if (open) {
    if (!alreadySimulated) $("#approve").onclick = () => decide(p.id, "approve", false);
    $("#reject").onclick = () => decide(p.id, "reject", false);
    if (needsFallback) $("#fallback").onclick = () => decide(p.id, "approve", true);
    if (deciding) setBusy(true, deciding.id === p.id ? deciding.button : null); // re-rendered mid-request
  }
}

function setBusy(busy, clicked) {
  for (const id of ["approve", "fallback", "reject"]) {
    const b = $("#" + id);
    if (!b) continue;
    b.disabled = busy;
    if (busy && id === clicked) {
      b.dataset.label = b.textContent;
      b.textContent = "Working…";
      b.setAttribute("aria-busy", "true");
    } else if (!busy && b.dataset.label) {
      b.textContent = b.dataset.label;
      delete b.dataset.label;
      b.removeAttribute("aria-busy");
    }
  }
}

async function decide(id, action, fallback) {
  if (deciding) return;
  deciding = { id, button: fallback ? "fallback" : action };
  setBusy(true, deciding.button);
  const note = ($("#op-note") || {}).value || "";
  try {
    const res = await api(`/api/proposals/${id}/${action}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note, fallback }) });
    if (res.status === "failed") toast("Approval did not finish. See Execution for the error" + ((res.execution.steps || []).some((s) => s.fallback_available) ? " — a note-only fallback is available." : "."));
    else if (action === "reject" ? res.status !== "rejected" : ["rejected", "approving"].includes(res.status))
      toast(`Proposal #${id} is already ${res.status}; this click changed nothing.`);
    else toast(`Proposal #${id} ${res.status}${res.status === "simulated" ? " (no CRM write, still open)" : ""}`);
    await load();
  } catch (e) { toast("Error: " + e.message); }
  finally { deciding = null; setBusy(false); }
}

$("#run-sync").onclick = async () => {
  $("#run-sync").disabled = true;
  try { const s = await api("/api/sync", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: "live" }) });
    toast(`Sync done: ${s.website_locations} locations, ${s.crm_accounts} CRM accounts, ${s.proposals_total} proposals (${s.persistence.new} new).`); await load();
  } catch (e) { toast("Sync error: " + e.message); }
  $("#run-sync").disabled = false;
};

$("#toggle-audit").onclick = async () => {
  const box = $("#audit");
  box.classList.toggle("hidden");
  if (box.classList.contains("hidden")) return;
  const rows = await api("/api/audit");
  box.querySelector("tbody").innerHTML = rows.map((r) => `<tr><td>${esc(r.ts)}</td><td>${statusPill(r.event)}</td><td>${esc(r.proposal_id ?? "")}</td><td>${esc(r.mode ?? "")}</td><td><pre>${esc(JSON.stringify(r.detail))}</pre></td></tr>`).join("");
};

load().catch((e) => toast("Load error: " + e.message));
