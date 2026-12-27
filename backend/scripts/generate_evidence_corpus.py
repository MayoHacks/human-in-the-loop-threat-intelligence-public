"""Registers a dataset snapshot, then generates and registers its
deterministic, synthetic evidence corpus (plus ground-truth labels)
(ADR-0013, Task 5A-5) -- the first CLI entry point over Task 4A's
``BuildDatasetSnapshot``, Task 5A-2A's ``RegisterEvidenceCorpus``, and Task
5A-1's generator.

State-changing: persists a ``DatasetManifest`` via ``BuildDatasetSnapshot``
(Phase 4A) -- every downstream Task 5A-3 retrieval/benchmark call resolves
its scenario set against a real, registered ``DatasetManifest`` row, never
an independently-derived id -- persists an ``EvidenceCorpusManifest``/
``EvidenceDocument``\\ s/``EvidenceChunk``\\ s via ``RegisterEvidenceCorpus``,
then registers every generated ``RetrievalGroundTruthLabel`` via
``RetrievalGroundTruthRepository.add`` -- a CLI-level composition of three
independently-scoped writes, never a change to any already-committed
service's own contract.

The resulting ``dataset_snapshot_id`` is printed in the output for the
caller to pass to ``run_retrieval.py``/``run_retrieval_benchmark.py``.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.generate_evidence_corpus --seed 7 --scenario-count 4 \\
        [--backend {memory,postgres}]
"""

import argparse

from app.evaluation.splitting import SplitConfig
from app.schemas.evidence_corpus import ChunkingConfig, EvidenceCorpusManifest
from app.services.commands import BuildDatasetSnapshotCommand, RegisterEvidenceCorpusCommand
from app.services.evaluation import BuildDatasetSnapshot
from app.services.evidence_corpus import RegisterEvidenceCorpus
from scripts._shared import (
    add_backend_argument,
    build_clock,
    open_phase5a_bundles,
    print_json_object,
    run,
)
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset

_FEATURE_SET_VERSION = "featureset-2026.1"
_LABEL_DEFINITION_VERSION = "labeldef-2026.1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--scenario-count", required=True, type=int)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            clock = build_clock()
            snapshot_service = BuildDatasetSnapshot(bundles.evaluation.dataset_manifests, clock)
            dataset_manifest, _warnings = await snapshot_service.execute(
                BuildDatasetSnapshotCommand(
                    seed=args.seed,
                    scenario_count=args.scenario_count,
                    feature_set_version=_FEATURE_SET_VERSION,
                    label_definition_version=_LABEL_DEFINITION_VERSION,
                    split_config=SplitConfig(),
                )
            )
            dataset_snapshot_id = dataset_manifest.dataset_id

            scenarios = generate_dataset(seed=args.seed, count=args.scenario_count)
            config = EvidenceCorpusGeneratorConfig(
                documents_per_scenario_range=(2, 4),
                config_version="v1",
                chunking=ChunkingConfig(
                    max_chars=400, min_chars=50, overlap_chars=20, version="v1"
                ),
            )
            generation_result = generate_evidence_corpus(
                scenarios, dataset_snapshot_id, config, seed=args.seed
            )

            corpus_service = RegisterEvidenceCorpus(
                bundles.retrieval.evidence_corpus_manifests,
                bundles.retrieval.evidence_documents,
                bundles.retrieval.evidence_chunks,
                bundles.main.audit,
                clock,
            )
            manifest: EvidenceCorpusManifest = await corpus_service.execute(
                RegisterEvidenceCorpusCommand(
                    manifest=generation_result.manifest,
                    documents=generation_result.documents,
                    chunks=generation_result.chunks,
                )
            )

            for label in generation_result.ground_truth_labels:
                await bundles.retrieval.retrieval_ground_truth_labels.add(label)

            print_json_object(
                dataset_snapshot_id=str(dataset_snapshot_id),
                manifest_id=str(manifest.manifest_id),
                document_count=manifest.document_count,
                chunk_count=manifest.chunk_count,
                ground_truth_label_count=len(generation_result.ground_truth_labels),
            )

    run(_body)


if __name__ == "__main__":
    main()
