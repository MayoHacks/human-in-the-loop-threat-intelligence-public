# Phase 17 closeout: offline evaluation against real outcomes

Written 2026-11-25 (17E). Defined by [ADR-0031](../adr/0031-define-phase-17-offline-evaluation-against-real-outcomes.md).
This note records what was built, the leakage-rule coverage, the exit criteria, the results of the development runs
and of the single holdout run, the three review passes, and where the build differs from the ADR's wording.

> This evaluation measures agreement with the CISA Known Exploited Vulnerabilities (KEV) catalog only. KEV is
> incomplete and is shaped by what is publicly known and chosen for listing, so a CVE that is not on it was not
> necessarily unexploited. An EPSS score is a model output, not an observed outcome. NVD fields are NVD's current
> values and can carry later edits, and whether NVD has analyzed a CVE is itself related to whether it later appears
> on KEV; the coverage tables show how much. The data come from public sources, each under its own terms (see the data
> notice below). No result here validates operational use, a decision, or any action; this is decision-support
> research for a human analyst.

The data notice for NVD, KEV, and EPSS is in [`docs/data-notices.md`](../data-notices.md) and appears whole in every
report the runner writes. The numbers below are aggregates only; no per-CVE row, identifier, or description is in this
note or in any result file.

## 1. What was built

| Item | Outcome | Pull request |
|---|---|---|
| ADR-0031 | Proposed, then accepted by the user's merge | #184 |
| 17A | ADR amendments, the EPSS archive as a gated source, the fixed disclosure | #186 |
| 17B | The as-of dataset builder, the label-leak scan, coverage by label | #185 |
| 17C | The four baselines and the metrics, under the missing-value rule | #187, notes #188 |
| 17B-gate | The fetcher approves one dated archive file; the gate recorded as passed | #189 |
| 17D | The runner command, result files, and report (Codex) | #190 |
| 17E | The one holdout run (frozen, once), review fixes, this note | #191, #192, this PR |

No scoring, assessment, dashboard, API route, migration, or dependency changed. The only importer of `app.realeval`
outside the package is the one command (`backend/scripts/run_real_evaluation.py`), pinned by an architecture test.

## 2. Inputs and result hashes (public data; none is committed)

- KEV catalog version `2026.11.20` (1,790 entries), SHA-256 `12c9ca4c...fe50`.
- NVD: 218 pages (428,888 CVEs scanned for leaks), ordered-pages digest `6f925c5c...5190`.
- EPSS: 87 dated snapshots, from 2023-03-07 to 2026-11-22, including a file dated on each origin day; model versions
  `v2023.03.01`, `v2025.03.14`, and `v2026.06.15` appear.
- Development result hash `14c59726093bcd5ca85e9290ce107b633b3a85653acbd5cc167f5d3801e0de55`. A second run on the same
  snapshots, from the merged code, reproduced it exactly.
- Holdout result hash `5195f69020f04046fd7e2db9e3171b5577fbee7e8ade33c9b8c576b37e0c3793`, evaluated once on 2026-11-25
  against that frozen development result (same snapshots, seed, and harness version are checked before any holdout
  label is used). The marker file `holdout-evaluated.json` records the use.
- The results live in the git-ignored `backend/.local-evaluation/` on the user's machine.

## 3. The leakage rules, each with its test

| Rule | Covered by (backend/tests/unit/realeval unless noted) |
|---|---|
| L1 label never enters a feature | `test_leakage` (denied fields, planted leaking field fails the scan, a reference tag only on KEV CVEs is a leak, the US-Government-Resource tag denied); `test_dataset` (`no feature reads kev`); `test_baselines` (flipping the labels leaves every ranking unchanged) |
| L2 as-of | `test_asof` (a snapshot after the origin is never used; lag limit); `test_dataset` (a later EPSS file is never opened); `test_baselines` (the vendor prior uses only what was known at the origin) |
| L3 time order with a gap | `test_asof` (holdout is the last origins; development keeps a gap of the horizon); the runner applies the same gap to every horizon, with a test |
| L4 grouping | `test_asof` (a step shorter than the cohort is refused); `test_dataset` (no CVE in two cohorts); `test_runner` (vendor-grouped sensitivity run) |
| L5 EPSS versions | `test_baselines` (runs are grouped by model version, never pooled across one); `test_runner` (EPSS `pooled` is none) |
| L6 snapshot integrity | `test_sources` (a changed snapshot is refused; ordered page digest); `test_runner` (a changed snapshot or edited frozen result refuses the holdout) |
| L7 holdout once | `test_asof` (refused unless final); `test_runner` (once only; marker before scoring; second refusal; race path; not reachable from the public evaluator; marker at the results root; needs a frozen result) |
| L8 selection on validation only | By construction (k, seeds, thresholds, and the bootstrap are fixed constants) and one behavioural test: changing the reserved holdout labels leaves the development result hash unchanged (`test_runner`). The test audit judges that this is the strongest test available |
| L9 KEV version | `test_dataset` and `test_sources` (the catalog version is recorded in every result) |
| L10 exclusions | `test_dataset` (already on KEV, rejected, counted); exclusion counts are in every result |

Also tested: the label-leak scan fails closed when it cannot be evaluated (no pages, no KEV matches, page-count
mismatch), and the planted-leak case stops the run before any dataset is built.

## 4. Exit criteria (ADR-0031 D13)

- Every L1 to L10 has a passing test, and the scan fails on a planted leaking field: **met** (section 3).
- A run on the same snapshots reproduces the same result hash: **met**. Every report shows its period, horizon,
  positive and cohort counts, snapshot hashes, catalog version, exclusion counts, coverage, the fixed disclosure, and
  the whole data notice: **met** (the report and a test pin the text).
- The four baselines are measured on the development origins; the vendor-grouped, per-version, and horizon
  sensitivity runs are reported; the holdout is evaluated once: **met**. No minimum lift was required.
- The EPSS baseline is computed from archive snapshots, and the D9 gate is recorded as passed: **met** (2026-11-25).
- No scoring, assessment, dashboard, API, migration, or dependency change, no committed real data, and the synthetic
  evaluation and its tests unchanged: **met** (checked by the architecture and safety reviews).

## 5. Results: development origins

Cohort: CVEs published in the 30 days before each origin (every 30 days from 2023-05-01), not Rejected, not on KEV at
the origin. Label: added to KEV within the horizon. Pooled over the development origins; "lift" is precision over the
cohort's own positive rate; intervals are 95% calendar-quarter block bootstrap intervals (1,000 resamples).

**90-day horizon (the primary), 33 origins, 106,868 cohort CVEs, 112 positives (0.105 percent):**

| Baseline | Origins | Positives | Lift@100 (interval) | Lift@100, feature present | Recall@500 | Average precision |
|---|---|---|---|---|---|---|
| Random | 33 | 112 | 1.4 (0.3 to 2.8) | 1.4 | 15% | 0.003 |
| CVSS only | 33 | 112 | 6.1 (4.3 to 8.1) | 5.9 | 56% | 0.017 |
| Vendor prior | 33 | 112 | 7.5 (5.2 to 10.1) | 5.8 | 63% | 0.040 |
| EPSS, model v2023.03.01 | 23 | 70 | 6.3 (3.0 to 11.6) | 6.2 | 31% | 0.106 |
| EPSS, model v2025.03.14 | 10 | 42 | 7.4 (3.0 to 14.3) | 7.4 | 60% | 0.059 |

EPSS is never pooled across model versions, so its two rows describe different origins and cannot be added or
compared with the others as one number.

**Sensitivity (development origins, lift@100):**

| Horizon | Origins | Positives | Random | CVSS | Vendor prior | EPSS v2023.03.01 | EPSS v2025.03.14 |
|---|---|---|---|---|---|---|---|
| 30 days | 35 | 75 | 1.3 | 6.2 | 9.3 | 8.4 | 4.9 |
| 90 days | 33 | 112 | 1.4 | 6.1 | 7.5 | 6.3 | 7.4 |
| 180 days | 30 | 133 | 1.2 | 6.2 | 7.9 | 6.8 | 8.2 |

**Coverage by label (90 days).** CVSS v3.1 is present for all positives and 96% of other CVEs. EPSS is present for all
positives and 99% of the others (a file dated on each origin day removes the earlier staleness gap). **Vendors are
present for all positives but only 77% of the others, a gap above 10 points that the report flags**, so the vendor
prior's whole-cohort lift (7.5) is higher than its lift on the CVEs that have a vendor (5.8); the rule that missing
values take a neutral score, never the bottom rank, keeps this from becoming a shortcut, but the gap is a property of
the data and is why both views are shown.

## 6. Results: the holdout (evaluated once)

The six reserved origins, 2026-03-16 through 2026-08-13, 90-day horizon: 43,132 cohort CVEs, 41 positives (0.095
percent). The six origins fall in only two or three calendar quarters, and the EPSS model changes inside the window (v4 to
v5, 2026-06-15), so the intervals are wide, one EPSS row has no interval, and every figure rests on 41 positives.

| Baseline | Origins | Positives | Lift@100 (interval) | Lift@100, feature present | Recall@500 | Average precision |
|---|---|---|---|---|---|---|
| Random | 6 | 41 | 1.8 (0.0 to 3.4) | 1.8 | 15% | 0.003 |
| CVSS only | 6 | 41 | 12.3 (10.2 to 13.8) | 11.5 | 37% | 0.029 |
| Vendor prior | 6 | 41 | 14.0 (0.0 to 25.5) | 8.2 | 49% | 0.021 |
| EPSS, model v2025.03.14 | 4 | 23 | 13.4 (12.8 to 13.8) | 13.4 | 44% | 0.023 |
| EPSS, model v2026.06.15 | 2 | 18 | 10.2 (no interval) | 10.2 | 22% | 0.026 |

What this does and does not say:

- **All three non-random baselines beat the random floor on the holdout as they did on development.** That agrees
  across the two periods.
- **Their order is not stable.** On development the vendor prior led on lift and EPSS on average precision; on the
  holdout CVSS has the best average precision and the three lifts are within each other's intervals. With 41 positives
  and six origins the data do not separate them, and nothing here supports choosing one.
- **The holdout lifts are higher than the development lifts for every baseline, including random (1.8 against 1.4).**
  The holdout cohorts are smaller and the interval for random reaches zero, so part of the difference is noise; it is
  not evidence that the baselines improved.
- **The vendor prior's holdout lift falls from 14.0 to 8.2 on the CVEs that have a vendor, and vendors are present for
  only 59% of the other CVEs in the holdout (the gap is flagged).** Its headline figure leans on the neutral score
  given to the CVEs without a vendor, and its interval spans 0 to 25.5.
- **The v2026.06.15 EPSS row has two origins and no interval.** It is reported as short, as the ADR anticipated.
- The holdout was not used to change anything; no figure was retained or discarded after it was seen.

## 7. The three review passes 

| Pass | Result | Disposition |
|---|---|---|
| Architecture | Consistent on boundaries and the import graph; found stale documentation and places where the ADR says more than was built | Source register and roadmap corrected; the ADR items below recorded here; the ADR header and amendment edit waits for the user |
| Test audit | No blocking gaps; four recommendations | Added: holdout used up before scoring, the race path, the holdout labels do not change the development result (L8); removed a vacuous assertion |
| Safety and scope | Pass with warnings | Fixed: the source register contradiction, the archive path now ties the year folder to the file date; recorded below: the holdout guard is a code-level discipline, not tamper-proof |

Codex's pull-request reviews also found and had fixed: the holdout shared across horizons (a real leak of reserved
origins into the 30- and 180-day development runs), a leak scan that could pass vacuously, an output directory that
was not confined, a Markdown table broken by the coverage warning, holdout scoring reachable around its guard, and a
once-only marker that depended on the output folder (#190, #191).

## 8. Where the build differs from the ADR's wording

- **D10 owned files.** 17B also owns `sources.py` and `diagnostics.py`; 17C was built by Claude at the user's direction
  (the ADR lists Codex); 17E touched the 17D files to add the holdout mode, which D4 requires ("the runner refuses it
  otherwise") but D10 did not list.
- **D7.** The results directory can be changed by environment variable or option, but only to a path inside
  `backend/.local-evaluation/`; the ADR text does not record that narrowing.
- **D8.** The architecture test does not assert "no API route serves results"; that holds because nothing outside the
  one command imports the package.
- **The holdout mechanism** (frozen-result check by hash, marker file at the results root, written before the first
  holdout label is used) goes beyond D4's sentence but is its intent. Deleting the marker resets it; that is a
  decision for the user, to be recorded, not a thing the code prevents.
- **The EPSS sample.** The ADR planned about 45 monthly files; the evaluation uses a file dated on each origin day
  (plus the monthly files fetched first), because a monthly file can predate a CVE published in the weeks before an
  origin and left EPSS present for only about a fifth of the positives. This changed the EPSS rows from near random
  (lift 0.8 and 2.0) to the values above, which is why the EPSS result must be read as a result of this sampling.
- **The ADR text.** Its header still reads "planned" and its amendment "proposed". Updating them is an ADR edit and
  waits for the user.

## 9. Limits that stand

- KEV agreement only; KEV is a sample of what is publicly known. A negative is "not known to be exploited by then".
- CVSS and vendor data are NVD's current values, not the values at each origin (D3); edits after the origin can leak
  or distort. The disclosure says so and the coverage tables show how large the vendor gap is.
- The development set has 112 positives at 90 days and the holdout 41. The intervals are wide. No baseline is shown to
  beat another, and no result supports operational use.
- The rolling origins are 30 days apart and their label windows overlap; the block bootstrap by quarter and the gap
  between development and holdout limit but do not remove the dependence between neighbouring origins.
- No trained model was built or compared (D5). Whether a learned model would improve on these baselines is a later
  question with its own ADR (D12).

## 10. Closure

Phase 17 was **closed by the user on 2026-11-25**, after the closeout note and the ADR record (#193, #194) were merged.
Remaining notes, none of which reopens the phase:

- The ADR header and amendment text were corrected in #194, as section 8 anticipated.
- The holdout is used. Any later evaluation (a learned model, a wider window, the whole-backlog population) needs a new
  holdout and its own ADR; deleting `holdout-evaluated.json` to reuse this one would be a user decision to record, not a
  routine step.
- Optional: run the existing EPSS fetch monthly to keep the archive current.
