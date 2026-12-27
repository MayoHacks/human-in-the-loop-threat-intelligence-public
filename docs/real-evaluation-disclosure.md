# The fixed disclosure for real-outcome evaluation reports (Phase 17)

Version 1, 2026-11-24. Task 17A of [ADR-0031](adr/0031-define-phase-17-offline-evaluation-against-real-outcomes.md)
(D7 and its amendment of the same date).

Every report the Phase 17 evaluation writes opens with the text below, **word for word**, and then carries the whole
data notice from [`data-notices.md`](data-notices.md), because every figure in it is derived from KEV, NVD, and EPSS.
Nothing is added, shortened, or reworded in a report. The text exists to keep a measurement from being read as more
than it is: it says what the numbers are agreement with, what the data cannot show, and that nothing here decides or
validates anything.

The report runner (17D) keeps this text as a constant and a test fails if it ever differs from the block below. Change
it only by a reviewed pull request that changes both.

```text
This evaluation measures agreement with the CISA Known Exploited Vulnerabilities (KEV) catalog only. KEV is incomplete and is shaped by what is publicly known and chosen for listing, so a CVE that is not on it was not necessarily unexploited. An EPSS score is a model output, not an observed outcome. NVD fields are NVD's current values and can carry later edits, and whether NVD has analyzed a CVE is itself related to whether it later appears on KEV; the coverage tables show how much. The data come from public sources, each under its own terms (see the data notice below). No result here validates operational use, a decision, or any action; this is decision-support research for a human analyst.
```

## Why each sentence is there

- **Agreement with KEV only.** The outcome is "added to a catalog", not "was exploited". KEV is a sample of what is public.
- **A CVE not on KEV was not necessarily unexploited.** A negative label means "not known to be exploited by then".
- **An EPSS score is a model output.** It is a prediction, and the model version changes what a score means.
- **NVD fields are current values, and analysis timing relates to the label.** The 17B run on the real snapshots found
  that every positive has a CVSS score and a vendor, while many negatives do not (`docs/phase-17/17b-note.md`). A reader
  must not take a baseline's advantage as predictive power without looking at the coverage tables.
- **Sources under their own terms.** The data notice carries the required attributions.
- **Nothing validates operational use.** The evaluation is research for a human analyst; it approves, ranks for action, and
  decides nothing.
