# Audit & Edge Cases

Source: read-only audit of the Bellhaven website and CRM sandbox (Dec 22, 2026), reproduced by this repo's matcher on Dec 23, 2026. Inputs: 35 website locations, 121 CRM accounts. Bellhaven parent: `0015QAPLGS3FVYEEEM`.

## Summary

| Bucket | Count |
|---|---|
| Confident matches (no-op) | 16 |
| Field/name fix, same Bellhaven parent | 9 |
| CHOW split | 2 |
| Direct re-parent | 3 |
| Duplicate losing copies | 5 |
| Kettering 3-way consolidation | 1 (create 1 + mark 3) |
| Create (missing from CRM) | 4 |
| Bellhaven children missing from website | 3 |
| **Proposals** | **27** |

## All 35 website locations

| # | Website location | Address | Found via | CRM account(s) | Classification |
|---|---|---|---|---|---|
| 1 | Bellhaven of Maplewood | 210 Orchard Lane, Maplewood OH 44280 | directory | 001L3LGR6W69J8DYYV | Confident match (no-op) |
| 2 | Bellhaven of New Carlisle | 875 Elm Street, New Carlisle OH 45344 | directory | 001AQGPZ5G5VRES536 | Confident match (no-op) |
| 3 | Bellhaven of Wooster | 2301 Cleveland Road, Wooster OH 44691 | directory | 001W5G121A7SMRP58M | Confident match (no-op) |
| 4 | Bellhaven Terrace of Akron | 55 Ridgewood Avenue, Akron OH 44313 | directory | 0019Y4J61ZBG4R00CD | Confident match (no-op) |
| 5 | Bellhaven of Saline | 980 W Michigan Ave, Saline MI 48176 | directory | 001MVVAPY6U5TVYRC4 | Confident match (no-op) |
| 6 | Bellhaven of Goshen | 1610 College Ave, Goshen IN 46526 | directory | 001JQER1RMYKNRLNME | Confident match (no-op) |
| 7 | Bellhaven of Meadville | 341 Chestnut St, Meadville PA 16335 | directory | 001KC1NG7EZDEKKA3T | Confident match (no-op) |
| 8 | Bellhaven of Defiance | 700 Carpenter Rd, Defiance OH 43512 | directory | 001R4PXTUD9R6FNN8V | Confident match (no-op) |
| 9 | Bellhaven Woods of Toledo | 4850 NW Sylvania Ave, Toledo OH 43623 | directory | 0014DHACE6WQU3RMM5 | Confident match (no-op) |
| 10 | Bellhaven of Marion | 199 Barks Rd W, Marion OH 43302 | directory | 0015L38R1Z5947ZZP7 | Confident match (no-op) |
| 11 | Bellhaven of Kalamazoo | 3222 Gull Rd, Kalamazoo MI 49048 | directory | 001NSHWKQD0YJLPQ20 | Confident match (no-op) |
| 12 | Bellhaven Court of Altoona | 1125 Logan Blvd, Altoona PA 16602 | directory | 0011D2P3CWSHMF81C8 | Confident match (no-op) |
| 13 | Bellhaven Rehabilitation & Nursing of Grove City | 3985 Broadway, Grove City OH 43123 | directory | 001TZCSTBZFM6K5BGN | Field fix: name "Bellhaven Rehab and Nursing of Grove City" → "Bellhaven Rehabilitation & Nursing of Grove City" |
| 14 | Bellhaven at Sycamore Ridge | 7420 Sycamore Ridge Dr, Miamisburg OH 45342 | directory | 00191H7JR16471SZ34 | Field fix: name "Bellhaven of Sycamore Ridge" → "Bellhaven at Sycamore Ridge" |
| 15 | The Arbors at Bellhaven - Dayton | 2210 Salem Ave, Dayton OH 45406 | directory | 0010KJFP601YNTZVDA | Field fix: name "Arbors at Bellhaven Dayton" → "The Arbors at Bellhaven - Dayton" |
| 16 | Bellhaven Healthcare Centre of Ashland | 1631 Claremont Ave, Ashland OH 44805 | directory | 001RJ0D7Z5MAZN5HX5 | Field fix: name "Bellhaven Health Care Center of Ashland" → "Bellhaven Healthcare Centre of Ashland" |
| 17 | Bellhaven of Port Clinton | 1420 Harbor Point Dr, Port Clinton OH 43452 | directory | 001UELXDAKFRKB8932, 001JD2MWRA74LTSN24 | Confident match (no-op); Duplicate losing copy → survivor 001UELXDAKFRKB8932 |
| 18 | Bellhaven Shores of Erie | 4930 W Lake Rd, Erie PA 16505 | directory | 001CVBBCSDM7YHN220, 001BLYF02K97SZLZHH | Confident match (no-op); Duplicate losing copy → survivor 001CVBBCSDM7YHN220 |
| 19 | Bellhaven of Kettering | 3313 Wilmington Pike, Kettering OH 45429 | directory | 0016KTS1UAWBRXS09J, 001B7XZAA3AFALS9GP, 001WR41PYNWXCAE2X4 | Kettering 3-way |
| 20 | Bellhaven Gardens of Monroe | 750 Stewart Rd, Monroe MI 48162 | directory | 001U1750VLVJAGG1S5, 0011AB44D05WLA9HTX, 00159PL81N38KM4FHM | Confident match (no-op); Duplicate losing copy → survivor 001U1750VLVJAGG1S5; Duplicate losing copy → survivor 001U1750VLVJAGG1S5 |
| 21 | Bellhaven of Tiffin | 45 St Lawrence Dr, Tiffin OH 44883 | directory | 001U6RW32TY0WSXZZB | CHOW split |
| 22 | Bellhaven of Marietta | 805 Colegate Dr, Marietta OH 45750 | directory | 001A34WFSUYHCRBLFT | CHOW split |
| 23 | Bellhaven Crossings of Lima | 3115 N Cole St, Lima OH 45801 | directory | 001LGFPBJY4N9MB6KL | Re-parent |
| 24 | Bellhaven of Zanesville | 2680 Maple Ave, Zanesville OH 43701 | directory | 001H1JMVZWP46D5VUF | Re-parent |
| 25 | Bellhaven of Chagrin Falls | 150 River St, Chagrin Falls OH 44022 | directory | 001RJU1X4NBWC1Q0G7 | Field fix: name "Riverbend Manor Care Center" → "Bellhaven of Chagrin Falls" |
| 26 | Bellhaven Willow Creek | 8060 Willow Creek Ln, Portage MI 49024 | directory | 0017MN2JYAJBDS8WQZ | Field fix: name "Sunny Acres Retirement Home" → "Bellhaven Willow Creek" |
| 27 | Bellhaven of Ashtabula | 3156 W Prospect Rd, Ashtabula OH 44004 | directory | 001NXP9X46CWEPSLSV | Field fix: billing_street "PO Box 517" → "3156 W Prospect Rd" |
| 28 | Bellhaven of Owosso | 1120 W Main St, Owosso MI 48867 | directory | 001EGU7BMJ942ZTRE6, 001QU150PM4Z15UA71 | Confident match (no-op); Duplicate losing copy → survivor 001EGU7BMJ942ZTRE6 |
| 29 | Bellhaven of Portsmouth | 2222 Gallia St, Portsmouth OH 45662 | directory | 001CF3LDWVRGL09P4F | Field fix: billing_zip "45626" → "45662" |
| 30 | Bellhaven of Batavia | 2000 Hospital Dr, Batavia OH 45103 | directory | — | Create (missing from CRM) |
| 31 | Bellhaven at Union Square | 118 Union Square Dr, New Albany OH 43054 | directory | — | Create (missing from CRM) |
| 32 | Bellhaven of Carlisle | 640 Walnut Bottom Rd, Carlisle PA 17015 | directory | — | Create (missing from CRM) |
| 33 | Amberly Manor | 4390 Darrow Rd, Hudson OH 44236 | directory | — | Create (missing from CRM) |
| 34 | Bellhaven of Chesterton | 1250 NW Franklin Street, Chesterton IN 46304 | directory | 0013NUZQHQUEZ8DXEG | Field fix: name "Chesterton Senior Commons" → "Bellhaven of Chesterton" |
| 35 | Bellhaven Meadows of Findlay | 1800 N Blanchard St, Findlay OH 45840 | **home page only** | 001UKEFGADQ8YCZ4YM | Re-parent |

## CRM edge cases

### CHOW billing triggers (lifetime revenue > 0 AND outstanding AR > 0)

| Location | Old account | Current parent | Revenue / AR |
|---|---|---|---|
| Bellhaven of Marietta | `001A34WFSUYHCRBLFT` | Cedar Trail Communities | $51,250 / $3,800 |
| Bellhaven of Tiffin | `001U6RW32TY0WSXZZB` | Cedar Trail Communities | $84,000 / $12,400 |

SOP applied: POST a new account under Bellhaven, then PATCH the old account with only `chow_current_account = <new id>` and a note. The old account's `parent_id` and `status` are left as they are, so its billing history stays intact.

### Direct re-parents (not both > 0)

| Location | Account | Current parent | Revenue / AR | Extra change |
|---|---|---|---|---|
| Bellhaven Crossings of Lima | `001LGFPBJY4N9MB6KL` | Harborview Care Group | $47,000 / $0 | — |
| Bellhaven Meadows of Findlay | `001UKEFGADQ8YCZ4YM` | none (orphan) | $22,000 / $0 | — |
| Bellhaven of Zanesville | `001H1JMVZWP46D5VUF` | Cedar Trail Communities | $0 / $0 | rename "Cedar Trail of Zanesville" → "Bellhaven of Zanesville" |

Lima and Findlay have revenue but zero AR, so they are re-parented directly rather than split.

### Duplicates

| Location | Survivor (Bellhaven) | Losing copy | Losing copy parent |
|---|---|---|---|
| Owosso | `001EGU7BMJ942ZTRE6` | `001QU150PM4Z15UA71` "Bellhaven of Owosso" (1120 West Main Street) | Bellhaven |
| Monroe | `001U1750VLVJAGG1S5` | `0011AB44D05WLA9HTX` "Cedar Trail of Monroe" | Cedar Trail |
| Monroe | `001U1750VLVJAGG1S5` | `00159PL81N38KM4FHM` "Monroe Gardens Care Center" | Harborview |
| Port Clinton | `001UELXDAKFRKB8932` | `001JD2MWRA74LTSN24` "Harborview Nursing & Rehab of Port Clinton" | Harborview |
| Erie | `001CVBBCSDM7YHN220` | `001BLYF02K97SZLZHH` "Harborview Shores of Erie" | Harborview |

Each losing copy is PATCHed with `duplicate_of_account = survivor`, `status = Inactive`, and a note. Losing copies are not re-parented. All are $0 / $0. For Owosso, both copies are under Bellhaven with the same name; the survivor is the one whose phone matches the website and whose street is written the same way.

### Kettering 3-way duplicate (3313 Wilmington Pike, Kettering OH 45429)

| Account | Name | Parent | Revenue / AR |
|---|---|---|---|
| `0016KTS1UAWBRXS09J` | Kettering Nursing & Rehabilitation | none | $0 / $0 |
| `001WR41PYNWXCAE2X4` | Kettering Care Centre | Harborview | $0 / $0 |
| `001B7XZAA3AFALS9GP` | Kettering Senior Campus | Cedar Trail | $0 / $0 |

None is under Bellhaven. Default proposal: create "Bellhaven of Kettering" under Bellhaven, then mark all three `duplicate_of_account = <new id>`, `Inactive`, with a note. The UI flags this as needing a reviewer decision. The alternative is to re-parent and rename one legacy record and mark the other two duplicate.

### Missing from CRM (create under Bellhaven)

| Website location | Address | Trap avoided |
|---|---|---|
| Amberly Manor | 4390 Darrow Rd, Hudson OH 44236 | CRM "Amberly Manor" `0015D74ZLRY810RGY5`, Colorado Springs CO |
| Bellhaven at Union Square | 118 Union Square Dr, New Albany OH 43054 | "Union Square Senior Living" `001GNU41AVXZRLLJ9P`, 240 Market St |
| Bellhaven of Batavia | 2000 Hospital Dr, Batavia OH 45103 | no candidate |
| Bellhaven of Carlisle | 640 Walnut Bottom Rd, Carlisle PA 17015 | "Bellhaven of New Carlisle" `001AQGPZ5G5VRES536`, OH |

### Bellhaven children missing from the website

| Account | Name | Revenue / AR | Proposal |
|---|---|---|---|
| `00116ETS45BL7DTQP7` | Bellhaven Care Center of Alliance | $0 / $0 | `Needs Review` + note (possibly closed or divested) |
| `0016PVXH4B25HWR7QE` | Bellhaven of Coldwater | $0 / $0 | `Needs Review` + note |
| `001SXSF4ELF0Z2LGDM` | Bellhaven of Sandusky | $130,000 / $5,200 | `Needs Review` + note citing "Millstone Care of Sandusky" `0017JP8Z1UQ763BVK3` at the same address (2715 Columbus Ave); likely transferred. Billing history exists, so it is not inactivated |

`Needs Review` is a confirmed valid status. If the API still returns 422, the proposal is marked failed, the exact validation error is shown, and a note-only fallback can be approved.

### False-positive traps (must not match)

| Trap | Why it looks similar | Guard that blocks it |
|---|---|---|
| Amberly Manor `0015D74ZLRY810RGY5` | identical name | different state and city (CO vs OH) |
| Bellhaven of New Carlisle `001AQGPZ5G5VRES536` | name similarity to Bellhaven of Carlisle | different city, state, street |
| Union Square Senior Living `001GNU41AVXZRLLJ9P` | same city, "Union Square" in name | different street (240 Market St vs 118 Union Square Dr) |
| Maplewood Senior Care Center `0019M1Z45PGV2DJ971` | same city and ZIP, "Maplewood" in name | different street (431 Main St vs 210 Orchard Ln) |

### Other normalization notes

- Findlay appears only in the home-page notice. A directory-only scraper would miss it and wrongly flag the CRM Findlay account as missing from the website.
- Ashtabula's CRM billing street is "PO Box 517"; matched on name + city + ZIP, then the street is proposed as a fix.
- Portsmouth ZIP 45626 vs 45662: street matches, ZIP is proposed as a fix.
- Street spelling drift (St/Street, Ave/Avenue, W/West, NW/Northwest, Pk/Pike) is normalized and never proposed as a change.
- Legacy names under the Bellhaven parent (Riverbend Manor, Chesterton Senior Commons, Sunny Acres) are resolved by address.
