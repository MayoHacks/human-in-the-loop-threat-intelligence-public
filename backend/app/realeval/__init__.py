"""Offline evaluation of vulnerability prioritization against real outcomes (Phase 17, ADR-0031).

Research only. This package builds, from the validated local Phase 16 snapshots (CISA KEV, EPSS,
NVD), the as-of datasets a ranking is judged on: for each prediction date T, the CVEs published in
the 30 days before T that were not yet on KEV, with a label that says whether KEV added them in the
next H days. It scores nothing for the product, changes no assessment or dashboard view, serves
nothing over the API, and acts on nothing.

Boundaries (``tests/unit/realeval/test_architecture_boundary.py``): standard library only, plus
``app.publicdata`` to read the snapshots; no network or process module; nothing from the analyst,
provider, MCP, API, database, service, retrieval, or orchestration code; no migration or dependency.
"""
