# Phase 17B: the as-of dataset builder, and what the real snapshots showed

Task 17B of [ADR-0031](../adr/0031-define-phase-17-offline-evaluation-against-real-outcomes.md). Written 2026-11-24.
This note records what was built, the first run of it on the user's own public KEV, NVD, and EPSS snapshots, and the
two findings that change how the baselines must be built. It contains aggregate counts of **public** data only: no
CVE identifier, no network observation, and nothing from Phase 18.

## 1. What was built

`backend/app/realeval/`, standard library plus `app.publicdata` (ADR-0031 D8), 69 tests:

| Module | What it does |
|---|---|
| `records.py` | The values: a CVE's usable facts, a cohort member's features (no KEV field), an origin's dataset, the inputs (snapshot hashes, KEV catalog version), the constants of the decided definition |
| `asof.py` | Origins every 30 days (a step shorter than the cohort window is refused); the cohort window; the last origin whose horizon is mature; the EPSS snapshot on or before the origin (never a later file; "not computed" when none is within 31 days); the development/holdout split with a gap of the horizon, and a holdout that is refused unless the call says it is the final evaluation |
| `dataset.py` | The cohort (published in the 30 days before T, not Rejected, not on KEV at T), the label (KEV `dateAdded` in `(T, T + 90 days]`) kept in a set apart from the features, the exclusion counts, and a record of each skipped origin |
| `leakage.py` | The denied list, a check on every feature name, and the **label-leak scan** over raw NVD pages |
| `diagnostics.py` | **Coverage by label**: how often each optional feature is present among positives and among negatives |
| `sources.py` | The snapshot readers: hash-checked through the existing loader, the newest copy of each CVE wins, the raw pages for the leak scan, the EPSS library |

Leakage rules with a test in 17B: **L1** (denied fields, feature names, the scan, the label kept apart), **L2** (a
snapshot dated after the origin is never opened), **L3** (the gap before the holdout), **L4** (disjoint cohorts, a step
shorter than the window refused), **L6** (a tampered snapshot is refused), **L7** (the holdout refusal), **L9** (the KEV
catalog version is recorded), **L10** (exclusion counts). **L5** (never pooling EPSS across model versions) and **L8**
(choices made on development origins only) are about reporting and running, so 17D enforces and tests them; the builder
carries each origin's EPSS model version.

## 2. The first run on the real snapshots

KEV catalog 2026.11.20 (1,790 entries), 430,678 NVD CVEs from 218 pages, one EPSS file (2026-11-22, model v2026.06.15).
The build takes about four minutes, nearly all of it reading the NVD pages.

- **41 origins built, 3 skipped** (their 90-day horizon runs past the catalog's release date).
- **Cohorts:** about 2,200 to 2,700 CVEs per origin in 2023, about 3,000 to 5,000 in 2024 and 2025, rising to 11,000 at
  the latest origin, which follows the rise in new CVEs per month.
- **Positives: 164 in total** (159,278 cohort CVEs, a rate of about 0.10 percent), **between 0 and 12 per origin**.
- **Exclusions per origin:** 5 to 19 CVEs already on KEV at the origin, and from 21 to 783 Rejected CVEs.
- **EPSS:** every origin reports "no snapshot on or before the origin", as it must with a single 2026 file. The EPSS
  baseline cannot be computed until the history exists (ADR-0031 D9).
- **The leak scan** (1,790 KEV CVEs, 428,888 others) finds exactly five leaking paths, all now on the denied list: the four
  `cisa*` fields (present on every KEV CVE and no other) and the reference tag **"US Government Resource"** (present on
  every KEV CVE and on 2.9 percent of the others). **No unexplained leak remains.**

## 3. Finding 1: the first scan missed a leak, and the rule is now a ratio

The scan as first written flagged a path only if at most 1 percent of the other CVEs carry it. The reference tag above is on
every KEV CVE and on 2.9 percent of the rest, so it slipped through, although a ranking that used it would read the
label almost perfectly. `find_leaks` now also flags a path at least **20 times** as common on KEV CVEs as on the others.
The three weaker near-misses (the advisory tags, and a version-bound field, on 60 to 85 percent of KEV CVEs and 28 to 42
percent of the others) are ordinary fields and are not flagged.

## 4. Finding 2: missing data is itself a leak

Coverage by label, pooled over the 41 origins:

| | CVSS v3.1 score present | Vendor present |
|---|---|---|
| Positives (164) | 100 percent | 100 percent |
| Negatives (159,114) | 95.3 percent | 71.1 percent |
| Negatives, origins from 2025-07 | 92.4 percent | **59.5 percent** |

Every positive has a score and a vendor; many negatives do not. NVD analyzes the CVEs that enter KEV promptly, and the
evaluation reads NVD's **current** record, so whether NVD has analyzed a CVE yet predicts the label on its own. A baseline
that ranks a CVE with a missing value **below** every CVE with a value would be partly ranking by that. ADR-0031 D5 says
exactly that for the vendor prior ("a CVE with no vendor ranks below the rest"), and the CVSS baseline has the same weakness
on a smaller scale. This is a stronger form of the current-state caveat in D3 and it needs an explicit rule.

**Proposed rule (for the user to decide; an amendment to ADR-0031 D3 and D5):**
1. A baseline never ranks a CVE by the **absence** of a feature. A CVE with a missing value takes the cohort's neutral
   score for that baseline (the median of the CVEs that have a value, ties broken by CVE id), so missingness neither helps nor
   hurts it.
2. Every result is reported **twice**: on the whole cohort (with rule 1), and on the **subset where the feature is present**,
   where the comparison is like with like.
3. Every report carries `coverage_by_label` (built in 17B) for every optional feature, per period and per EPSS version, and
   says plainly when the gap between positives and negatives exceeds 10 percentage points.

## 5. Finding 3: the positive count is lower than the ADR's context said

ADR-0031 Context 3 and the design note give "about 25 to 35 positives per quarter" for the decided definition. Those figures came
from a different sequence of origins (CVEs counted if they were positive at **any** origin). With origins every 30 days and
disjoint cohorts, the builder finds about **12 per quarter** (164 in all). The cause is the definition, not an error: a CVE that
KEV adds within days of publication is usually already listed by the origin date (which is up to 30 days after publication), so it
is excluded as "not yet exploited" and is not a positive. Per-origin results will have wide intervals (0 to 12 positives), as
the ADR anticipated, and the pooled count is 164. The ADR's Context text should be corrected by an amendment; this note holds
the measured figures until then.

## 6. Limits

The dataset's CVSS score and vendor are NVD's current values (D3). The vendor is read from configuration CPE names, which only
about half of the newest CVEs have. Nothing here has ranked anything: no baseline has been run, and the EPSS baseline waits for
the archive (D9). The leak scan checks field paths and reference tags; it cannot see a leak inside a field's **value** except
for tags. The real run used one machine's snapshots and is not part of the test suite (it needs the data); the tests use
invented records.

## 7. What 17C and 17D need from this

17C implements the baselines under the missing-value rule in section 4 (once decided), and 17D prints `coverage_by_label` in
every report, runs the leak scan before any evaluation and refuses to run if it finds an unexplained leak, enforces L5 and
L8, and reports the two views of section 4 rule 2.
