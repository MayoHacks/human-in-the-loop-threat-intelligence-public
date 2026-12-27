"""Scores one or more already-labeled scenarios' retrieval results against
their registered ``RetrievalGroundTruthLabel`` rows and persists the
flattened ``RetrievalEvaluationResult`` rows (ADR-0013, Task 5A-5) -- the
first (and only) CLI entry point over ``RunRetrievalBenchmark``.

State-changing. If ``--retrieval-configuration-id`` is omitted, registers a
fresh, bounded default ``RetrievalConfiguration``, mirroring
``run_retrieval.py``'s identical convenience behaviour.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.run_retrieval_benchmark --dataset-snapshot-id <uuid> \\
        --scenario-id <uuid> [--scenario-id <uuid> ...] \\
        [--retrieval-configuration-id <uuid>] [--top-k 10] \\
        [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID, uuid4

from app.retrieval.lexical import LexicalRetriever
from app.retrieval.query import QUERY_CONSTRUCTION_VERSION
from app.schemas.provenance import Provenance
from app.schemas.retrieval import RetrievalConfiguration, RetrievalFilterSpecification
from app.services.commands import RunRetrievalBenchmarkCommand
from app.services.retrieval import RetrieveEvidenceForScenario
from app.services.retrieval_evaluation import RunRetrievalBenchmark
from scripts._shared import (
    add_backend_argument,
    bounded_top_k,
    build_clock,
    open_phase5a_bundles,
    print_json,
    run,
)

_RETRIEVAL_CONFIGURATION_SCHEMA_VERSION = "retrieval-configuration-v1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-snapshot-id", required=True, type=UUID)
    parser.add_argument(
        "--scenario-id", required=True, action="append", dest="scenario_ids", type=UUID
    )
    parser.add_argument("--retrieval-configuration-id", type=UUID, default=None)
    parser.add_argument("--top-k", type=bounded_top_k, default=10)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            clock = build_clock()
            retriever = LexicalRetriever(
                bundles.retrieval.evidence_chunks, bundles.retrieval.evidence_documents
            )

            retrieval_configuration_id = args.retrieval_configuration_id
            if retrieval_configuration_id is None:
                retrieval_configuration_id = uuid4()
                computed_at = clock.now()
                config = RetrievalConfiguration(
                    retrieval_configuration_id=retrieval_configuration_id,
                    schema_version=_RETRIEVAL_CONFIGURATION_SCHEMA_VERSION,
                    retriever_name=retriever.retriever_name,
                    retriever_version=retriever.retriever_version,
                    query_construction_version=QUERY_CONSTRUCTION_VERSION,
                    top_k=args.top_k,
                    filter_specification=RetrievalFilterSpecification(),
                    tie_break_strategy="chunk_id_ascending",
                    provenance=Provenance(
                        source_system="run_retrieval_benchmark-cli",
                        source_id=str(retrieval_configuration_id),
                        retrieved_or_ingested_at=computed_at,
                    ),
                    created_at=computed_at,
                )
                await bundles.retrieval.retrieval_configurations.add(config)

            retrieve_evidence = RetrieveEvidenceForScenario(
                bundles.evaluation.dataset_manifests,
                bundles.retrieval.retrieval_configurations,
                retriever,
                clock,
            )
            service = RunRetrievalBenchmark(
                retrieve_evidence,
                bundles.retrieval.retrieval_ground_truth_labels,
                bundles.retrieval.retrieval_evaluation_results,
                bundles.retrieval.evidence_chunks,
                bundles.main.audit,
                clock,
            )
            results = await service.execute(
                RunRetrievalBenchmarkCommand(
                    dataset_snapshot_id=args.dataset_snapshot_id,
                    retrieval_configuration_id=retrieval_configuration_id,
                    scenario_ids=args.scenario_ids,
                )
            )
            print_json(results)

    run(_body)


if __name__ == "__main__":
    main()
