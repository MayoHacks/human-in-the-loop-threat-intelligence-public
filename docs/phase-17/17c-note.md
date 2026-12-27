# 17C note: the baselines and the metrics

Written 2026-11-25. Code merged in #187 (`backend/app/realeval/baselines.py`, `metrics.py`).

## What was built
Four baselines (random, CVSS only, EPSS as of the origin, the vendor's prior KEV rate) and the metrics
(precision, recall, lift at k = 100 and 500, average precision, pooled figures, a time-block bootstrap by
calendar quarter). Under the missing-value rule of the 2026-11-24 ADR-0031 amendment, a CVE with no value
gets the neutral score (the median of the present scores), never the bottom rank, and every run records
which CVEs had a real value so results can also be shown on that subset.

## A first look on the real snapshots
Public data only, **development origins only** (33 origins; the six holdout origins and the two purged ones
were not evaluated). 112 positives in 106,868 cohort CVEs (a rate of 0.105 percent). Pooled over the origins:

| Baseline | P@100 | Recall@500 | Lift@100 | Average precision | P@100 95% interval |
|---|---|---|---|---|---|
| Random | 0.001 | 17.9% | 0.6 | 0.002 | [0.000, 0.002] |
| CVSS only | 0.006 | 56.2% | 6.1 | 0.017 | [0.004, 0.009] |
| Vendor prior | 0.008 | 63.4% | 7.5 | 0.040 | [0.005, 0.011] |
| EPSS as of origin | not computed | | | | |

On the feature-present subsets, lift@100 is 5.9 for CVSS (3,838 CVEs had no CVSS) and 5.8 for the vendor prior
(24,067 had no vendor).

## How to read it

> **Superseded 2026-11-25.** The EPSS baseline was later computed from the archive (a file dated on each origin day), and the final development and holdout results are in [closeout.md](closeout.md). The table above is the first look only.
- **EPSS is not computed**, because the only EPSS file on disk is dated 2026 and none is on or before any
  development origin. The EPSS archive (a gated source, ADR-0029 amendment) would supply history.
- **The two intervals overlap**, so the data do not separate CVSS from the vendor prior. Both are above random.
- **The vendor prior's edge shrinks** from 7.5 to 5.8 once CVEs without a vendor are set aside, against a
  higher base rate in that subset.
- **CVSS and the vendor are NVD's current values**, not values as of each origin; a disclosed limit (D5).
- **Counts are small** (112 positives; random's lift of 0.6 is two hits against about 3.5 expected).
- **This is not the result.** The report command (17D) and the one holdout run (17E) produce the figures
  the closeout cites. Per ADR-0031 D13 there is no minimum lift; a correct, honest harness is the deliverable.
