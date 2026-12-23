# Writeup

## Matching approach

I match on address first and treat the name as supporting evidence only. Street suffixes and directionals are normalized (Boulevard/Blvd, Road/Rd, West/W, Northwest/NW, Pk/Pike), and a candidate must share state and city with the website location. The one exception is a PO Box billing street, where name + city + ZIP is enough. This handles legacy names under the Bellhaven parent (Riverbend Manor, Sunny Acres, Chesterton Senior Commons) and blocks the four name traps: Amberly Manor in Colorado, New Carlisle vs Carlisle, Union Square at a different street, and Maplewood Senior Care Center on Main St.

The scraper reads all three directory pages and also follows community links in the home-page notice. That is how it picks up Bellhaven Meadows of Findlay, which the directory does not list. Without it, the CRM Findlay account would look like a facility missing from the website.

Once a location is matched, the proposal follows the SOP. Same parent with a different name, street, or ZIP gives a field fix. A different parent with both revenue and AR above zero gives a CHOW split: create a new account under Bellhaven and link the old one through `chow_current_account`, leaving its parent and status alone. A different parent otherwise gives a direct re-parent. Extra records at the same address become duplicates of the Bellhaven survivor. Kettering has three legacy records and no Bellhaven record, so the default is to create one clean account and mark all three as duplicates, flagged for a reviewer. Locations on the website but not in the CRM become creates. Bellhaven accounts missing from the website become `Needs Review` with a note; for Sandusky the note cites the Millstone record at the same address.

Every proposal shows the website and CRM evidence side by side and the exact JSON that will be written. Nothing is written until a person approves it, and the default dry-run mode simulates even approved writes. Proposals carry a fingerprint of their source data, so re-running sync does not bring back decided items unless the data changed.

Result on the live data: 35 locations, 121 CRM accounts, 16 confident matches, 27 proposals.

## AI tool usage

I used AI coding agents to run a read-only audit of the website and CRM sandbox, scaffold the scraper, matcher, FastAPI/SQLite review app, and mocked-CRM test suite, and draft the documentation. No LLM runs inside the sync pipeline itself: matching and SOP classification are deterministic Python, so every decision is auditable and reproducible. I checked the edge cases directly against the live read-only data, including the home-page Findlay link, the two CHOW accounts against the boundary accounts that have revenue but no AR, the four false-positive name traps, the Kettering three-way duplicate, and Sandusky's overlap with Millstone. Every proposal is reviewed in the app before any write is applied.

## What I would build next

- Pull CRM contacts so the administrator name can corroborate matches and be shown in the evidence.
- Store before/after snapshots of each written account so an approved change can be reviewed or reversed.
- Add a scheduled sync that emails the pending count, still without auto-writing.
- Track proposal aging, so items left pending for weeks get surfaced.
