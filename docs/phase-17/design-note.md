# Phase 17 design note: evaluating vulnerability prioritization against real outcomes

Task 16E of [ADR-0029](../adr/0029-define-phase-16-first-real-public-dataset-vulnerability-prioritization.md).
Written 2026-11-22 by Claude; **the user's decisions on it were recorded the same day (section 9).**
**This is a brief for the next ADR, not an accepted decision and not code.** It frames the
evaluation question, the time-based split, the baselines, and the leakage rules so the user can decide the open
items in section 9 and the next ADR can be written from it. It changes no behavior, adds no dependency, and
authorizes nothing: scoring, assessments from real data, and the dashboard stay out of scope until an accepted ADR
says otherwise (ADR-0029 D7).

**Sources.** Repository facts cite a path. Facts about external sources come from
[`real-data-sources.md`](../real-data-sources.md) (read at the source on 2026-10-21 and 2026-10-22). Anything I
recall from outside those pages is marked **(verify)** and must be checked against a fetched snapshot before the ADR
relies on it.

## 1. Why this note exists

Phase 16 ingests three public sources into hashed, local snapshots and ships parsers, a fetcher, and a count-only
summary (16A to 16D). It scores nothing. The next question is whether anything the project could compute from that
data **predicts a real outcome**, because until it does, no number the project produces is a validated claim
(`docs/safety-and-scope.md`, "Honesty about the data"). The existing evaluation (`docs/evaluation.md`) measures only
recovery of synthetic generator structure and says so in a fixed disclosure; the real-data evaluation is the first
that can say something about the world, and so it has stricter rules about what it may claim.

## 2. The evaluation question

**Proposed question.** *Given only information public as of a date T, how well does a ranking of not-yet-exploited
CVEs predict which of them are added to CISA's Known Exploited Vulnerabilities catalog within the next H days,
compared with simple public baselines?*

- **Unit of prediction (decided 2026-11-22):** a CVE **published in the 30 days before T** and not on KEV at T (the
  new-arrival cohort). The earlier draft ranked every published CVE not on KEV at T (the whole open backlog); that
  was dropped because its positives are extremely rare (a few dozen per 90 days against a pool of roughly 300,000
  CVEs, **verify** with the fetched snapshots), which would make results mostly noise. The backlog case is a later
  extension.
- **Positive label:** the CVE appears in KEV with `dateAdded` in (T, T + H]. This is the only real outcome among the
  three sources (ADR-0029 Context 3).
- **Negative label:** the CVE is not on KEV by T + H. A negative is "not known to be exploited by then", which is
  weaker than "was not exploited".
- **Horizon H (decided, provisional):** 90 days, with 30 and 180 days as sensitivity runs; to be confirmed against the
  real counts once KEV and NVD are fetched. A longer horizon gives more positives but a later date at which a
  label is final.
- **Right-censoring:** a CVE evaluated at T whose horizon has not finished by the data's end has an immature label
  and is excluded from that evaluation.

**What the question is not.** It is not "is this CVE exploited" (KEV is a sample of what is publicly known to be
exploited and chosen for listing, not of all exploitation), not a risk score for any organization or system, and not a
decision authority. A result answers one narrow, checkable thing: does the ranking surface future KEV additions
earlier than the baselines do.

## 3. What each source can contribute, and when

| Source | Available as of T? | Use | Hazard |
|---|---|---|---|
| **KEV** `dateAdded` | The catalog as it stood at T can be rebuilt by filtering `dateAdded <= T` | The label, and the exclusion rule (already listed at T) | The label itself; its presence anywhere in a feature is leakage |
| **EPSS** | Daily scores; a dated archive exists back to 2021-04-14 (ADR-0029 Context 3). The fetcher (16C) reads only the current file | A public baseline and a feature **at T** | The score's meaning changed at model versions v2 (2022-02-04), v3 (2023-03-07), v4 (2025-03-17), and v5 (2026-06-15) (`real-data-sources.md`): a series across a boundary reflects a change of method |
| **NVD** | Only the **current** record is served; there is no record history | Published date, status, CVSS v3.1 base score, CWE, references | A record read today carries later information: scores, weaknesses, and references added **after** T. **(verify)** NVD records for KEV entries carry `cisa*` fields (for example the date added and required action) that reveal the label |

Two consequences drive the rest of this note. First, an **as-of** discipline is needed: a feature is allowed only if
its value could have been computed from data timestamped at or before T. Second, NVD cannot supply as-of values for
fields that are edited over time, so those fields are either excluded, limited to immutable ones (the CVE id and
published date), or used with an explicit "current-state" caveat that the ADR must accept or reject.

## 4. The time-based split

Random row-level splitting is not offered (`docs/evaluation.md`, "Split strategy"), and that holds here.

- **Rolling-origin evaluation, not one cut.** Choose a sequence of prediction dates T1 < T2 < ... . At each Tk, train
  (if any model is trained) on CVEs and labels fully matured before Tk, and evaluate on CVEs published by Tk with
  horizon labels that mature by Tk + H. Report per-origin results and the pooled result. One cut would hide how much
  the answer depends on the period.
- **A gap equal to H** between the last training label date and the first evaluation prediction date, so no training
  label is decided by an outcome inside the evaluation window.
- **One CVE, one split.** A CVE id appears in exactly one split at a given origin.
- **A holdout that is touched once.** The final period is reserved, and, as in the existing governance
  (`docs/model-governance.md`), refused for ordinary use. Thresholds and model choices are made on validation periods
  only.
- **Sensitivity run (optional, section 9):** group by vendor or product so that related CVEs from one advisory do not
  straddle the boundary, and compare. Related CVEs are the most likely hidden leak across a time split.

## 5. Baselines a candidate must beat

| Baseline | What it is | Note |
|---|---|---|
| **Prevalence / random** | Rank at random | Establishes the floor; lift is measured against the positive rate |
| **CVSS only** | Rank by CVSS v3.1 base score | Subject to the as-of problem for NVD (section 3); report both "as served today" and a restriction to CVEs whose score is documented as present at publication if that can be shown |
| **EPSS only, as of T** | Rank by the EPSS score on the prediction date | The main public competitor. Past scores come from the GitHub archive (section 9, decision 3), roughly one file per month, once that source is approved |
| **Prior KEV rate of the vendor or product** | Rank by how often that vendor's earlier CVEs entered KEV | A simple rule that a learned model must exceed to be interesting |

The project's own deterministic risk model scores synthetic scenarios and is **not** a baseline here: mapping a real
CVE into an `Assessment` is a separate bridge that ADR-0029 D5 defers. Any learned candidate must also beat the best
of these, not only the floor.

## 6. Metrics and reporting

- **Headline:** precision and recall at k, where k reflects how many CVEs an analyst can review (for example the top
  100 and top 500 per period), plus lift over prevalence and PR-AUC. KEV positives are about one in a few hundred
  published CVEs **(verify with the fetched snapshots)**, so accuracy and ROC-AUC are not headline metrics.
- **Calibration** (reliability and Brier score) only for a predictor that emits probabilities.
- **Uncertainty:** report the number of positives in every period, and resample **by time block** (not by row) for
  intervals. With few positives per origin the intervals will be wide, and the report must say so.
- **No claim stronger than the data allows.** Every report carries a fixed disclosure (section 8), as the existing
  evaluation does.

## 7. Leakage rules (each one testable)

1. **L1, the label never enters a feature.** No KEV membership or `dateAdded`, no NVD `cisa*` field **(verify)**, and
   no reference tag or text that is itself a KEV marker.
2. **L2, as-of.** Every feature value must be computable from data timestamped at or before T. A feature built from
   an NVD field that is edited over time is excluded or carries the explicit caveat of section 3.
3. **L3, time order with a gap.** Training and evaluation are separated in time by at least H; no random split.
4. **L4, grouping.** One CVE is in one split; related CVEs are checked by the sensitivity run in section 4.
5. **L5, EPSS model versions.** Do not pool EPSS values across a model-version boundary without a version feature or
   separate periods.
6. **L6, snapshot integrity.** The evaluation reads only validated, hashed snapshots; every result records the
   snapshot hashes, so a run is reproducible and a changed input is visible.
7. **L7, holdout discipline.** The holdout is evaluated once, after every choice is frozen.
8. **L8, selection on validation only.** Thresholds, k, and model choices never use the evaluation or holdout labels.
9. **L9, KEV version.** Record the catalog version (`catalogVersion`) used to build labels; a later catalog can add
   entries for earlier dates.
10. **L10, exclusions.** Exclude CVEs that NVD marks as rejected or that are already on KEV at T, and record the counts
    excluded.

## 8. What a result may and may not say

A report from this evaluation must state, in fixed text: it measures agreement with the CISA KEV catalog only; KEV is
incomplete and shaped by what is publicly known and chosen for listing; an EPSS score is a model output, not an
outcome; and no result validates operational use, a decision, or any action. It is decision-support research for a
human analyst. The numbers are never presented without their period, horizon, positive count, and snapshot hashes.

## 9. Decisions recorded with the user (2026-11-22)

Made one at a time in a grilling session; each was the recommendation unless noted.

1. **Scope: offline research, end goal real-data use later.** Phase 17 answers the question in section 2 and nothing
   user-visible: no dashboard change, no scoring change, no assessments from real data. The end goal is real-data use
   in the product, which is a later, separate decision with its own ADR and the labeling rules in ADR-0029 D4.
2. **Population: newly published CVEs** (the 30 days before T), not the whole backlog. The backlog case is a later
   extension.
3. **Horizon H = 90 days, provisional**, with 30 and 180 as sensitivity runs; confirm against real counts.
4. **EPSS history.** The dated EPSS files are published in a **GitHub archive** (`github.com/empiricalsec/epss_scores`,
   back to 2021-04-14), not on the host the fetcher is allowed to use; the data page gives no dated-file address on
   that host, says the lookup API is not for bulk use, and states no terms for the archive. Decision: **add the
   archive as a gated source, about one file per month** (roughly 60 files, under a gigabyte), **and start collecting
   the current file going forward now**. Nothing from the archive is fetched until the user has read its terms at the
   source and an amendment to ADR-0029 and the source register is merged.
5. **Window: from 2023-03-07** (EPSS model v3 onward). Two later model changes fall inside it (v4 on 2025-03-17 and
   v5 on 2026-06-15); every EPSS value carries its model version, results are reported per version, and scores are
   never pooled across a boundary without that marker. Widen toward 2021-04-14 only if the real counts demand it.
6. **Baselines only, no trained model, no new dependency.** The first Phase 17 builds the harness and measures the
   four baselines in section 5, standard library only. A learned model, and the question of a numeric library, is a
   later ADR.
7. **"Done" means a correct and honest harness, not a performance number.** Every leakage rule in section 7 has a
   passing test; results are reproducible from hashed snapshots; every report shows its period, horizon, positive
   count, snapshot hashes, and the fixed disclosure. **No minimum lift is set.** The vendor-grouped check (section 4)
   is included as a **reported sensitivity run**, not a pass or fail test.

**Deferred, kept in mind:** the dashboard use of real-data results; the backlog population; a trained model and a
numeric library; widening the window.

## 10. What the next ADR needs to cover

A real-data dataset snapshot and label definition (new record types, because the existing ones are `is_synthetic`
by type, ADR-0029 Context 2); the as-of feature policy and the denied-field list; the split and holdout configuration;
the baselines and metrics above; the fixed disclosure; storage of results (local, hashed, not committed); and its own
non-goals (no scoring change, no assessments from real data, no dashboard change, no autonomous action).

**A proposed shape for the items** (a suggestion, not a plan), consistent with the decisions in section 9: an ADR
(including the ADR-0029 amendment that adds the EPSS archive as a gated source); a dataset builder that reconstructs
as-of views for the new-arrival cohort from snapshots; the four baselines; the runner and report with the disclosure
and the vendor-grouped sensitivity run; and a closeout that checks each leakage rule with a test. No trained model.

## 11. What the first real snapshots show (2026-11-22)

The user fetched KEV (catalog version 2026.11.20, **1,790 entries**, `dateAdded` from 2021-11-03 to 2026-11-20) and EPSS
(**411,249** scores dated 2026-11-22, model **v2026.06.15**) with the 16C command; the 16D summary reads them with
nothing dropped. Measured from the KEV file (a count, not a prediction):

- **All 1,790 KEV CVEs have an EPSS score** in today's file, so the EPSS baseline can rank every positive.
- **905 KEV additions since 2023-03-07**, between 18 and 100 per quarter (typically 50 to 75). So a 90-day horizon has
  roughly 50 to 100 positives in total per period.
- **The new-arrival cohort's positives, measured with the full NVD snapshot** (212 of 216 pages, 424,000 CVEs; Rejected
  CVEs excluded; the publication date is NVD's `published`). Of the 902 KEV additions since 2023-03-07 that have a
  publication date, the lag from publication to KEV addition has a **median of 16 days and a 75th percentile of 251**: 42
  percent were added within 7 days, 55 percent within 30, 65 percent within 90, 68 percent within 120, and 78 percent
  within a year. (28 were added before NVD's publication date, treated as lag 0.)
- **Under the decided definition** (cohort = published in the 30 days before the origin, horizon 90 days), **425 CVEs
  are positives at some origin**, 47 percent of those 902 additions, which is **3 to 60 per quarter, typically about 25
  to 35**. A 30-day cohort is roughly 3,000 to 17,000 CVEs, so the positive rate is on the order of **0.1 to 0.2
  percent**. That is enough to measure pooled over origins and thin per origin, as expected: the report must show
  interval widths and positive counts per origin.
- **The base rate is not stable.** New non-rejected CVEs per month were about 3,600 to 5,500 through 2025 and rose to 6,200
  (March 2026), 9,800 (July), 12,300 (August), 14,900 (September), and 17,100 (October 2026), roughly four times the 2025
  level. Cohort size and the positive rate both drift, so a rolling-origin design and per-period reporting matter, and
  pooled numbers must not be read as one stable rate.
- **NVD configuration coverage falls for new CVEs** (95 percent of 2022 CVEs have configurations, 79 percent of 2024, 60
  percent of 2025, 44 percent of 2026), so any feature or baseline built from NVD configurations is sparse for the
  newest cohort; the CVSS-only baseline has a similar as-of problem for scores.
- **The EPSS version boundary of 2026-06-15 (v5) lies inside the window**; only about five months of data are v5, so
  per-version results for v5 will be short.
- **The NVD `cisa*` leak fields exist and are real.** All four (`cisaExploitAdd`, `cisaActionDue`, `cisaRequiredAction`,
  `cisaVulnerabilityName`) appear on KEV CVE records in the full snapshot, so rule L1 is a required control, not a
  precaution: they must be on the denied-field list and a test must fail if one reaches a feature.

**Correction (2026-11-24, from 17B, `17b-note.md`).** The "425 positives, about 25 to 35 per quarter" above counted a CVE
positive if it was positive at *any* origin. With origins every 30 days and disjoint cohorts (the decided design, ADR-0031 D2),
the builder finds **164 positives in 159,278 cohort CVEs over 41 origins**, 0 to 12 per origin and about 12 per quarter,
because a CVE that KEV adds within days of publication is usually already listed by its origin date and is excluded. The 17B
run also found that every positive has a CVSS score and a vendor while many negatives do not, so a feature's *absence* carries
the label (ADR-0031's amendment of 2026-11-24).

## 12. Known limits of this note

Section 11 replaces the earlier estimates with counts from the user's own KEV and EPSS snapshots; the cohort counts still
need the full NVD snapshot. Items marked **(verify)** are recalled, not read, and could be wrong. Nothing in the
evaluation itself has been run.
