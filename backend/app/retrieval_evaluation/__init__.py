"""Pure retrieval-evaluation computation package (ADR-0013, Task 5A-5).

Stdlib-only, zero I/O, zero ``app.services``/``app.repositories`` imports
(verified by ``tests/unit/retrieval_evaluation/test_architecture_boundary.py``,
mirroring ``app.explanation``/``app.claims``'s identical import-direction
tests). ``app.schemas.*``/``app.evaluation.metrics`` (itself a pure, zero-I/O
module) are the only cross-package imports used here.

``ground_truth.py`` -- pure joins between ranked retrieval results and
``RetrievalGroundTruthLabel`` rows. ``metrics.py`` -- the ten metric
functions named in plan section K, mirroring ``app.evaluation.metrics``'s
``MetricValue`` XOR-undefined-reason convention. ``benchmark.py`` -- pure
orchestration composing the two into one scenario's flattened metric-name
map; ``app.services.retrieval_evaluation.RunRetrievalBenchmark`` is the only
caller that adds I/O (repository reads/writes) around this pure core.
"""
