"""Deterministic, address-first matching of website locations to CRM accounts.

Matching rules (in order):
  1. Same state + same city + same normalized street. ZIP may differ (catches transposed ZIPs).
  2. CRM street is a PO Box, and name + city + state + ZIP agree (mailing address on file).
Name similarity alone never creates a match, and state/city must agree, which blocks the
same-name / different-place traps (Amberly Manor CO, New Carlisle OH vs Carlisle PA,
Union Square 240 Market St, Maplewood 431 Main St).

Billing safeguards:
  - An account with chow_current_account set was retired by a CHOW split. It is never a candidate
    and never reported as missing from the website, so it stays exactly as it is.
  - An account with lifetime revenue > 0 or outstanding AR > 0 is never marked duplicate/Inactive.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from difflib import SequenceMatcher

from .models import CRMAccount, MatchOutput, MatchResult, Proposal, WebsiteLocation, WriteStep
from .normalize import (
    is_po_box,
    map_care_type,
    mapped_care_types,
    normalize_city,
    normalize_name,
    normalize_phone,
    normalize_state,
    normalize_street,
    normalize_zip,
)

CREATED = "{{created_account_id}}"
SOURCE_TAG = "[bellhaven-sync]"


def _money(v: float) -> str:
    return f"${v:,.0f}"


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:20]


def _loc_state(loc: WebsiteLocation) -> dict:
    return {
        "name": loc.name, "street": normalize_street(loc.address), "city": normalize_city(loc.city),
        "state": normalize_state(loc.state), "zip": normalize_zip(loc.zip),
        "care": sorted(mapped_care_types(loc.care_offerings)),
    }


def _acct_state(a: CRMAccount) -> dict:
    return {
        "id": a.account_id, "name": a.name, "parent_id": a.parent_id, "street": a.billing_street,
        "city": a.billing_city, "state": a.billing_state, "zip": a.billing_zip, "status": a.status,
        "revenue": a.lifetime_revenue, "ar": a.outstanding_ar,
        "chow": a.chow_current_account, "dup": a.duplicate_of_account,
    }


def _web_evidence(loc: WebsiteLocation) -> dict:
    return {
        "slug": loc.slug, "name": loc.name, "street": loc.address, "city": loc.city, "state": loc.state,
        "zip": loc.zip, "care_offerings": loc.care_offerings,
        "care_types_mapped": sorted(mapped_care_types(loc.care_offerings)),
        "administrator": loc.administrator, "phone": loc.phone, "source_url": loc.source_url,
        "in_directory": loc.in_directory,
    }


def _crm_evidence(a: CRMAccount) -> dict:
    return {
        "account_id": a.account_id, "name": a.name, "parent_id": a.parent_id,
        "parent_name": a.parent_name or "(none)", "street": a.billing_street, "city": a.billing_city,
        "state": a.billing_state, "zip": a.billing_zip, "care_type": a.care_type, "status": a.status,
        "phone": a.phone, "lifetime_revenue": a.lifetime_revenue, "outstanding_ar": a.outstanding_ar,
        "chow_current_account": a.chow_current_account, "duplicate_of_account": a.duplicate_of_account,
    }


def find_candidates(loc: WebsiteLocation, accounts: list[CRMAccount]) -> list[tuple[CRMAccount, str]]:
    st, city, street = normalize_state(loc.state), normalize_city(loc.city), normalize_street(loc.address)
    zip_ = normalize_zip(loc.zip)
    out = []
    for a in accounts:
        if a.is_parent_account or a.duplicate_of_account or a.is_chow_predecessor:
            continue
        if normalize_state(a.billing_state) != st or normalize_city(a.billing_city) != city:
            continue  # state/city guard
        if normalize_street(a.billing_street) == street and not is_po_box(street):
            out.append((a, "address"))
        elif (
            is_po_box(a.billing_street)
            and normalize_zip(a.billing_zip) == zip_
            and normalize_name(a.name) == normalize_name(loc.name)
        ):
            out.append((a, "po_box+name+zip"))
    return out


def _primary_care(loc: WebsiteLocation) -> str:
    return map_care_type(loc.care_offerings[0]) if loc.care_offerings else ""


def _new_account_body(loc: WebsiteLocation, parent_id: str, note: str) -> dict:
    return {
        "name": loc.name,
        "parent_id": parent_id,
        "billing_street": loc.address,
        "billing_city": loc.city,
        "billing_state": loc.state,
        "billing_zip": loc.zip,
        "care_type": _primary_care(loc),
        "status": "Active",
        "phone": loc.phone,
        "note": note,
    }


def _pick_survivor(cands: list[CRMAccount], loc: WebsiteLocation, parent_id: str) -> CRMAccount:
    def key(a: CRMAccount):
        return (
            a.parent_id == parent_id,
            a.name.strip() == loc.name.strip(),
            bool(loc.phone) and normalize_phone(a.phone) == normalize_phone(loc.phone),
            a.billing_street.strip() == loc.address.strip(),
            a.status == "Active",
        )
    return max(cands, key=key)


def _field_diffs(loc: WebsiteLocation, a: CRMAccount) -> dict[str, dict]:
    diffs: dict[str, dict] = {}
    if a.name.strip() != loc.name.strip():
        diffs["name"] = {"crm": a.name, "website": loc.name}
    if is_po_box(a.billing_street) or normalize_street(a.billing_street) != normalize_street(loc.address):
        diffs["billing_street"] = {"crm": a.billing_street, "website": loc.address}
    if normalize_zip(a.billing_zip) != normalize_zip(loc.zip):
        diffs["billing_zip"] = {"crm": a.billing_zip, "website": loc.zip}
    if a.care_type and loc.care_offerings and a.care_type not in mapped_care_types(loc.care_offerings):
        diffs["care_type"] = {"crm": a.care_type, "website": loc.care_offerings}
    if a.status and a.status != "Active":
        diffs["status"] = {"crm": a.status, "website": "Active"}
    return diffs


def _finish(p: Proposal, states: list) -> Proposal:
    p.fingerprint = _hash([p.logical_key, states])
    return p


def build_proposals(
    locations: list[WebsiteLocation], accounts: list[CRMAccount], parent_id: str
) -> MatchOutput:
    proposals: list[Proposal] = []
    confident: list[MatchResult] = []
    claimed: dict[str, str] = {}  # account_id -> website slug that accounts for it

    for loc in locations:
        cands = find_candidates(loc, accounts)
        cand_accts = [a for a, _ in cands]
        basis = {a.account_id: b for a, b in cands}
        under_parent = [a for a in cand_accts if a.parent_id == parent_id]

        if not cand_accts:
            proposals.append(_create_missing(loc, parent_id))
            continue

        if not under_parent:
            if len(cand_accts) >= 2:
                proposals.append(_kettering(loc, cand_accts, parent_id))
            else:
                proposals.append(_ownership_change(loc, cand_accts[0], parent_id))
            for a in cand_accts:
                claimed[a.account_id] = loc.slug
            continue

        survivor = _pick_survivor(under_parent, loc, parent_id)
        losers = [a for a in cand_accts if a.account_id != survivor.account_id]
        for a in cand_accts:
            claimed[a.account_id] = loc.slug

        diffs = _field_diffs(loc, survivor)
        if diffs:
            proposals.append(_field_fix(loc, survivor, diffs, basis[survivor.account_id]))
        else:
            confident.append(MatchResult(
                website_slug=loc.slug, website_name=loc.name, account_id=survivor.account_id,
                crm_name=survivor.name, match_basis=basis[survivor.account_id],
            ))
        for loser in losers:
            if not loser.has_billing:
                proposals.append(_duplicate(loc, loser, survivor))

    # Bellhaven children that no website location accounts for.
    for a in accounts:
        if a.parent_id != parent_id or a.account_id in claimed or a.is_parent_account:
            continue
        if a.duplicate_of_account or a.is_chow_predecessor or a.status in ("Inactive", "Needs Review"):
            continue
        proposals.append(_missing_from_website(a, accounts, locations))

    return MatchOutput(
        proposals=proposals, confident_matches=confident,
        website_count=len(locations), crm_count=len(accounts),
    )


def _create_missing(loc: WebsiteLocation, parent_id: str) -> Proposal:
    note = (f"{SOURCE_TAG} Created from Bellhaven website listing {loc.source_url or loc.slug}; "
            "no CRM account matched on address + city + state.")
    p = Proposal(
        category="create",
        title=f"Create {loc.name} under Bellhaven",
        website_slug=loc.slug,
        reason="Website location has no CRM account at the same address, city, and state.",
        evidence={"website": _web_evidence(loc), "crm": []},
        steps=[WriteStep(step=1, method="POST", path="/accounts", body=_new_account_body(loc, parent_id, note),
                         description=f"Create {loc.name} under Bellhaven", capture_id_as="created_account_id")],
        logical_key=f"create:{loc.slug}",
    )
    return _finish(p, [_loc_state(loc)])


def _ownership_change(loc: WebsiteLocation, a: CRMAccount, parent_id: str) -> Proposal:
    rev, ar = a.lifetime_revenue or 0, a.outstanding_ar or 0
    old_parent = a.parent_name or "(no parent)"
    ev = {"website": _web_evidence(loc), "crm": [_crm_evidence(a)],
          "billing": {"lifetime_revenue": rev, "outstanding_ar": ar, "chow_trigger": rev > 0 and ar > 0}}
    if rev > 0 and ar > 0:
        note_new = (f"{SOURCE_TAG} CHOW: created as the current Bellhaven account for {loc.name}. "
                    f"Prior account {a.account_id} ({old_parent}) kept for billing history.")
        # CHOW SOP: old account keeps parent_id and status untouched; only chow_current_account (+ note) is set.
        note_old = (f"{SOURCE_TAG} Change of ownership to Bellhaven. Lifetime revenue {_money(rev)} and outstanding AR "
                    f"{_money(ar)} stay on this account; parent and status left unchanged. Current account: {CREATED}.")
        p = Proposal(
            category="chow_split",
            title=f"CHOW split: {loc.name}",
            website_slug=loc.slug, target_account_ids=[a.account_id],
            reason=(f"Matched account is under {old_parent}. Lifetime revenue {_money(rev)} and outstanding AR {_money(ar)} "
                    "are both > 0, so billing history stays on the old account: create a new account under Bellhaven and link "
                    "the old account via chow_current_account. The old account's parent_id and status are not changed."),
            evidence=ev,
            steps=[
                WriteStep(step=1, method="POST", path="/accounts", body=_new_account_body(loc, parent_id, note_new),
                          description=f"Create new {loc.name} under Bellhaven", capture_id_as="created_account_id"),
                WriteStep(step=2, method="PATCH", path=f"/accounts/{a.account_id}",
                          body={"chow_current_account": CREATED, "note": note_old},
                          description=f"Link old account {a.account_id} to the new account (parent_id and status unchanged)"),
            ],
            flags=["CHOW: billing history preserved", "Old account parent_id and status unchanged"],
            logical_key=f"chow:{loc.slug}:{a.account_id}",
        )
        return _finish(p, [_loc_state(loc), _acct_state(a)])

    body: dict = {"parent_id": parent_id}
    changes = [f"parent {old_parent} -> Bellhaven"]
    if a.name.strip() != loc.name.strip():
        body["name"] = loc.name
        changes.append(f'name "{a.name}" -> "{loc.name}"')
    body["note"] = (f"{SOURCE_TAG} Re-parented to Bellhaven from {old_parent}. CHOW split not required "
                    f"(lifetime revenue {_money(rev)}, outstanding AR {_money(ar)}).")
    p = Proposal(
        category="reparent",
        title=f"Re-parent {a.name} to Bellhaven" + (" and rename" if "name" in body else ""),
        website_slug=loc.slug, target_account_ids=[a.account_id],
        reason=(f"Matched account is under {old_parent}. Lifetime revenue {_money(rev)}, outstanding AR {_money(ar)}: "
                f"not both > 0, so re-parent directly. Changes: {'; '.join(changes)}."),
        evidence=ev,
        steps=[WriteStep(step=1, method="PATCH", path=f"/accounts/{a.account_id}", body=body,
                         description=f"Re-parent {a.account_id} to Bellhaven")],
        logical_key=f"reparent:{loc.slug}:{a.account_id}",
    )
    return _finish(p, [_loc_state(loc), _acct_state(a)])


def _kettering(loc: WebsiteLocation, legacy: list[CRMAccount], parent_id: str) -> Proposal:
    legacy = sorted(legacy, key=lambda x: x.account_id)
    ids = [a.account_id for a in legacy]
    retire = [a for a in legacy if not a.has_billing]
    keep = [a for a in legacy if a.has_billing]
    note_new = f"{SOURCE_TAG} Created as the single Bellhaven account for {loc.name}"
    if retire:
        note_new += "; consolidates legacy records " + ", ".join(a.account_id for a in retire)
    note_new += "."
    flags = ["Needs reviewer decision", "Alternative: re-parent + rename one legacy record, mark the others duplicate"]
    outcome = "mark all legacy records duplicate + Inactive."
    if keep:
        kept = ", ".join(a.account_id for a in keep)
        outcome = f"mark legacy records without billing duplicate + Inactive, and leave {kept} unchanged (billing history)."
        flags.append(f"Billing history: {kept} left unchanged")
    steps = [WriteStep(step=1, method="POST", path="/accounts", body=_new_account_body(loc, parent_id, note_new),
                       description=f"Create {loc.name} under Bellhaven", capture_id_as="created_account_id")]
    for i, a in enumerate(retire, start=2):
        steps.append(WriteStep(
            step=i, method="PATCH", path=f"/accounts/{a.account_id}",
            body={"duplicate_of_account": CREATED, "status": "Inactive",
                  "note": f"{SOURCE_TAG} Legacy duplicate of {loc.name} ({a.name}, {a.parent_name or 'no parent'}). "
                          f"Consolidated into new Bellhaven account {CREATED}."},
            description=f"Mark legacy record {a.account_id} ({a.name}) duplicate + Inactive"))
    billing = ", ".join(f"{a.account_id} {_money(a.lifetime_revenue or 0)}/{_money(a.outstanding_ar or 0)}" for a in legacy)
    p = Proposal(
        category="kettering",
        title=f"Consolidate {len(legacy)} legacy records for {loc.name}",
        website_slug=loc.slug, target_account_ids=ids,
        reason=(f"{len(legacy)} CRM records share {loc.address}, {loc.city} {loc.state}, none under Bellhaven "
                f"(revenue/AR: {billing}). Default: create one clean {loc.name} under Bellhaven and {outcome} "
                "Needs reviewer decision."),
        evidence={"website": _web_evidence(loc), "crm": [_crm_evidence(a) for a in legacy]},
        steps=steps,
        flags=flags,
        logical_key=f"kettering:{loc.slug}:" + ",".join(ids),
    )
    return _finish(p, [_loc_state(loc)] + [_acct_state(a) for a in legacy])


def _field_fix(loc: WebsiteLocation, a: CRMAccount, diffs: dict, basis: str) -> Proposal:
    def new_value(k: str):
        return {"name": loc.name, "billing_street": loc.address, "billing_zip": loc.zip,
                "status": "Active"}.get(k) or _primary_care(loc)
    body = {k: new_value(k) for k in diffs}
    summary = "; ".join(
        f'{k}: "{v["crm"]}" -> "{v["website"] if isinstance(v["website"], str) else ", ".join(v["website"])}"'
        for k, v in diffs.items())
    body["note"] = f"{SOURCE_TAG} Updated to match Bellhaven website listing: {summary}."
    p = Proposal(
        category="field_fix",
        title=f"Fix {', '.join(diffs)} on {a.name}",
        website_slug=loc.slug, target_account_ids=[a.account_id],
        reason=f"Already under Bellhaven; matched on {basis}. Differences: {summary}.",
        evidence={"website": _web_evidence(loc), "crm": [_crm_evidence(a)], "diffs": diffs, "match_basis": basis},
        steps=[WriteStep(step=1, method="PATCH", path=f"/accounts/{a.account_id}", body=body,
                         description=f"Update {', '.join(diffs)} on {a.account_id}")],
        logical_key=f"field_fix:{loc.slug}:{a.account_id}",
    )
    return _finish(p, [_loc_state(loc), _acct_state(a)])


def _duplicate(loc: WebsiteLocation, loser: CRMAccount, survivor: CRMAccount) -> Proposal:
    note = (f"{SOURCE_TAG} Duplicate of {survivor.name} ({survivor.account_id}) for website location {loc.name}. "
            f"Losing copy ({loser.name}, {loser.parent_name or 'no parent'}) marked Inactive.")
    p = Proposal(
        category="duplicate",
        title=f"Mark {loser.name} ({loser.account_id}) duplicate of {survivor.name}",
        website_slug=loc.slug, target_account_ids=[loser.account_id],
        reason=(f"Same location as survivor {survivor.account_id} ({survivor.name}, Bellhaven). Losing copy is under "
                f"{loser.parent_name or 'no parent'}; revenue {_money(loser.lifetime_revenue or 0)}, AR "
                f"{_money(loser.outstanding_ar or 0)}. Set duplicate_of_account, Inactive, note. Not re-parented."),
        evidence={"website": _web_evidence(loc), "crm": [_crm_evidence(loser)], "survivor": _crm_evidence(survivor)},
        steps=[WriteStep(step=1, method="PATCH", path=f"/accounts/{loser.account_id}",
                         body={"duplicate_of_account": survivor.account_id, "status": "Inactive", "note": note},
                         description=f"Mark {loser.account_id} duplicate of {survivor.account_id} and Inactive")],
        logical_key=f"duplicate:{loc.slug}:{loser.account_id}",
    )
    return _finish(p, [_loc_state(loc), _acct_state(loser), _acct_state(survivor)])


def _missing_from_website(a: CRMAccount, accounts: list[CRMAccount], locations: list[WebsiteLocation]) -> Proposal:
    twins = [
        o for o in accounts
        if o.account_id != a.account_id and not o.is_parent_account
        and normalize_street(o.billing_street) == normalize_street(a.billing_street)
        and normalize_city(o.billing_city) == normalize_city(a.billing_city)
        and normalize_state(o.billing_state) == normalize_state(a.billing_state)
    ]
    rev, ar = a.lifetime_revenue or 0, a.outstanding_ar or 0
    parts = [f"{SOURCE_TAG} {a.name} is under Bellhaven but not listed on the Bellhaven website "
             "(directory + home-page notices checked)."]
    flags: list[str] = []
    if twins:
        t = twins[0]
        parts.append(f"Same address as {t.name} ({t.account_id}, {t.parent_name or 'no parent'}); "
                     "likely divested or transferred to that operator.")
        flags.append(f"Address shared with {t.name} ({t.account_id})")
    else:
        parts.append("No other CRM record at this address; possibly closed or divested.")
    parts.append(f"Lifetime revenue {_money(rev)}, outstanding AR {_money(ar)}."
                 + (" Billing history exists; do not inactivate without review." if (rev > 0 or ar > 0) else ""))
    note = " ".join(parts)
    body = {"status": "Needs Review", "note": note}
    fallback = {"note": note + " (Requested status: Needs Review.)"}
    near = max(
        ((SequenceMatcher(None, normalize_name(l.name), normalize_name(a.name)).ratio(), l.name) for l in locations),
        default=None,
    )
    p = Proposal(
        category="missing_from_website",
        title=f"Review {a.name}: under Bellhaven, not on website",
        target_account_ids=[a.account_id],
        reason=" ".join(parts[1:]),
        evidence={"website": None, "crm": [_crm_evidence(a)] + [_crm_evidence(t) for t in twins],
                  "nearest_website_name": ({"name": near[1], "similarity": round(near[0], 2)} if near else None),
                  "billing": {"lifetime_revenue": rev, "outstanding_ar": ar}},
        steps=[WriteStep(step=1, method="PATCH", path=f"/accounts/{a.account_id}", body=body, fallback_body=fallback,
                         description=f"Set {a.account_id} to Needs Review with explanatory note")],
        flags=flags,
        logical_key=f"missing_from_website:{a.account_id}",
    )
    return _finish(p, [_acct_state(a)] + [_acct_state(t) for t in twins])


def category_counts(proposals: list[Proposal]) -> dict[str, int]:
    return dict(Counter(p.category for p in proposals))
