# Walkthrough Cheatsheet (45 min)

## Setup on Windows

`start.bat` → `.env` with `CRM_API_TOKEN` → browser at `http://127.0.0.1:8000`. For practice runs use `start_demo.bat`: dry-run, saved fixtures, and a separate `data/demo.db`, so the real review queue is untouched.

## 2-minute demo script

1. **(0:00)** Header shows the **DRY-RUN** badge. Say: "Sync only reads. Writes happen only on Approve, and only in live mode."
2. **(0:15)** Click **Run Sync**. KPI strip: 27 pending, 16 confident no-op matches.
3. **(0:30)** **CHOW Split** tab → Marietta. Point at the billing badge ($51,250 revenue, $3,800 AR). Show step 1 POST under Bellhaven and step 2 PATCH on the old account with only `chow_current_account` + note.
4. **(0:55)** **Kettering 3-Way** tab. Show one create and three duplicate links, plus the "Needs reviewer decision" flag.
5. **(1:15)** **Missing from Website** tab → Sandusky. Show the Millstone note and $130,000 / $5,200.
6. **(1:30)** Decide on proposals by weighing the evidence:
   - **Grove City (`001TZCSTBZFM6K5BGN`, Field Fix tab): a reviewer might reasonably reject this.** The account is already linked under Bellhaven with the right address. The only change is a cosmetic rename, "Bellhaven Rehab and Nursing of Grove City" → "Bellhaven Rehabilitation & Nursing of Grove City". Approving is also defensible if CRM names should match the website exactly.
   - **Marietta (CHOW Split tab): a good example to approve.** The account sits under another parent with both revenue and AR above zero, so the SOP calls for a new Bellhaven account linked from the old one.
   - **Portsmouth (Field Fix tab): a good example to approve.** The CRM ZIP has transposed digits, and the website address supports the correction.

   In dry-run, Approve marks a proposal `simulated` and it stays open. **Audit Log** shows each decision and the simulated responses.
7. **(1:45)** Click **Run Sync** again. Rejected items do not come back, and simulated items stay open as `simulated` without duplicates.

## Likely questions

**Why address-first matching?** Names drift after acquisitions and repeat across operators. Four CRM accounts share names or cities with website locations but are different facilities. Address + city + state separates them; name similarity alone does not.

**How did you find all 35 locations?** The directory has 3 pages (16 + 16 + 2 = 34). The home-page notice links Bellhaven Meadows of Findlay. The scraper collects directory cards and home-page community links, then fetches each detail page.

**How do you decide CHOW vs re-parent?** CHOW applies only when the matched account is not under Bellhaven and lifetime revenue > 0 and outstanding AR > 0 (Marietta, Tiffin). Lima ($47k / $0) and Findlay ($22k / $0) are re-parented directly.

**What happens to the old CHOW account?** Only `chow_current_account` and `note` are set. `parent_id` and `status` stay as they are.

**How do you pick the survivor among duplicates?** Prefer the record under Bellhaven, then an exact name match, then a phone match with the website. Owosso has two Bellhaven copies; the survivor is `001EGU7BMJ942ZTRE6`.

**Why create a new Kettering account instead of promoting a legacy one?** None of the three is under Bellhaven or carries the Bellhaven name, and all are $0/$0. Creating one avoids choosing a legacy brand arbitrarily. It is flagged so the reviewer can reject it and choose the alternative.

**What if `Needs Review` is rejected by the API?** It is a confirmed valid status. If a 422 still comes back, the proposal is marked failed, the API error is shown in Execution, and an "Approve with note-only fallback" button appears.

**How is re-running safe?** Each proposal has a fingerprint over its logical key and source fields. Approved and rejected fingerprints are not re-queued. A `simulated` proposal stays open and can still be approved in live mode. If the source changes, a new proposal is created and the old open version is superseded.

**What if a multi-step approval fails halfway?** Completed steps are recorded. Re-approving resumes from the failed step and does not repeat the create. Covered by a test.

**How do you prevent accidental writes?** `SYNC_MODE` defaults to `dry_run`; the CRM client returns a simulated response before sending. Reject never calls the CRM. Tests use an in-memory mock and block non-GET requests to the live host.

**Why SQLite and plain HTML/JS?** Zero setup beyond `pip install`, one file for state, no frontend build. Easy to change live.

**Why ignore phone and care-type differences?** CRM phones differ on many correct matches, and the website uses different care vocabulary (Short-Term Rehabilitation & Nursing = Skilled Nursing, Memory Support = Memory Care). Neither indicates a real data problem.

**Live code change ideas:** add a search box to the list; add a "confident matches" view; change the CHOW threshold; add the operator name to audit rows.
