from conftest import PARENT
from bellhaven_sync.matcher import build_proposals, category_counts, find_candidates
from bellhaven_sync.models import CRMAccount

TRAPS = {
    "amberly-manor": "0015D74ZLRY810RGY5",            # Amberly Manor, Colorado Springs CO
    "bellhaven-of-carlisle": "001AQGPZ5G5VRES536",    # Bellhaven of New Carlisle, OH
    "bellhaven-at-union-square": "001GNU41AVXZRLLJ9P",  # Union Square Senior Living, 240 Market St
    "bellhaven-of-maplewood": "0019M1Z45PGV2DJ971",   # Maplewood Senior Care Center, 431 Main St
}


def _out(locations, accounts):
    return build_proposals(locations, accounts, PARENT)


def _by_cat(out, cat):
    return [p for p in out.proposals if p.category == cat]


def test_input_sizes(locations, accounts):
    assert len(locations) == 35
    assert len(accounts) == 121


def test_exact_category_counts(locations, accounts):
    out = _out(locations, accounts)
    assert len(out.confident_matches) == 16
    assert category_counts(out.proposals) == {
        "field_fix": 9, "chow_split": 2, "reparent": 3, "duplicate": 5,
        "kettering": 1, "create": 4, "missing_from_website": 3,
    }
    assert len(out.proposals) == 27


def test_classifications_match_audit(locations, accounts, classification):
    out = _out(locations, accounts)
    noop = {(m.website_slug, m.account_id) for m in out.confident_matches}
    assert noop == {tuple(x) for x in classification["confident_noop"]}
    fixes = {(p.website_slug, p.target_account_ids[0]) for p in _by_cat(out, "field_fix")}
    assert fixes == {tuple(x) for x in classification["needs_fix_same_parent"]}
    assert {(p.website_slug, p.target_account_ids[0]) for p in _by_cat(out, "reparent")} == \
        {tuple(x) for x in classification["reparent_direct"]}
    assert {(p.website_slug, p.target_account_ids[0]) for p in _by_cat(out, "chow_split")} == \
        {tuple(x) for x in classification["reparent_chow"]}
    assert {p.website_slug for p in _by_cat(out, "create")} == set(classification["missing_from_crm"])
    assert {p.target_account_ids[0] for p in _by_cat(out, "missing_from_website")} == \
        set(classification["bellhaven_children_not_on_website"])
    losers = {i for ids in classification["duplicate_losers"].values() for i in ids}
    assert {p.target_account_ids[0] for p in _by_cat(out, "duplicate")} == losers
    ket = _by_cat(out, "kettering")[0]
    assert sorted(ket.target_account_ids) == sorted(classification["kettering_three_legacy_records"][0][1])


def test_field_fixes_payloads(locations, accounts):
    fixes = {p.website_slug: p.steps[0].body for p in _by_cat(_out(locations, accounts), "field_fix")}
    assert fixes["bellhaven-at-sycamore-ridge"]["name"] == "Bellhaven at Sycamore Ridge"
    assert fixes["bellhaven-healthcare-centre-of-ashland"]["name"] == "Bellhaven Healthcare Centre of Ashland"
    assert fixes["bellhaven-of-ashtabula"]["billing_street"] == "3156 W Prospect Rd"
    assert fixes["bellhaven-of-chagrin-falls"]["name"] == "Bellhaven of Chagrin Falls"
    assert fixes["bellhaven-of-chesterton"]["name"] == "Bellhaven of Chesterton"
    assert fixes["bellhaven-of-portsmouth"]["billing_zip"] == "45662"
    assert fixes["bellhaven-rehabilitation-nursing-of-grove-city"]["name"] == "Bellhaven Rehabilitation & Nursing of Grove City"
    assert fixes["bellhaven-willow-creek"]["name"] == "Bellhaven Willow Creek"
    assert fixes["the-arbors-at-bellhaven-dayton"]["name"] == "The Arbors at Bellhaven - Dayton"
    for body in fixes.values():
        assert "phone" not in body and "care_type" not in body  # phone drift and care vocabulary are not drift


def test_chow_two_step_payloads_leave_old_account_parent_and_status(locations, accounts):
    chow = {p.target_account_ids[0]: p for p in _by_cat(_out(locations, accounts), "chow_split")}
    assert set(chow) == {"001A34WFSUYHCRBLFT", "001U6RW32TY0WSXZZB"}
    expected_billing = {"001A34WFSUYHCRBLFT": (51250, 3800), "001U6RW32TY0WSXZZB": (84000, 12400)}
    for old_id, p in chow.items():
        assert [s.method for s in p.steps] == ["POST", "PATCH"]
        create, link = p.steps
        assert create.body["parent_id"] == PARENT
        assert link.path == f"/accounts/{old_id}"
        assert set(link.body) == {"chow_current_account", "note"}
        assert link.body["chow_current_account"] == "{{created_account_id}}"
        assert "parent_id" not in link.body and "status" not in link.body
        b = p.evidence["billing"]
        assert (b["lifetime_revenue"], b["outstanding_ar"]) == expected_billing[old_id]
        assert b["chow_trigger"] is True


def test_direct_reparents_including_zanesville_rename(locations, accounts):
    rp = {p.target_account_ids[0]: p for p in _by_cat(_out(locations, accounts), "reparent")}
    assert set(rp) == {"001LGFPBJY4N9MB6KL", "001UKEFGADQ8YCZ4YM", "001H1JMVZWP46D5VUF"}
    for p in rp.values():
        assert len(p.steps) == 1 and p.steps[0].method == "PATCH"
        assert p.steps[0].body["parent_id"] == PARENT
        assert p.evidence["billing"]["chow_trigger"] is False
    assert rp["001LGFPBJY4N9MB6KL"].evidence["billing"] == {"lifetime_revenue": 47000, "outstanding_ar": 0, "chow_trigger": False}
    assert rp["001UKEFGADQ8YCZ4YM"].evidence["billing"]["lifetime_revenue"] == 22000
    z = rp["001H1JMVZWP46D5VUF"].steps[0].body
    assert z["name"] == "Bellhaven of Zanesville"
    assert "name" not in rp["001LGFPBJY4N9MB6KL"].steps[0].body


def test_duplicates_point_to_survivors(locations, accounts):
    dups = {p.target_account_ids[0]: p.steps[0].body for p in _by_cat(_out(locations, accounts), "duplicate")}
    assert dups["001QU150PM4Z15UA71"]["duplicate_of_account"] == "001EGU7BMJ942ZTRE6"   # Owosso
    assert dups["0011AB44D05WLA9HTX"]["duplicate_of_account"] == "001U1750VLVJAGG1S5"   # Monroe (Cedar Trail)
    assert dups["00159PL81N38KM4FHM"]["duplicate_of_account"] == "001U1750VLVJAGG1S5"   # Monroe (Harborview)
    assert dups["001JD2MWRA74LTSN24"]["duplicate_of_account"] == "001UELXDAKFRKB8932"   # Port Clinton
    assert dups["001BLYF02K97SZLZHH"]["duplicate_of_account"] == "001CVBBCSDM7YHN220"   # Erie
    for body in dups.values():
        assert body["status"] == "Inactive" and body["note"] and "parent_id" not in body


def test_kettering_create_then_three_duplicate_links(locations, accounts):
    k = _by_cat(_out(locations, accounts), "kettering")[0]
    assert [s.method for s in k.steps] == ["POST", "PATCH", "PATCH", "PATCH"]
    assert k.steps[0].body["name"] == "Bellhaven of Kettering"
    assert k.steps[0].body["parent_id"] == PARENT
    assert k.steps[0].body["billing_street"] == "3313 Wilmington Pike"
    for s in k.steps[1:]:
        assert s.body["duplicate_of_account"] == "{{created_account_id}}"
        assert s.body["status"] == "Inactive" and s.body["note"]
    assert "Needs reviewer decision" in k.flags


def test_creates_use_website_address_under_bellhaven(locations, accounts):
    creates = {p.website_slug: p.steps[0] for p in _by_cat(_out(locations, accounts), "create")}
    assert set(creates) == {"amberly-manor", "bellhaven-at-union-square", "bellhaven-of-batavia", "bellhaven-of-carlisle"}
    assert creates["amberly-manor"].body["billing_city"] == "Hudson"
    assert creates["amberly-manor"].body["billing_state"] == "OH"
    assert creates["bellhaven-at-union-square"].body["billing_street"] == "118 Union Square Dr"
    assert creates["bellhaven-of-carlisle"].body["billing_state"] == "PA"
    for s in creates.values():
        assert s.method == "POST" and s.body["parent_id"] == PARENT


def test_missing_from_website_and_sandusky_millstone_note(locations, accounts):
    miss = {p.target_account_ids[0]: p for p in _by_cat(_out(locations, accounts), "missing_from_website")}
    assert set(miss) == {"00116ETS45BL7DTQP7", "0016PVXH4B25HWR7QE", "001SXSF4ELF0Z2LGDM"}
    for p in miss.values():
        assert p.steps[0].body["status"] == "Needs Review"
        assert p.steps[0].fallback_body and "status" not in p.steps[0].fallback_body
    sandusky = miss["001SXSF4ELF0Z2LGDM"]
    assert "Millstone Care of Sandusky" in sandusky.steps[0].body["note"]
    assert "0017JP8Z1UQ763BVK3" in sandusky.steps[0].body["note"]
    assert "$130,000" in sandusky.steps[0].body["note"]


def test_zero_false_positives_on_traps(locations, accounts):
    by_slug = {l.slug: l for l in locations}
    out = _out(locations, accounts)
    referenced = {i for p in out.proposals for i in p.target_account_ids} | {m.account_id for m in out.confident_matches}
    for slug, trap_id in TRAPS.items():
        cand_ids = {a.account_id for a, _ in find_candidates(by_slug[slug], accounts)}
        assert trap_id not in cand_ids, (slug, trap_id)
    # Maplewood trap shares city + ZIP with the real Maplewood; must not be touched at all.
    assert TRAPS["bellhaven-of-maplewood"] not in referenced
    assert TRAPS["amberly-manor"] not in referenced
    assert TRAPS["bellhaven-at-union-square"] not in referenced
    # New Carlisle trap is itself a confident match for the New Carlisle website location.
    assert ("bellhaven-of-new-carlisle", TRAPS["bellhaven-of-carlisle"]) in \
        {(m.website_slug, m.account_id) for m in out.confident_matches}


def test_fingerprints_are_deterministic(locations, accounts):
    a = [p.fingerprint for p in _out(locations, accounts).proposals]
    b = [p.fingerprint for p in _out(locations, list(reversed(accounts))).proposals]
    assert sorted(a) == sorted(b)
    assert len(set(a)) == len(a)
