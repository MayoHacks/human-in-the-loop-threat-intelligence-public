"""Executes retrieval for one scenario and persists the resulting
``RetrievalRun``/``EvidenceBundle`` (ADR-0013, Task 5A-5) -- the first CLI
entry point over Task 5A-3's ``CreateEvidenceBundleForScenario``.

State-changing. If ``--retrieval-configuration-id`` is omitted, registers a
fresh, bounded default ``RetrievalConfiguration`` (fixed ``top_k``, no
filter restriction, the lexical retriever's own name/version) and prints its
id for reuse by a later invocation (including ``run_retrieval_benchmark.py``).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.run_retrieval --dataset-snapshot-id <uuid> \\
        --scenario-id <uuid> [--retrieval-configuration-id <uuid>] \\
        [--top-k 10] [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID, uuid4

from app.retrieval.lexical import LexicalRetriever
from app.retrieval.query import QUERY_CONSTRUCTION_VERSION
from app.schemas.provenance import Provenance
from app.schemas.retrieval import RetrievalConfiguration, RetrievalFilterSpecification
from app.services.commands import CreateEvidenceBundleForScenarioCommand
from app.services.retrieval import CreateEvidenceBundleForScenario
from scripts._shared import (
    add_backend_argument,
    bounded_top_k,
    build_clock,
    open_phase5a_bundles,
    print_json_object,
    run,
)

_RETRIEVAL_CONFIGURATION_SCHEMA_VERSION = "retrieval-configuration-v1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-snapshot-id", required=True, type=UUID)
    parser.add_argument("--scenario-id", required=True, type=UUID)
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
                        source_system="run_retrieval-cli",
                        source_id=str(retrieval_configuration_id),
                        retrieved_or_ingested_at=computed_at,
                    ),
                    created_at=computed_at,
                )
                await bundles.retrieval.retrieval_configurations.add(config)

            service = CreateEvidenceBundleForScenario(
                bundles.evaluation.dataset_manifests,
                bundles.retrieval.retrieval_configurations,
                retriever,
                bundles.retrieval.retrieval_runs,
                bundles.main.audit,
                clock,
            )
            bundle = await service.execute(
                CreateEvidenceBundleForScenarioCommand(
                    retrieval_configuration_id=retrieval_configuration_id,
                    dataset_snapshot_id=args.dataset_snapshot_id,
                    scenario_id=args.scenario_id,
                )
            )

            print_json_object(
                bundle_id=str(bundle.bundle_id),
                retrieval_run_id=str(bundle.retrieval_run_id),
                retrieval_configuration_id=str(retrieval_configuration_id),
                item_count=len(bundle.items),
            )

    run(_body)


if __name__ == "__main__":
    main()
