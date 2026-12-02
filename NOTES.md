# NOTES

National county layer of FHFA house price appreciation: what I built, the decisions that most affect the numbers,
what the layer can't tell an analyst, the Part 4 answers, and how I used AI.

**How to read the repo:** `src/` rebuilds every output (`python -m src.part1` … `src.part4`). `notebooks/` holds the
exploration that led to each decision, kept on purpose so the reasoning is visible. Numbers below come from those notebooks.

**Guiding principle:** as the data person, be as thorough and honest as possible about what each number is and how
far to trust it, and hand the product team clear labels. They decide what customers see and how to tell the story.

---

## Summary

**The five decisions that most affect the numbers**
1. **Fill blanks with a ZIP + neighbouring-county blend, chosen by backtest** — and only where it beats a naive guess. Below that cut-off values stay blank. ([Part 2](#3-part-2-fewer-blanks))
2. **Every value carries a confidence label** (`published` / `high` / `medium`), with tiers set from measured error, plus the ZIP coverage behind each estimate. ([Part 2](#confidence-tiers-how-much-to-trust-each-estimate))
3. **Connecticut mapped from old counties to planning regions** through towns; checked against FHFA's own later figures (0.26–0.28 pp error). ([Part 2](#connecticut))
4. **A release is "published" on FHFA's "Last updated" date**, which drives `hpi_as_of` / `layer_as_of`. ([Part 3](#5-part-3-release-history))
5. **Part 4 uses 5-year growth, not 1-year change**, and tests for clusters on FHFA's own values only — the 1-year change re-ranks completely every year, and our estimates would manufacture clustering. ([Part 4](#6-part-4-answers))

**Headline answers (2026 release, 2020–2025)**
- Fastest 5-year growth: small, mostly rural counties — Harrison County MO (18.9%/yr), St. Clair County MO, Adams County ID, Essex County VT, Perry County TN.
- Hot spots: Southern Appalachia (TN, GA, NC, KY), Michigan, Northern New England, the northern Mountain West. Cold spots: the Gulf Coast (LA, MS, AR, TX), California/Nevada, Mississippi/Alabama.
- Each FHFA release is a new version of the full series, and values for earlier years usually differ between versions (98,789 of 102,710 county-years), so compare releases on growth, not index levels.

---

## Contents
- [How I read the README](#how-i-read-the-readme)
1. [Data I started from](#1-data-i-started-from)
2. [Part 1: the county layer](#2-part-1-the-county-layer)
3. [Part 2: fewer blanks](#3-part-2-fewer-blanks)
4. [Data dictionary](#4-data-dictionary) (incl. [definitions and calculations](#definitions-and-calculations))
5. [Part 3: release history](#5-part-3-release-history)
6. [Part 4: answers](#6-part-4-answers)
7. [What the layer can't tell an analyst](#7-what-the-layer-cant-tell-an-analyst)
8. [What I chose to do and what I left out](#8-what-i-chose-to-do-and-what-i-left-out)
9. [Running and maintaining](#9-running-and-maintaining)
10. [How I used AI](#10-how-i-used-ai)
- [Appendix: backtest tables](#appendix-backtest-tables)

---

## How I read the README

The README is deliberately brief and says "if something is unclear, decide, write down why, and keep going." These are the places where it allowed more than one reading, what I chose, and why. Each part's notebook opens with the same table.

**Part 1**

| README says | Readings considered | Chosen | Why |
| --- | --- | --- | --- |
| "appreciation over the **latest year**" | newest year in any data vs. newest year in the release being built | newest year **in the release being built** (`L`: 2024 by default, 2025 for `next_release`) | the command takes a release folder, so the layer must describe that release |
| "over the **last five years**" | `L−4`→`L` (five data points) vs. `L−5`→`L` (five years of growth) | `L−5`→`L`, as compound growth per year | five full years of change; `L−4` covers only four |
| "a county layer for the **50 states and DC**" | FHFA's county list vs. the Census boundary file | the **boundary file's 3,144 counties**, FHFA joined onto them | the public test checks exactly the boundary set; FHFA's list has gaps and old CT codes |
| "`status`: `published` when the value is FHFA's own; other values are yours" | a few ad-hoc labels vs. a fixed, documented vocabulary | a fixed vocabulary (first version, then revised in Part 2) | web developers and analysts need values they can rely on |
| "**for use on a web map**" | just write a GeoJSON vs. make it genuinely web-ready | ≤ 8 MB, RFC 7946, no gaps/overlaps **verified by code**; one layout, `null` for missing | the README's size and topology rules, plus what makes a layer easy to style |

**Part 2**

| README says | Readings considered | Chosen | Why |
| --- | --- | --- | --- |
| "**Fewer blank counties**" | fill as many as possible vs. fill only what we can defend | fill only where an estimate **beats a naive guess**, label every value, leave the rest blank | on a map an estimate looks as real as an FHFA figure; trust matters more than count |
| extra files in `data/` (ZIP index, ZIP–county file, housing units, CT crosswalk) with no instructions | use one source vs. use each where it helps | each file has one job: ZIP signal, ZIP–county overlap, housing weights, CT mapping | together they give the best estimate; each choice was tested |
| (nothing on how good an estimate must be) | judge by feel vs. measure it | a **backtest** on published counties; tiers from measured skill | a threshold you can defend with numbers |
| "other `status` values are yours" | one generic `estimated` vs. say which value was estimated | `status` names which value is estimated; per-value confidence and ZIP coverage | two values per county can differ in quality; analysts need to see which |

**Part 3**

| README says | Readings considered | Chosen | Why |
| --- | --- | --- | --- |
| "**Release history**" | keep full snapshots per release vs. one current table + a change log | **full snapshots**, side by side, keyed by publication date | the README asks for values "as published" and the layer "as it was"; snapshots answer that directly |
| "newest release **published** on or before `d`" | FHFA's "Last updated" date vs. archive-capture / retrieval dates in `SOURCES.md` | FHFA's **"Last updated"** date | that's when FHFA published it; the others are when files were collected |
| "running it twice **changes nothing**" | same contents afterwards vs. no rows written at all | **no rows written** on a rerun (and same contents, proven) | the stricter reading satisfies both |
| "the **two most recent** releases" | by load order vs. by publication date | by **publication date** | loading an older release later mustn't change the comparison |
| views return "**at least**" given columns | exactly those columns vs. add what an analyst needs | add `change_type`, `pct_change`, names, release dates; include added/removed rows | "what changed" includes new years and CT's switch, clearly labelled |

**Part 4**

| README says | Readings considered | Chosen | Why |
| --- | --- | --- | --- |
| "Which counties **appreciated the most**?" | 1-year change vs. 5-year growth vs. total growth | **5-year growth per year** (`hpi_cagr_5y_pct`) | the 1-year top 50 shares 0 counties with the previous year's; the 5-year measure is stable |
| (no release given; `src.part4` takes no folder) | the default release vs. the newest loaded release | the **newest release in PostGIS**, printed and written into the CSVs | analysts want the latest data; Part 3 already stores it |
| "one row per county in it" | rank every county with a value vs. only reliable values | rank **`published` + `high`** only | medium estimates and blanks would be ranked with false precision |
| "Where are the **clusters** of high and low appreciation?" | groups of similar values (e.g. k-means) vs. statistically significant **spatial** hot and cold spots | **Local Moran's I** hot/cold spots, on FHFA's own values, p < 0.05 plus an FDR flag | clusters should be places on the map and more than chance; estimates would fake similarity |
| `clusters.csv` with `geoid` and `cluster` | only tested counties vs. every county | **all 3,144**, untested ones explicitly labelled | a web map can join it without missing rows |

---

## 1. Data I started from

Before writing any pipeline code I profiled every input file, because most of the decisions below fall out of what the data does.

| Finding | Why it matters |
| --- | --- |
| Two FHFA releases: "Last updated" **2025-03-25** (data through 2024) and **2026-03-31** (data through 2025). | "Latest year" must come from the file, not be hard-coded. Part 3 needs both. |
| FHFA's `Annual Change (%)` matches the % change in `HPI` to within 0.02 pp. No duplicate county-years, no gaps inside any series. | The county file is internally consistent; metrics can be computed from `HPI` as the README defines them. |
| **Connecticut changed geography.** The 2024 boundaries use 9 planning regions (09110–09190). The 2025 release still reports the 8 old counties (09001–09015); the 2026 release uses planning regions. | In the default release CT has no direct match at all. The Census CT crosswalk is the tool to fix it (Part 2). |
| 78 FHFA county names differ from Census names, all cosmetic: truncated to 15 characters ("Newport News Ci"), "Saint" vs "St.", missing punctuation ("Obrien"). No state mismatches. | Join on FIPS only; take `name` from Census. |
| 365 boundary counties are not in the 2025 FHFA file; another 158 are in it but blank in the needed years. | The size of the Part 2 problem. |
| Two repo files arrived as `gitignore.txt` and `sql/gitkeep.txt`. | A browser-download artifact (dot-files get renamed). Renamed to `.gitignore` and `sql/.gitkeep` in the first commit. |

---

## 2. Part 1: the county layer

### Decisions that affect the numbers

- **Latest year = the max year in the release file** (2024 by default, 2025 for `next_release`). `python -m src.part1 data/fhfa/next_release` therefore shifts every metric by a year, as it should.
- **Metrics from `HPI`, not `Annual Change (%)`.** They agree within rounding, but the README defines both metrics on `HPI`.
  - `hpi_yoy_pct = (HPI[L] / HPI[L-1] − 1) × 100`
  - `hpi_cagr_5y_pct = ((HPI[L] / HPI[L-5])^(1/5) − 1) × 100`
- **5-year base = L−5** (five annual steps of growth). Rejected L−4, which only covers four years of growth.
- **The boundary file is the spine.** FHFA is left-joined onto the 3,144 counties of the 50 states + DC, so the layer always has exactly one feature per boundary county. FHFA rows that match no 2024 county (CT's old counties in the 2025 release) don't appear in Part 1.
- **No filling in Part 1.** A missing endpoint year means a blank value; Part 2 deals with blanks.
- **Both files in EPSG:4326** so parquet and GeoJSON agree.

### Making the GeoJSON web-ready (≤ 8 MB, no gaps or overlaps)

- The full-resolution layer is ~16 MB as parquet and far over 8 MB as GeoJSON, so it has to be simplified.
- **Rejected: simplifying each county on its own** (`gdf.simplify`). Neighbours end up with different versions of their shared border, opening slivers and overlaps.
- **Chosen: `shapely.coverage_simplify`**, which simplifies all counties together so shared borders stay identical.
- **Coordinates are rounded pointwise to a 1e-5° grid** (~1 m). My first version used the default rounding mode, which repairs each polygon independently; the validation check caught that it broke the shared border of three Louisiana parishes (St. Martin, Iberia, Assumption). Pointwise rounding moves only coordinates, so a vertex shared by two neighbours lands on the same point in both.
- **The tolerance is picked by the code, not by hand:** the smallest of a few candidates whose output is ≤ 7.5 MB (headroom under 8 MB), has no invalid polygons, and is still a valid coverage. My first hand-picked value (0.002°) produced 12.3 MB; automating it removed that failure mode. Final: **0.005° → 6.74 MB** with the full Part 2 column set (0.004° was enough before the extra columns).
- Written with GDAL's RFC 7946 option: lon/lat, no `crs` member.

### Status in Part 1 — and why it changed

My first Part 1 version used `published` / `partial` / `suppressed` / `not_in_release`. Part 2 showed that one label was
mixing two questions: *where did this value come from?* and *why is it blank?* I split them (Part 2 below): `status`
now says where values came from, and `in_fhfa_release` says whether FHFA lists the county at all. Part 1 writes the same
12 columns as Part 2 and only ever produces `published` or `no_data`. The commit history shows this change on its own.

---

## 3. Part 2: fewer blanks

### The size of the problem (2025 release)

599 counties lack the 1-year value and 525 lack the 5-year value. ZIP data covers them poorly: in the typical blank
county the ZIPs that have FHFA data hold only ~15% of its housing, often a single ZIP. Neighbouring counties with data
exist for 557 of the 599.

### How I chose the method: a backtest

I wanted the statistically best option, not the most convenient one. So I hid each **published** county value,
estimated it with each candidate method, and measured how far off it was (mean absolute error, MAE, in percentage points).
The naive baseline is the median of published counties in the same state.

Candidates:
1. **ZIP, weighted by housing units** — FHFA's ZIP index; each ZIP weighted by its housing units (ACS) × the share of its land inside the county (2020 relationship file).
2. **ZIP, weighted by land area only.**
3. **Neighbouring counties** sharing a border, weighted by housing units (published neighbours only, so estimates never feed other estimates).
4. **State median** (baseline).
5. **Blend:** `zip_share × ZIP estimate + (1 − zip_share) × neighbour estimate`, where `zip_share` is the share of the county's housing in ZIPs with data.

The blend is best or tied-best in every coverage band, and below a certain ZIP coverage **nothing beats the
state median** (full tables in the [appendix](#appendix-backtest-tables)).

**Chosen: the blend.** Rejected: land-weighted ZIPs (worse everywhere); neighbours or state median alone (worse wherever
ZIPs exist); averaging ZIP index *levels* (each ZIP's index has its own base year, so only growth rates can be averaged);
filling from the county's own other years (FHFA's notes say their values never borrow from another year, and a blank
latest year can't be bridged); spatial regression / kriging (little to gain over the blend given the noise, too costly for the time box).

### Confidence tiers: how much to trust each estimate

My first idea was a single "low confidence" flag. But if we label some values as low confidence, it's only fair to
label all of them, so analysts and the product team can interpret every number the same way. So every value gets a
confidence label, and the tiers are derived from the backtest rather than chosen by feel.

**Skill** = `1 − blend error / state-median error`: the share of the naive guess's error the blend removes.
0 = no better than guessing the state median. Skill by coverage band was flat at ~0 below 20% coverage for both metrics,
then rose: for the 1-year value it reaches 0.25 at 40–50% and 0.56 at 90%+; for the 5-year value it jumps to ~0.3 at
20–30% and 0.75 at 90%+.

Rules: **high** = removes ≥ 50% of the baseline's error, **medium** = 25–50%, below that = **not filled**.
Cut-offs rounded so they don't chase noise in small bands:

| Confidence | 1-year value | 5-year value |
| --- | --- | --- |
| `published` | FHFA's own figure | FHFA's own figure |
| `high` | ZIP coverage ≥ 90%, or CT crosswalk | ZIP coverage ≥ 70%, or CT crosswalk |
| `medium` | 40–90% | 20–70% |
| left blank | < 40%, or no estimate possible | < 20%, or no estimate possible |

There is no "low" tier because the data doesn't support one: for the 1-year value, 20–40% coverage gives only 3–5% skill.

Typical error per tier (backtest, 2025 release; MAE / 90th percentile of absolute error, pp):

| Tier | 1-year | 5-year |
| --- | --- | --- |
| `high` | 0.95 / 2.2 | 0.32 / 0.75 |
| `medium` | 2.55 / 5.8 | 0.84 / 1.8 |
| would-be "not filled" | 7.30 / 15.9 (skill −0.01) | 1.99 / 4.7 (skill −0.01) |

The tiers hold on the 2026 release (1-year high 0.88, medium 2.35; 5-year high 0.30, medium 0.80). One honest caveat:
on the 2026 release, 5-year values below the cut-off showed slight skill (0.13) — still under the 0.25 bar, but it
shows the threshold is a judgement call.

### Values below the cut-off stay blank

This was a deliberate trade-off against the literal goal of "fewer blanks". Below the cut-off an estimate is no better
than guessing the state median, and on a colour-coded map a filled number looks exactly as real as a published one.
A blank with an honest status is more useful to an analyst than a confident-looking guess.

### Connecticut

When a release still reports CT's old counties, each planning region gets the housing-weighted average of the old
counties its towns came from (Census town crosswalk + ACS town housing units; 7 of 9 regions span more than one old county).
**Validation:** compared with the planning-region figures FHFA itself published in the 2026 release for the same year,
the crosswalk misses by **0.26 pp (1-year) and 0.28 pp (5-year)** on average, part of which is FHFA's own revisions.
Confidence `high`. Applied only when a release uses the old codes; the 2026 release doesn't need it.

### Result (2025 release)

| | 1-year | 5-year |
| --- | --- | --- |
| Blank after Part 1 | 599 | 525 |
| Filled: CT crosswalk | 9 | 9 |
| Filled: high | 3 | 17 |
| Filled: medium | 44 | 65 |
| Still blank | 543 | 434 |

Published values are never changed (checked in code). 8 counties have no bordering county at all (island counties
such as Hawaii's and Nantucket); they can only be filled from ZIPs.

### Designing the columns for the people who use them

I wanted every column easy to understand and easy for web developers to use:
- **`status` stays one column** (the README defines it and fixes `published`). Splitting it into several columns would make the file bigger, not smaller (GeoJSON repeats every column name in every feature); geometry is > 95% of the file.
- I first drafted 10 status values spelling out every combination; that was too many. The final rule is simpler: **`status` names which values are estimated, and a null value means blank** — 6 values. It still says whether the 1-year or the 5-year value (or both) was estimated, which I wanted visible.
- **Per-value confidence and ZIP coverage columns** support the labelling: anyone can see *why* a value is `medium`.
- `data_year` and `in_fhfa_release` answer questions an analyst will ask ("as of when?", "does FHFA cover this county at all?").
- Fixed vocabularies in lowercase snake_case, `null` for missing (never `""`, `0`, `NaN`), identical columns in parquet and GeoJSON.

---

## 4. Data dictionary

| Column | Type | Meaning |
| --- | --- | --- |
| `geoid` | text (5) | County FIPS from the 2024 Census boundary file. Text, so leading zeros survive. |
| `name` | text | Census name with suffix (`NAMELSAD`) |
| `state` | text (2) | USPS code |
| `data_year` | integer | Latest year in the FHFA release; both values end in this year |
| `hpi_yoy_pct` | number / null | % change in FHFA `HPI`, `data_year − 1` → `data_year` (5.2 = 5.2%) |
| `hpi_cagr_5y_pct` | number / null | Compound annual growth of `HPI`, `data_year − 5` → `data_year`, in % |
| `status` | text | Which values are estimated (below) |
| `yoy_confidence` | text / null | `published`, `high`, `medium`; null when the value is blank |
| `cagr_5y_confidence` | text / null | Same, for the 5-year value |
| `yoy_zip_coverage_pct` | number / null | Only for estimated 1-year values: % of the county's housing units in ZIPs with FHFA data |
| `cagr_5y_zip_coverage_pct` | number / null | Same, for the 5-year value (can differ: it needs ZIP data for different years) |
| `in_fhfa_release` | boolean | Whether FHFA's county file lists this county code at all |

| `status` | Meaning |
| --- | --- |
| `published` | Every non-blank value is FHFA's own |
| `estimated_yoy` | The 1-year value is our estimate |
| `estimated_cagr_5y` | The 5-year value is our estimate |
| `estimated_both` | Both values are our estimates |
| `ct_crosswalk` | Both values from CT's old counties via the town crosswalk |
| `no_data` | Both values blank |

Confidence tiers and their typical errors: see [Part 2](#confidence-tiers-how-much-to-trust-each-estimate).

**Styling hint for the web map:** colour by the value column; use the confidence column for hatching or reduced opacity on estimates.

---

### Definitions and calculations

Every number in the layer and in these notes comes from one of the definitions below. Notation: `L` = latest year in
the release (= `data_year`); `pp` = percentage points.

**Appreciation (Parts 1–2, and the Part 4 measure)**

| Term | Definition |
| --- | --- |
| HPI | FHFA's `HPI` column: a county's house price index, = 100 in its first recorded year. Nominal (not inflation-adjusted), not seasonally adjusted, annual. |
| `L` / `data_year` | The maximum `year` in the release's county file (2024 for the 2025 release, 2025 for the 2026 release). |
| `hpi_yoy_pct` | `(HPI[L] / HPI[L−1] − 1) × 100`. Blank if either year is blank or missing. |
| `hpi_cagr_5y_pct` | `((HPI[L] / HPI[L−5]) ^ (1/5) − 1) × 100` — compound growth **per year**, in %. Blank if either endpoint is blank or the series starts after `L−5`. |
| "Appreciation" in Part 4 | `hpi_cagr_5y_pct`. Example: 18.9% means the index grew as if by 18.9% every year for five years (≈ 2.4× in total). |

**Filling blanks (Part 2)**

| Term | Definition |
| --- | --- |
| ZIP growth | The same two formulas applied to each ZIP's `HPI` in FHFA's ZIP file, with the same `L` (the code checks the ZIP and county files end in the same year). FHFA ZIPs are matched to Census ZCTAs by code (100% matched). |
| ZIP → county weight | `w(z,c) = housing_units(z) × land_in_c(z) / land_total(z)`. Housing units = ACS 2020–2024 table B25001 for ZCTA `z`; land areas from the 2020 ZCTA–county relationship file. |
| ZIP estimate | For county `c` and one metric: `Σ w(z,c) · growth(z) / Σ w(z,c)` over the ZIPs in `c` that have a value for that metric. Growth rates are averaged, never index levels. |
| ZIP coverage (`*_zip_coverage_pct`) | `Σ w(z,c)` over ZIPs with a value for the metric `/ Σ w(z,c)` over all ZIPs in `c`, × 100, rounded to 0.1. It can differ between the two metrics: the 1-year value needs ZIP data for `L` and `L−1`, the 5-year value for `L` and `L−5`. |
| Neighbours | Counties in the 2024 boundary file that share a border **line** of positive length (touching at a single corner doesn't count). Used in Parts 2 and 4. |
| Neighbour estimate | `Σ HU(n) · value(n) / Σ HU(n)` over neighbours `n` with a **published** value; `HU` = ACS county housing units. Estimates never feed other estimates. |
| Blend | If both exist: `zip_cov × ZIP estimate + (1 − zip_cov) × neighbour estimate`, with `zip_cov` as a fraction (0–1). If only one exists, that one. |
| Confidence tier | `high` if ZIP coverage ≥ the high cut-off, `medium` if ≥ the medium cut-off (both inclusive), otherwise the value stays blank. Cut-offs: 1-year 90% / 40%, 5-year 70% / 20%. |
| CT crosswalk | For planning region `r`: `Σ HU(t) · value(old county of t) / Σ HU(t)` over the towns `t` in `r`; `HU(t)` = ACS county-subdivision housing units. Confidence `high`. |
| Order of preference | Published FHFA value → CT crosswalk → blend (only at `medium` or better) → blank. |

**Backtest and tiers (Part 2)**

| Term | Definition |
| --- | --- |
| Error | `estimate − FHFA's published value`, in pp, for a county whose published value was hidden. |
| MAE | Mean absolute error: average of `|error|`. |
| p90 | 90th percentile of `|error|`: 9 in 10 estimates are within this. |
| Bias, RMSE | Mean of `error`; square root of the mean of `error²`. |
| Baseline | Median of the published values of counties in the same state (including the county itself, which flatters the baseline). |
| Skill | `1 − MAE(blend) / MAE(baseline)`, computed on the same counties. 0 = no better than the baseline; 0.5 = half its error removed. `high` = skill ≥ 0.5, `medium` = 0.25–0.5. |

**Release history (Part 3)**

| Term | Definition |
| --- | --- |
| `release_date` | The date on the release's "Last updated: …" line. |
| Release used for date `d` | The release with the largest `release_date` that is ≤ `d`. None if `d` is before the first release. |
| `change_type` | `revised` = the county-year is in both releases with different values; `added` = only in the newer; `removed` = only in the older. Identical rows are excluded (two blanks count as identical). |
| `pct_change` | `(new_hpi / old_hpi − 1) × 100`. |
| Growth difference between releases | `growth_new(y) − growth_old(y)` in pp, where `growth(y) = (HPI[y] / HPI[y−1] − 1) × 100` within each release. Unaffected by re-basing. |
| Re-basing | FHFA changes a county's first year, so its whole index is rescaled; every year's level changes by the same proportion while growth barely moves. |
| Status change | A county whose `status` differs between the two newest releases. |

**Rankings and clusters (Part 4)**

| Term | Definition |
| --- | --- |
| Rankable | `cagr_5y_confidence` is `published` or `high` (includes the CT crosswalk). |
| `rank` | `1 + number of rankable counties with a strictly higher value`: ties share a rank. Rows are ordered by rank, then `geoid`. |
| Rank correlation | Spearman correlation between two rankings (1 = same order, 0 = unrelated, negative = reversed). |
| Top-50 overlap | Number of counties in both top-50 lists. "After revision" compares the same year's value computed from each release; "with the previous year" compares values ending in `L` and in `L−1` within one release. |
| Tested counties | Counties with a published 5-year value or a CT crosswalk value, excluding counties with no tested neighbour (islands). |
| Weights | For county `i` with `k` tested neighbours, each neighbour gets weight `1/k` (row-standardised); everyone else 0. |
| Global Moran's I | One number for the whole map: 0 = no spatial pattern, toward 1 = neighbours strongly alike. Computed by `esda.Moran` with the same weights (999 permutations). |
| Local Moran's I | `z = (y − mean) / standard deviation` over tested counties; `lag(i) = Σ weight(i,j) · z(j)` (the neighbours' average); `I(i) = (n − 1) · z(i) · lag(i) / Σ z²`. Matches `esda.Moran_Local`, checked by hand for one county. |
| Quadrant | `high_high`: `z > 0` and `lag > 0`; `low_low`: both `< 0`; `high_low`: `z > 0`, `lag < 0`; `low_high`: `z < 0`, `lag > 0`. |
| p-value | Permutation test: the county's value is held fixed and the other values are randomly reassigned to its neighbours 9,999 times (seed 42); p = (number of shuffles at least as extreme + 1) / 10,000 (`esda`'s `p_sim`). |
| `cluster` | The quadrant if `p < 0.05`, else `not_significant`; `no_neighbours` for islands; `not_analysed` for counties not tested. |
| `significant_fdr` | Benjamini–Hochberg at 5%: sort all `m` p-values (`m` = tested counties); cutoff = the largest `p(k)` with `p(k) ≤ 0.05 · k / m`; true if `p ≤ cutoff` and the county has a cluster label. Cutoff in the final run: 0.0074, matching `esda.fdr`. |
| Region | A group of tested counties with the same cluster label linked through shared borders (connected components). Region growth = simple average of its counties; region housing units = sum. |
| Housing units | ACS 2020–2024 5-year table B25001, total housing units. |

**Geometry**

| Term | Definition |
| --- | --- |
| Simplification tolerance | In degrees of longitude/latitude: 0.005° ≈ 0.5 km. Chosen by code as the smallest candidate giving ≤ 7.5 MB, no invalid shapes and no gaps or overlaps. |
| Coordinate grid | 1e-5° (about 1 m); coordinates are rounded to it one by one ("pointwise"). |

---

## 5. Part 3: release history

### How I read Part 3

Each FHFA release is a **complete point-in-time snapshot**, and the database keeps every snapshot whole, side by side,
tagged by its publication date. That supports two uses:
- **One snapshot in isolation:** `hpi_as_of(d)` / `layer_as_of(d)` return the entire release current on date `d`,
  with nothing mixed in from other releases. This matches the README's wording: values "as published", the layer "as
  it was for that release".
- **Comparing snapshots:** `hpi_revisions` / `status_changes` show what changed between the two newest releases.

The comparison is built from the snapshots rather than replacing them. Rejected: one current table plus a log of
changes. Rebuilding any past snapshot would then mean replaying changes, and because ~96% of rows differ between FHFA's
releases, keeping full snapshots costs almost nothing extra while keeping every query simple.

### Decisions

- **A release's publication date is FHFA's "Last updated" date** (2025-03-25, 2026-03-31). `hpi_as_of(d)` compares `d` against it. Rejected: the Internet Archive capture and retrieval dates in `SOURCES.md` — those are when the files were collected, not published.
- **Schema (4 tables):** `releases`; `fhfa_county_hpi` (FHFA's values exactly as published, keyed by release + FIPS + year); `counties` (geometry stored once); `county_layer` (our Part 2 layer per release). Every release is kept side by side rather than overwritten, so the history is queryable.
- **FHFA's raw table keeps FHFA's own codes** and has no foreign key to `counties`: in the 2025 release CT uses codes that don't exist in the 2024 boundaries, and a key there would reject FHFA's own data.
- **Allowed values enforced by the database** (`CHECK` constraints on `status` and confidence).
- **"Running twice changes nothing":** each release loads in one transaction; rows are inserted or, if the key exists, updated **only when a value actually differs**; rows no longer in the source are removed. Verified: the second load changed 0 rows and every table's fingerprint (row count + hash) was identical.
- **`hpi_as_of` / `layer_as_of`** return nothing for a date before the first release; the publication day itself counts (tested on 2025-01-01, both release dates, the day before the second release, and today).
- **`hpi_revisions`** lists every county-year that differs between the two most recent releases, including rows only one release has, with `change_type` (`revised` / `added` / `removed`) and `pct_change`. **`status_changes`** does the same for our status. Both return nothing until two releases are loaded.
- **Local setup note:** the `postgis/postgis` image has no ARM build. On Apple-silicon Macs start it with `DOCKER_DEFAULT_PLATFORM=linux/amd64 docker compose up -d` (I didn't change `docker-compose.yml`, since graders use it).

### What the release history shows

- **Each release is a full new version of the series:** 98,789 of the 102,710 county-years present in both versions have a different value. 3,542 rows were added (the new year 2025, and CT's planning regions) and 584 removed (CT's old counties).
- Typical level revisions are ~0.5–0.9% and largest for recent years. The maximum is ~65% **in every year**, which is the signature of a county whose index was re-based (FHFA moved its first year, rescaling the whole series), not of a real revision.
- So growth is the better lens: year-over-year growth was revised by ~0.4 pp on average for older years and ~1.3 pp for 2023–2024, because recent years receive the most new data.
- Status changed for 156 counties between releases: 71 went `no_data` → `published` (FHFA now has enough sales), 44 went `published` → `no_data`, and CT's 9 regions went `ct_crosswalk` → `published`.

---

## 6. Part 4: answers

Data: newest release loaded (2026-03-31, 5-year growth 2020–2025), read from PostGIS.

### Which measure? 5-year growth, not 1-year change

| Test (published counties) | 1-year | 5-year |
| --- | --- | --- |
| Rank correlation after FHFA's revision, same year | 0.92 | 0.98 |
| Top-50 counties still top-50 after revision | 35/50 | 42/50 |
| Rank correlation with the previous year | **−0.17** | 0.82 |
| Top-50 counties also top-50 the previous year | **0/50** | 20/50 |
| Spatial clustering (global Moran's I) | **0.08** | 0.62 |
| Clusters surviving a false-discovery correction | **0** | 93 |

The 1-year leaders change completely every year and barely cluster in space, so it can't support "who appreciated
most" or "where are the clusters". (Exploration on the 2025 release; the final run on the 2026 release gives Moran's I = 0.59.)

### Which counties appreciated the most?

`output/rankings.csv` ranks **2,687 counties** whose 5-year value is FHFA's own or a `high`-confidence estimate
(2,674 published, 13 high). Left out: 405 with no 5-year value and 52 `medium` estimates — not ranked with false precision.

| Rank | County | 5-yr growth / yr | Housing units |
| --- | --- | --- | --- |
| 1 | Harrison County, MO | 18.9% | 4,008 |
| 2 | St. Clair County, MO | 16.7% | 5,290 |
| 3 | Adams County, ID | 16.6% | 2,674 |
| 4 | Essex County, VT | 16.5% | 4,952 |
| 5 | Perry County, TN | 16.1% | 4,866 |
| 6 | Macon County, GA | 15.8% | 5,135 |
| 7 | Gilliam County, OR | 15.5% | 1,138 |
| 8 | Iron County, MO | 15.5% | 4,682 |
| 9 | Deer Lodge County, MT | 15.3% | 5,540 |
| 10 | Nance County, NE | 15.1% | 1,606 |

The top is dominated by **small counties**: the top 100 have a median of ~7,900 housing units vs ~15,900 for all ranked
counties, and they concentrate in TN (17), MI (16), GA (10) and ID (8). Small counties have few sales, so their exact
rank is less certain than a big county's. The bottom of the ranking is dominated by Louisiana (incl. Orleans Parish),
West Virginia and west Texas.

### Where are the clusters of high and low appreciation?

**Method:** Local Moran's I (LISA) with `esda`/`libpysal`: for each county, is it *and* its neighbours similarly high or
low, beyond what random shuffling of values produces (9,999 permutations, fixed seed)? Neighbours = counties sharing a border.

- **Only FHFA's own values** (+ CT crosswalk) go into the test. Part 2 estimates are partly built from neighbouring counties; including them would make neighbours look more alike than they are — circular evidence for clustering.
- **Two significance levels, both reported** in `output/clusters.csv`: `cluster` at p < 0.05 per county (the standard LISA map) and `significant_fdr` for counties that also survive a Benjamini–Hochberg false-discovery-rate correction at 5%. With ~2,700 tests, p < 0.05 alone would flag ~135 counties on a purely random map; the FDR caps the expected share of false alarms among flagged counties. Our cutoff (p ≤ 0.0074) matches `esda.fdr` exactly.
- **I also checked one county's statistic by hand** against `esda` (Autauga: 0.4242 both), to be sure what the library computes.
- `clusters.csv` has all 3,144 counties so a map can join it directly; untested counties are labelled `not_analysed` (no FHFA value) or `no_neighbours` (16 counties with no analysed neighbour, e.g. Hawaii, several Alaska boroughs, Nantucket).
- Rejected: Getis-Ord Gi* (only hot/cold, no outliers); regionalisation such as SKATER (answers "split the map into k regions", a different question); k-means on values (ignores geography).

Counts: 436 hot-spot (`high_high`), 390 cold-spot (`low_low`), 29 `high_low`, 28 `low_high` counties at p < 0.05;
**394 survive the FDR** (193 hot, 187 cold, 7 + 7 outliers).

Grouping touching counties with the same label into regions (FDR-significant, largest first):

| Hot spots | Counties | Avg growth / yr |
| --- | --- | --- |
| Southern Appalachia: TN, GA, NC, KY | 71 | 11.4% |
| Michigan | 22 | 11.9% |
| Northern New England: ME, NH, VT | 21 | 11.7% |
| Mountain West: MT, ID, OR | 19 | 11.3% |

| Cold spots | Counties | Avg growth / yr |
| --- | --- | --- |
| Gulf Coast: LA, MS, AR, TX | 68 | 4.8% |
| California / Nevada | 30 | 5.3% |
| Mississippi / Alabama | 25 | 5.3% |

At p < 0.05 the Southern Appalachia hot spot widens to 175 counties (~6 million homes), and further cold spots appear
in Iowa/Illinois and West Virginia/Kentucky/Ohio.

**The story in one paragraph:** over 2020–2025 the fastest sustained growth came from smaller, often rural or amenity
areas — Southern Appalachia, the northern Mountain West, Northern New England and Michigan. The largest slow-growth
regions are the Gulf Coast and much of California and Nevada; the California/Nevada cold spot covers ~5 million homes
in just 30 counties, so it matters to many customers even though it looks small on the map.

### Suggested wording for clients (for the product team to adapt)

- *Ranking:* "Counties ranked by how fast home prices grew per year over the last five years. We only rank counties where the figure is FHFA's own or a well-supported estimate."
- *Hot spot / cold spot:* "A group of neighbouring counties that all grew faster (slower) than the national picture — more than you'd expect by chance."
- *Outlier:* "A county moving against its neighbourhood — worth a closer look."
- *Confidence:* "strongly supported" = FDR-significant; "suggestive" = p < 0.05 only.
- *Caveat:* "Small counties can jump around because they have few sales; a single year on its own is too noisy to rank."

---

## 7. What the layer can't tell an analyst

- **It's FHFA's index, with FHFA's limits:** repeat sales and appraisals on Fannie Mae / Freddie Mac mortgages only (no cash sales, no jumbo loans), nominal (not inflation-adjusted), annual, and labelled *developmental* by FHFA.
- **Not price levels or affordability.** An index of 300 in one county and 150 in another says nothing about which is more expensive; each county's index starts at 100 in its own first year.
- **The 1-year change in small counties is mostly noise.** Even FHFA's published figures there rest on few sales, and neither ZIPs nor neighbours predict them.
- **Estimates are not FHFA figures.** `status` and the confidence columns say which values are ours and how far to trust them.
- **Values differ between releases even when nothing happened:** each FHFA release is a new version of the whole series, with the largest differences in recent years, and occasionally a county's series is re-based. Compare releases on growth, not index levels.
- **Blanks are concentrated in rural counties** (TX, KS, NE, the Dakotas, Alaska), so national summaries over-represent places with more sales.
- **No within-county detail** (a county's growth can hide very different neighbourhoods), and no causes — the layer says where prices grew, not why.
- **ZIP-based estimates rest on approximations:** FHFA ZIP codes are matched to Census ZCTAs (all matched, but they're not identical concepts), and a ZIP's housing is split across counties by land share because there's no ZIP-by-county housing table.

---

## 8. What I chose to do and what I left out

**Chose to do:** go deep on the decisions that most affect the numbers and keep everything else simple; profile every input before building; make each part's key decision evidence-based (backtest for
filling, stability and clustering tests for Part 4); keep the exploration notebooks so the reasoning is visible; and
commit in the order things actually happened (Part 1, Part 2, then the Part 1 change that Part 2 caused, Part 3, Part 4).

**Left out, and what I'd do next:**
- **Shrinking small counties towards their state average before ranking** (empirical Bayes). The fairest treatment of noisy small samples, but FHFA publishes no sample sizes, so reliability would have to be guessed from housing units.
- **Spatial regression or kriging** for filling blanks.
- **Automatic detection of re-based series** in the revision views (the ~65% rows), so analysts aren't alarmed by them.
- **Per-release confidence cut-offs**: the tiers were set on the 2025 release and checked, not re-fitted, on 2026.
- **Tests beyond the public contract checks** for Parts 2–4 (the notebooks and scripts contain inline consistency checks instead).

---

## 9. Running and maintaining

**From scratch**
```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
docker compose up -d          # Apple-silicon Mac: DOCKER_DEFAULT_PLATFORM=linux/amd64 docker compose up -d
python -m src.part1           # layer for data/fhfa (FHFA values only)
python -m src.part2           # same files, blanks filled where the backtest supports it
python -m src.part3           # build + load data/fhfa into PostGIS
python -m src.part3 data/fhfa/next_release
python -m src.part4           # rankings.csv + clusters.csv from the newest loaded release
pytest                        # public format checks (run after src.part1 or src.part2)
```
Reading the two FHFA ZIP workbooks is the slowest step (about a minute each).

**Adding a new FHFA release:** put its two workbooks in a new folder and run `python -m src.part3 <folder>`. Nothing in
the schema, functions or views changes: `hpi_as_of` / `layer_as_of` pick it up by date, and the revision views
automatically compare the newest two releases. Part 4 then uses it on its next run.

**What would break, and where it's caught**
- *FHFA changes the sheet layout* (header row, column names): the loaders read a fixed header row and column names, so they fail loudly rather than silently mis-reading.
- *County and ZIP files end in different years:* asserted before any metric is computed.
- *Census redraws counties:* the layer follows the boundary file; FHFA codes that stop matching show up as `in_fhfa_release = false` and in `hpi_revisions` as added/removed rows.
- *Output drifts from the contract:* the build checks column order, allowed values, null rules, that published values are never overwritten, file size, coverage validity and RFC 7946, before and after writing.
- *Confidence cut-offs* were set on the 2025 release and checked on 2026; a materially different release should rerun the backtest in `notebooks/part2.ipynb`.

---

## 10. How I used AI

I used Claude throughout as a pair: to profile files, draft code and notebooks, run checks, and explain methods
(PostGIS and SQL, Local Moran's I, false discovery rates) so I could make the calls myself. I worked notebook-first so I
could run and inspect each step cell by cell before anything went into `src/`. Every number in these notes comes from
code I ran and checked.

Decisions that were mine, often changing what the AI proposed:
- Asked for the filling method to be chosen on statistical grounds across all options, which led to the backtest.
- Chose to leave below-cut-off values blank (and document why) rather than fill them to reduce blanks.
- Wanted the status to show which value (1-year or 5-year) was estimated, then cut the AI's 10-value status list down because it was too much for users.
- Put the data dictionary in NOTES.md to follow the README rather than adding a separate file.
- Required the Part 4 notebook to install its own dependencies so anyone can run it.
- Chose to report both p < 0.05 and FDR significance, with the product team deciding what customers see.

We worked collaboratively, but the calls were mine.

**One place I overruled it:** Claude proposed flagging only the weakest estimates with a single `low_confidence`
status. I rejected that: if some values are labelled low-confidence, every value should carry a label, so analysts and
the product team can read all of them the same way. That became the confidence-tier system, with tiers derived from the
backtest, a confidence column for each value, and the ZIP coverage that supports each label.

---

## Appendix: backtest tables

Part 2 backtest on the 2025 release: each published county value hidden, estimated, and compared with FHFA's figure.

Overall MAE (pp):

| Method | 1-year | 5-year |
| --- | --- | --- |
| ZIP (housing-weighted) | 2.62 | 0.53 |
| ZIP (land-weighted) | 3.05 | 0.63 |
| Neighbours | 4.00 | 1.03 |
| State median | 3.71 | 1.20 |
| **Blend** | **2.59** | 0.55 |

Error by ZIP coverage tells the real story — the blend is best or tied-best in every band, and below a certain coverage
**nothing beats the state median**:

| ZIP coverage | 1-yr blend | 1-yr state median | 5-yr blend | 5-yr state median |
| --- | --- | --- | --- | --- |
| none | 9.13 | 8.78 | 1.85 | 1.84 |
| 0–20% | ~8.0 | ~7.8 | ~2.1 | ~2.1 |
| 40–50% | 4.08 | 5.47 | 1.00 | 1.44 |
| 70–80% | 2.11 | 3.55 | 0.48 | 1.31 |
| 90–100% | 0.95 | 2.14 | 0.25 | 0.99 |
