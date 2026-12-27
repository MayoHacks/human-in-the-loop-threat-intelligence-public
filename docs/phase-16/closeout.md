# Phase 16 closeout: the first real public dataset

Prepared 2026-11-25 for the user's review. Defined by
[ADR-0029](../adr/0029-define-phase-16-first-real-public-dataset-vulnerability-prioritization.md) (Accepted 2026-10-21).
This note checks the phase's exit criteria (D9) against the code, the tests, and the decision records. Closing the
phase is the user's decision; this note is the evidence for it. It contains no real data.

## 1. What Phase 16 built

| Item | What it is | Where |
|---|---|---|
| 16A | The safety-and-scope amendment for the three sources; the source register; the data notices (approved by the user 2026-10-22) | `docs/safety-and-scope.md`, `docs/real-data-sources.md`, `docs/data-notices.md` |
| 16B | Record types, the snapshot manifest, strict parsers for KEV, EPSS, and NVD pages, tested on invented format fixtures | `backend/app/publicdata/`, `backend/tests/unit/publicdata/` |
| 16C | The fetcher: one allowlisted source per run, size cap, timeout, no cross-host redirect, hashed manifest | `backend/app/publicdata_fetch/`, `backend/scripts/fetch_public_dataset.py` |
| 16D | The read-only loader and the count-only summary command | `backend/app/publicdata/loader.py`, `backend/scripts/summarize_public_dataset.py` |
| 16E | The Phase 17 design note (its decisions recorded with the user on 2026-11-22 and carried into ADR-0031) | `docs/phase-17/design-note.md` |

Later, under ADR-0029's 2026-11-24 amendment, the fetcher gained one more approved source, the dated EPSS history
archive (one path shape on one host; the gate passed 2026-11-25). That is recorded in the Phase 17 closeout.

## 2. Exit criteria (ADR-0029 D9)

| Criterion | Evidence |
|---|---|
| The safety-and-scope amendment is merged and names only the three sources | The "Phase 16 real public dataset boundary" section of `docs/safety-and-scope.md`. The one later addition (the EPSS archive) was made through an accepted ADR-0029 amendment, not outside it |
| One command per allowed source produces a snapshot and manifest, and a second run with the same input reproduces the same hash | `fetch_public_dataset.py --source cisa_kev, epss, nvd_cve`; `tests/unit/publicdata_fetch/test_store.py` (a second store of the same bytes reports `already_stored`); in practice the user's real snapshots were fetched with it and reproduced across the Phase 17 runs (same input hashes in every result) |
| The loader validates each snapshot and the summary command reports counts without scoring | `tests/unit/publicdata/test_loader.py`, `test_summary.py`; `tests/scripts/test_summarize_public_dataset_cli.py` |
| No real record is stored in the repository other than fixtures, no migration or dependency was added, and the synthetic ingestion gate and its tests are unchanged | `.gitignore` covers `backend/.local-public-data/`; the fixtures are invented (`CVE-0000-` ids, marked format fixtures); the architecture and safety reviews of Phases 17 and 18 re-checked this and found no real data, migration, or dependency change |
| The gates in D8 are each recorded as passed or the source recorded as not used | `docs/real-data-sources.md`, "Gate status": KEV cleared; EPSS and NVD passed 2026-10-22 on the user's approval of the notices; the EPSS archive passed 2026-11-25 |

The real data the user fetched (KEV catalog 2026.11.20, 218 NVD pages, the EPSS files) were used by Phases 17 and 18
without being committed.

## 3. Not done, deliberately

- No scoring or assessment on real data inside Phase 16 itself; Phase 17 measured baselines offline and Phase 18
  matched an owner's own network to the data, each under its own ADR.
- No scheduled or automatic fetching: fetching real data stays the user's own step.
- No second source of vulnerability outcomes beyond KEV.

## 4. To close the phase

The checks above are met. Merging the pull request that carries this note records the user's decision that Phase 16 is
complete. Nothing else is open.
