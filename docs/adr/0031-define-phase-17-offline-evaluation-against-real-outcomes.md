# 0031. Define Phase 17: offline evaluation of vulnerability prioritization against real outcomes

## Status

**Accepted** by the user on 2026-11-24, by merging PR #184 (see "Acceptance record"). It was proposed by Claude the
same day, from the decisions the user recorded on 2026-11-22 (see "Origin"). Acceptance is a scope decision that
authorizes 17A and 17B (D10) and nothing else. Its amendment of 2026-11-24, from the first run of 17B, is at the end.
**Update 2026-11-25:** the amendment was accepted by the user's merge of PR #186, which also authorized the rest of the
work items; 17A to 17E are built and merged, and the development runs and the one holdout run are recorded in
[`docs/phase-17/closeout.md`](../phase-17/closeout.md). The "Closeout record" at the end of this ADR notes where the
build differs from the wording below; it changes no decision. The bullets that follow describe the ADR as it was
accepted.

- **Offline research only.** Phase 17 answers one measurable question about public data. It changes no scoring, no
  assessment, no dashboard view, and no review decision, and it never acts on anything (D1, D11).
- **Planned, not done (as accepted; since built).** Every item under "Decision" was a plan. Each became work only
  as its own ADR-0027 task (D10); all are now done (see the update above and the closeout record).
- **Gated (gate passed 2026-11-25).** The historical EPSS scores the evaluation needs are published in a GitHub archive
  that nothing here could fetch until the user had read its terms and a separate amendment to ADR-0029 was merged (D9).
  The amendment was merged in #186; the user accepted the archive's terms on 2026-11-25 and the source register records
  the gate as passed. Had it not been, an EPSS baseline would have been reported as "not computed", never silently
  skipped.
- **Items marked (decide)** (D2 origins, D4 holdout, D7 storage) were choices Claude proposed with a
  recommendation; the user merged them as written. The rest restate decisions the user made on 2026-11-22.
- **Evidence convention.** Each claim in "Context" cites a path or a recorded measurement. Anything recalled and not
  read is marked **(verify)** and is checked against a real snapshot by the work item that relies on it.

## Origin

ADR-0029 (Accepted 2026-10-21) built Phase 16: read-only ingestion of CISA KEV, EPSS, and NVD into hashed local
snapshots, with no scoring. Task 16E left a brief for this phase (`docs/phase-17/design-note.md`). On 2026-11-22 the
user decided its open questions one at a time in a grilling session, each as Claude recommended: offline research with
real-data use in the product as a later separate decision; the cohort of CVEs published in the 30 days before the
prediction date; a 90-day horizon with 30 and 180 as sensitivity runs; the window from 2023-03-07; EPSS history from the
GitHub archive as a gated source plus forward collection from now on; baselines only with no trained model and no new
dependency; and "done" meaning a correct, honest harness rather than a performance number (design note section 9). On
2026-11-24 the user asked to start Phase 17. This ADR turns those decisions into a plan; it adds no decision the user
has not seen, and marks the few new choices **(decide)**.

## Context

1. **What exists.** Three validated snapshot types and a count-only summary:
   `backend/app/publicdata/` (records, strict parsers, loader, summary; standard library only) and
   `backend/app/publicdata_fetch/` (a fetcher with a three-host allowlist, `ALLOWED_HOSTS` in `fetcher.py`). Nothing
   scores real data. The existing evaluation, `backend/app/evaluation/` and `docs/evaluation.md`, measures recovery of
   synthetic generator structure and says so; it is not reused.
2. **The only real outcome** among the three sources is KEV: a CVE is "known exploited" when it has a `dateAdded`
   (ADR-0029 Context 3). KEV is a sample of what is publicly known to be exploited and chosen for listing, not of all
   exploitation. A CVE absent from KEV was not necessarily unexploited.
3. **What the first real snapshots show** (measured 2026-11-22; `docs/phase-17/design-note.md` section 11). KEV catalog
   version 2026.11.20 has 1,790 entries; 905 were added since 2023-03-07, typically 50 to 75 per quarter. With the full
   NVD snapshot (212 of 216 pages, 424,000 CVEs), the lag from publication to KEV addition has a median of 16 days
   (42 percent within 7 days, 65 percent within 90). Under the decided definition, 425 CVEs are positives at some origin,
   about 25 to 35 per quarter, against a 30-day cohort of roughly 3,000 to 17,000 CVEs: a positive rate on the order of
   0.1 to 0.2 percent. That is enough to measure pooled over origins and thin per origin.
4. **The base rate drifts.** New non-rejected CVEs per month rose from about 3,600 to 5,500 through 2025 to 17,100 in
   October 2026, so cohort size and the positive rate both change. NVD configuration coverage falls for new CVEs (95
   percent of 2022 CVEs, 79 percent of 2024, 60 percent of 2025, 44 percent of 2026), so anything built from
   configurations is sparse for the newest cohort.
5. **The label leaks through NVD.** All four NVD `cisa*` fields (`cisaExploitAdd`, `cisaActionDue`,
   `cisaRequiredAction`, `cisaVulnerabilityName`) appear on KEV CVE records in the full snapshot. A feature that reads
   them reads the answer, so the leakage control is required, not optional.
6. **EPSS history is not fetchable today.** The fetcher reads only the current daily file. Dated files back to
   2021-04-14 are in a GitHub archive (`github.com/empiricalsec/epss_scores`) that is not on an allowlisted host and
   states no terms on the pages read. EPSS model versions change the meaning of a score at 2022-02-04, 2023-03-07,
   2025-03-17, and 2026-06-15 (`docs/real-data-sources.md`).
7. **NVD serves only the current record**, with no history, so a field edited after a CVE's publication carries
   information from after the prediction date.

## Decision

1. **D1 - Scope: offline research.** Phase 17 builds a harness that evaluates a small set of public baselines against
   KEV outcomes on hashed local snapshots. Its outputs are local result files and a written report. It changes no
   dashboard view, no risk model, no assessment, and no human-review capability, and real-data use in the product is a
   later decision with its own ADR and the labeling rules of ADR-0029 D4.
2. **D2 - The question and the unit.** *Given only information public as of a date T, how well does a ranking of
   not-yet-exploited CVEs published in the 30 days before T predict which are added to KEV in (T, T + H], compared with
   public baselines?*
   - **Cohort:** CVEs with an NVD `published` date in [T - 30 days, T), not Rejected, and not on KEV at T. Rejected and
     already-listed CVEs are excluded and their counts recorded (L10).
   - **Positive:** KEV `dateAdded` in (T, T + H]. **Negative:** not on KEV by T + H, meaning "not known to be exploited
     by then".
   - **Horizon:** H = 90 days, with 30 and 180 as reported sensitivity runs. An origin whose horizon has not matured by
     the catalog's last date is excluded (right-censoring), and the exclusion is recorded.
   - **Window:** cohorts published from 2023-03-07 (EPSS model v3 onward). Widening toward 2021-04-14 only if the real
     counts demand it.
   - **(decide) Origins:** one every 30 days, starting 2023-05-01, up to the last origin whose horizon has matured, so
     the 30-day cohorts of consecutive origins do not overlap. Recommended: this gives about 40 origins and a per-origin
     positive count of roughly 3 to 60, so the report must show the count for every origin; a quarterly sequence would be
     too coarse to see the drift in Context 4, and calendar months would overlap by a day or two.
3. **D3 - As-of policy and the denied fields.** A feature is allowed only if its value could have been computed from
   data timestamped at or before T (L2).
   - **Allowed:** the CVE id and NVD `published` date; the EPSS score from the latest snapshot dated at or before T with
     its model version (D5); CVSS v3.1 base score and the vendor and product from NVD configurations **with the
     current-state caveat**: NVD serves only today's record, so these may carry later edits. Every report states that,
     reports "as served today", and reports coverage (the share of the cohort with a value).
   - **Denied, always:** KEV membership and `dateAdded` as a feature; the four `cisa*` fields; and any reference tag or
     text that is itself a KEV marker **(verify)**.
   - **A label-leak scan is the control** (17B): over the real NVD snapshot, for every field path, compare its presence
     on KEV CVEs with its presence on non-KEV CVEs; any path present on the large majority of KEV CVEs and almost never
     on others fails a test unless it is on the denied list, so a leaking field this ADR did not name is still caught.
     The denied list is completed from that scan and committed.
4. **D4 - Split and holdout.** Random row-level splitting is not offered. Evaluation is rolling-origin (D2), per-origin
   and pooled. Baselines train nothing, so the discipline applies to every choice made on the data (k, the bootstrap
   settings, which baselines to show): a gap of at least H separates any choice from the labels it is judged on (L3,
   L8), a CVE appears in one origin's cohort at most once (the cohorts are disjoint, L4), and the vendor-grouped
   sensitivity run (D6) checks related CVEs. **(decide) Holdout:** the **last six origins** are reserved. The harness
   and its choices are frozen and tested on the earlier origins; the holdout is evaluated once, at closeout, and the
   runner refuses it otherwise (L7). Recommended: six months keeps about three years for development; note that the
   EPSS v5 boundary (2026-06-15) falls inside it, so v5 results are short and reported as such.
5. **D5 - Baselines (no trained model, no new dependency).**
   - **Random / prevalence:** the floor; lift is measured against the cohort's positive rate.
   - **CVSS only:** rank by CVSS v3.1 base score (with the caveat in D3).
   - **EPSS as of T:** rank by the EPSS score in the latest snapshot at or before T. Each value carries its model
     version; scores are never pooled across a version boundary (L5). If no snapshot lies within 31 days before T, the
     baseline is **"not computed" for that origin**, with the reason recorded, never filled in from a later file.
   - **Vendor prior:** rank by the vendor's earlier KEV rate, defined as a ratio. The **denominator** is every
     non-Rejected CVE of that vendor with an NVD `published` date before T, whether or not it is on KEV. The
     **numerator** is those of them with a KEV `dateAdded` on or before T (so a CVE published before T but added to KEV
     after T is in the denominator only, which keeps the baseline as-of safe). The vendor is taken from NVD
     configurations (current-state, sparse for new CVEs; coverage reported). A vendor with no earlier CVEs, and a CVE
     with no vendor, rank below the rest and are counted. Ties are broken by CVE id so a run is reproducible.
   The project's own risk model scores synthetic scenarios and is not a baseline (ADR-0029 D5 defers the bridge).
6. **D6 - Metrics and uncertainty.** Headline: precision and recall at k = 100 and k = 500 per origin, lift over
   prevalence, and PR-AUC; accuracy and ROC-AUC are not headline metrics at this base rate. Calibration only for a
   predictor that emits probabilities. The positive count is shown for every origin and every pooled figure. Intervals
   resample **by time block** (a calendar quarter), 1,000 resamples with a fixed seed from the standard library's
   `random`, and the report says when they are wide. Required reported sensitivity runs: H = 30 and 180, per EPSS
   version, and a **vendor-grouped** run (related CVEs kept together); these are reported, not pass or fail.
7. **D7 - Results and the report.** Every result records the harness version, the configuration, the snapshot hashes
   and catalog version (L6, L9), the period, the horizon, the positive and cohort counts, the exclusion counts, and the
   coverage of each feature. A run on the same inputs reproduces the same result hash. Every report opens with the fixed
   disclosure below, then carries the **whole data notice** (`docs/data-notices.md`), because it is derived from KEV,
   NVD, and EPSS. **(decide) Storage:** results are local JSON files in a git-ignored directory
   (`backend/.local-evaluation/`, overridable by environment variable), written once and never edited; they hold
   aggregates, hashes, and configuration, **no per-CVE rows**. Per-CVE rankings are written only if the user asks for
   them in a later change. Recommended: aggregates are enough to answer the question and keep CVE content out of every
   file the harness writes.

   **The fixed disclosure** (kept in `docs/real-evaluation-disclosure.md`, with a test that the report's text equals
   it): *"This evaluation measures agreement with the CISA Known Exploited Vulnerabilities (KEV) catalog only. KEV is
   incomplete and is shaped by what is publicly known and chosen for listing, so a CVE that is not on it was not
   necessarily unexploited. An EPSS score is a model output, not an observed outcome. The data come from public
   sources, each under its own terms (see the data notice below). No result here validates operational use, a
   decision, or any action; this is decision-support research for a human analyst."*
8. **D8 - Code boundary.** A new package `backend/app/realeval/`, standard library only, reading snapshots through
   `app.publicdata` and nothing else from the application: no `app.analyst`, provider, `app.mcp`, `app.api`, `app.db`,
   `app.services`, `app.retrieval`, `app.orchestration`, no network or process module. One command,
   `backend/scripts/run_real_evaluation.py`, reads a snapshot directory the user names and writes only to the results
   directory. An architecture test enforces the imports, that no API route serves results, and that the synthetic
   evaluation package is untouched. No migration, no database table, no dependency.
9. **D9 - The EPSS archive, a gated source (an ADR-0029 amendment, on acceptance).** The archive is added to the source
   register (`docs/real-data-sources.md`) as **not cleared**: about one file per month from 2023-03 (roughly 45 files,
   well under a gigabyte), and forward collection of the current file from now on. Nothing is fetched from it until the
   user has read its terms at the source and told Claude what they require, **and** an amendment to ADR-0029 adding it
   to D2's allowlist is merged. Using it also needs the fetcher's host allowlist extended, which is a code change and
   its own task (17B-gate, D10). **The user can start forward collection now, with no change:** run the existing EPSS
   fetch command about monthly; each run is a dated, hashed snapshot.
10. **D10 - Work items** (each its own ADR-0027 task after acceptance; Claude's and Codex's items own disjoint files).

    | ID | Outcome (planned) | Lane | Owns |
    |---|---|---|---|
    | **17A** | The ADR-0029 amendment (D9), the source-register row, and the disclosure document | Claude | `docs/adr/0029-*`, `docs/real-data-sources.md`, `docs/real-evaluation-disclosure.md` |
    | **17B** | The dataset builder: cohort, labels, exclusions, as-of EPSS selection, the denied-field list and the label-leak scan, with tests for L1 to L10 that can be written without EPSS history | Claude | `backend/app/realeval/{records,dataset,asof,leakage}.py` and their tests |
    | **17B-gate** | Extend the fetcher to the archive host, and fetch the monthly files (the fetch is the user's act) | Claude, then the user | `backend/app/publicdata_fetch/*` |
    | **17C** | The four baselines and the metrics (precision and recall at k, lift, PR-AUC, time-block bootstrap) as pure functions over the builder's types | Codex, after 17B's types merge | `backend/app/realeval/{baselines,metrics}.py` and their tests |
    | **17D** | The runner command, the result files, and the report with the disclosure, the data notice, the per-origin, pooled, per-version, and vendor-grouped views | Claude, after 17C | `backend/app/realeval/{runner,report}.py`, `backend/scripts/run_real_evaluation.py` |
    | **17E** | Closeout: each leakage rule has a passing test, the holdout run, the three review passes, the closeout note | Claude | `docs/phase-17/closeout.md` |

11. **D11 - Non-goals.** No scoring or model change, no assessment creation from real data, no dashboard change, no API
    route for results, no trained model and no numeric library, no database table or migration, no new dependency, no
    collection of non-public data, no per-CVE output files, no use of the network-observation data of Phase 18, and no
    autonomous action. Level 2A Stage A stays paused.
12. **D12 - Gates and open decisions.** The EPSS archive terms (D9) are the user's to read at the source. The (decide)
    items are D2 (origins), D4 (holdout), and D7 (storage). A learned model, the backlog population, widening the window,
    and any dashboard use of real-data results are deferred to later ADRs.
13. **D13 - Exit criteria** (observable; none is claimed met here). The phase closes when 17A to 17E are done or waived
    by the user in a recorded comment, and:
    - every leakage rule L1 to L10 (design note section 7) has a passing test, and the label-leak scan fails on a
      planted leaking field;
    - a run on the same snapshots reproduces the same result hash, and every report shows its period, horizon, positive
      and cohort counts, snapshot hashes, catalog version, exclusion counts, coverage, the fixed disclosure, and the
      whole data notice;
    - the four baselines are measured on the development origins, the vendor-grouped, per-version, and horizon
      sensitivity runs are reported, and the holdout is evaluated once; no minimum lift is required (the result may be
      that nothing beats the floor, and that is reported as it is);
    - an EPSS baseline is either computed from archive snapshots or reported "not computed" with the reason, and the gate
      in D9 is recorded as passed or the archive as not used;
    - no scoring, assessment, dashboard, API, migration, or dependency change, no committed real data, and the existing
      synthetic evaluation and its tests unchanged.

## Acceptance record

- Accepted by the user on 2026-11-24 by merging PR #184 (merge commit `8e1f760`), with the three (decide) items as
  written. Codex's one review finding on it (the vendor-prior ratio had no explicit denominator) was fixed before the merge.
- Acceptance authorized 17A and 17B and nothing else. 17B was then built and merged (PR #185). 17C to 17E and the
  EPSS archive gate (D9) followed (#186 to #193); see the closeout record.

## Alternatives considered

- **ALT-1 - Rank the whole open backlog, not the new-arrival cohort.** Rejected: its positives are too rare against a
  pool of about 300,000 CVEs, so the results would be mostly noise. Kept as a later extension.
- **ALT-2 - One time cut instead of rolling origins.** Rejected: it would hide how much the answer depends on the period,
  and the base rate drifts (Context 4).
- **ALT-3 - A trained model in this phase.** Rejected: the first need is a correct, leak-free harness and honest
  baselines; a model, and the question of a numeric library, is a later ADR.
- **ALT-4 - Fetch historical EPSS from the lookup API.** Rejected: the data page says the API is not for bulk use.
- **ALT-5 - Reconstruct as-of NVD records.** Not possible: NVD serves only the current record. The ADR accepts and
  reports the current-state caveat instead.
- **ALT-6 - Store per-CVE rankings.** Rejected for now: aggregates answer the question, and per-CVE files add CVE content
  to a local file with no gain (D7).

## Consequences

- **Risk carried:** every result is a measure of agreement with KEV, which is biased; the report says so. Features that
  come from NVD are current-state and sparse for new CVEs, so the CVSS and vendor baselines are weakest where the cohort
  is newest. Per-origin positive counts are small, so intervals will be wide.
- **A blocked baseline:** until the archive gate clears, only the forward-collected EPSS snapshots exist, so the EPSS
  baseline cannot be computed for the past. The harness says so instead of approximating.
- **Honest outcomes are allowed:** because no minimum lift is set, a result that nothing beats the floor is a valid
  finding, not a failure to hide.
- **Reversibility:** every item is a normal reviewed change undone by a revert pull request; the results directory is
  local and disposable.

## Relationship to other records

- **ADR-0029** (Phase 16): this ADR uses its snapshots and its three-source allowlist, and D9 needs a gated amendment to
  it. **`docs/safety-and-scope.md`** ("Honesty about the data"): this evaluation is how the project may later make a
  claim about the world; its fixed disclosure is the wording it may use.
- **ADR-0030 and the Phase 18 records**: unrelated data (a person's own network); nothing here reads it.
- **ADR-0027**: the method for every item. **`docs/model-governance.md`**: the holdout discipline in D4 follows its
  "refused for ordinary use" stance; no authorization mechanism is added.

## Evidence index

| Claim | Source |
|---|---|
| The evaluation question, split, baselines, leakage rules, and the user's decisions | `docs/phase-17/design-note.md` sections 2 to 9 |
| KEV, EPSS, and NVD counts, lags, and the drift in the base rate | `docs/phase-17/design-note.md` section 11 (measured 2026-11-22) |
| The four `cisa*` NVD leak fields exist on KEV CVE records | `docs/phase-17/design-note.md` section 11 |
| The fetcher reads only the current EPSS file and allowlists three hosts | `backend/app/publicdata_fetch/fetcher.py` (`ALLOWED_HOSTS`) |
| The EPSS archive, its dates, and the lookup API not being for bulk use | `docs/real-data-sources.md`; ADR-0029 Context 3 and Evidence index |
| EPSS model version boundaries | `docs/real-data-sources.md` |
| The existing evaluation is synthetic-only | `docs/evaluation.md`; `backend/app/evaluation/` |
| The no-egress and import-boundary pattern this follows | `backend/tests/unit/publicdata/test_boundary_and_fixtures.py`; `backend/tests/unit/netobs/test_architecture_boundary.py` |
| NVD serves only the current record | `docs/phase-17/design-note.md` section 3 |


## Amendment (2026-11-24, accepted by the merge of #186): the 17B findings (missing data, the leak ratio, the measured positive counts)

**Status of this amendment: accepted** by the user's merge of PR #186 (2026-11-24); it was proposed the same day. It
records three findings from the first run of the 17B dataset builder on the user's own public KEV, NVD, and EPSS snapshots
(`docs/phase-17/17b-note.md`, PR #185) and what they change in D3, D5, D7, D13, and Context 3. Everything else in this ADR
stands.

1. **Missing data leaks the label (refines D3 and replaces one sentence of D5).** Pooled over the 41 origins, every positive
   (a CVE KEV adds within the horizon) has a CVSS v3.1 score and a vendor, while 95.3 percent and 71.1 percent of the
   negatives do (59.5 percent for vendors in origins since mid-2025). NVD analyzes the CVEs that enter KEV promptly, and the
   evaluation reads NVD's current record, so whether NVD has analyzed a CVE yet predicts the label on its own. Three rules:
   1. **No baseline ranks a CVE by the absence of a feature.** A CVE whose value for a baseline's feature is missing takes
      that baseline's **neutral score**: the median of the scores of the cohort's CVEs that have one, ties broken by CVE id.
      This covers a missing CVSS score, a missing vendor, a vendor with no earlier CVEs, and a CVE absent from the chosen EPSS
      snapshot. The sentence of D5 "A vendor with no earlier CVEs, and a CVE with no vendor, rank below the rest and are
      counted" is **superseded**; the count of such CVEs is still recorded.
   2. **Every result is reported twice:** on the whole cohort with rule 1, and on the **subset where the feature is
      present**, where the comparison is like with like.
   3. **Every report carries coverage by label** (how often each optional feature is present among positives and among
      negatives), pooled and per period and per EPSS version, and says plainly when the gap exceeds 10 percentage points.
2. **The leak scan flags by ratio, and the denied list grows (refines D3).** The scan as first written flagged a path only if
   at most 1 percent of the other CVEs carry it, and missed the reference tag "US Government Resource" (on every KEV CVE and
   2.9 percent of the rest). A path is now also a leak if it is at least 20 times as common on KEV CVEs as on the others, and
   the tag is on the denied list. The scan runs before every evaluation, an unexplained leak stops the run, and the result
   records the scan's outcome (17D).
3. **The measured positive counts (corrects Context 3; no decision changes).** With origins every 30 days and disjoint
   cohorts, the builder finds **164 positives in 159,278 cohort CVEs over 41 origins**: 0 to 12 per origin, about 12 per
   quarter, a rate of 0.10 percent. The earlier "425 positives, about 25 to 35 per quarter" counted a CVE positive if it was
   positive at **any** origin. The lower number follows from the definition: a CVE that KEV adds within days of publication is
   usually already listed by its origin date, so it is excluded as "not yet exploited". Per-origin intervals will be wide, as
   D6 says they may be.
4. **The fixed disclosure gains one sentence (refines D7).** It now also says that NVD fields are NVD's current values and can
   carry later edits, and that whether NVD has analyzed a CVE is itself related to whether it later appears on KEV. The exact
   text is in `docs/real-evaluation-disclosure.md` (version 1), which replaces the italic text in D7.
5. **Added exit criteria (D13).** The leak scan runs before every evaluation and its outcome is recorded; both views of rule 1.2
   and the coverage tables appear in every report; a test shows each baseline gives a missing value the neutral score and does
   not rank it below the rest; and a planted leaking field fails the scan.
6. **Work items (D10).** 17A also carries this amendment and the ADR-0029 amendment for the EPSS archive. 17C implements rule 1.
   17D prints the coverage tables and both views, runs the scan, and enforces L5 and L8.

## Closeout record (2026-11-25)

Recorded at the end of Phase 17 (full account in [`docs/phase-17/closeout.md`](../phase-17/closeout.md)). It states where the
build differs from the wording above and **changes no decision**.

1. **D10 owned files.** 17B also owns `sources.py` and `diagnostics.py`. 17C was built by Claude at the user's direction (the
   table lists Codex). 17E touched the 17D files (`runner.py`, `report.py`, the command) to add the holdout mode that D4
   requires ("the runner refuses it otherwise").
2. **D4, the holdout mechanism.** The run is `--final-holdout --frozen-result <hash>`: it needs a development result whose
   hash matches its own content and whose snapshots, seed, and harness version are unchanged, and it writes a marker file at
   the results root just before the first holdout label is used, so a second run is refused even if the first failed. The
   holdout is fixed once, from the 90-day origins, and every horizon avoids those dates plus its own gap. Deleting the marker
   resets the guard; that is a user decision to be recorded, not something the code prevents.
3. **D7.** The results directory can be changed by option or environment variable only to a path inside
   `backend/.local-evaluation/`.
4. **D8.** The architecture test pins the import graph and the write confinement; it does not assert "no API route serves
   results", which holds because nothing outside the one command imports the package.
5. **D9, the EPSS sample.** The plan was about 45 monthly files. The evaluation uses a file dated on each origin day (plus the
   monthly files fetched first), because a monthly file could predate a CVE published in the weeks before an origin and left
   EPSS present for about a fifth of the positives. The fetcher approves `raw.githubusercontent.com` for one path shape only
   (`/empiricalsec/epss_scores/main/<year>/epss_scores-<same year>-<month>-<day>.csv.gz`).
6. **D13.** Every exit criterion is met (closeout section 4). Phase 17 is closed only when the user says so.
