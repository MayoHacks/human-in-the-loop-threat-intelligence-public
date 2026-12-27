"""Builds and persists one ``ExplanationPacket`` (ADR-0013, Task 5A-5) --
the first CLI entry point over Task 5A-4A's ``ExplainTrustedPrediction``/
``ExplainDeterministicAssessment``.

State-changing. ``--kind logistic`` requires ``--model-id``/
``--dataset-snapshot-id``/``--scenario-id``; ``--kind rules`` requires
``--assessment-id``. Both accept optional ``--retrieval-run-id``/
``--evidence-bundle-id`` linkage.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.build_explanation_packet --kind logistic \\
        --model-id <uuid> --dataset-snapshot-id <uuid> --scenario-id <uuid> \\
        [--backend {memory,postgres}]

    python -m scripts.build_explanation_packet --kind rules \\
        --assessment-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.adapters.filesystem_artifact_store import build_filesystem_artifact_store
from app.config import get_artifact_root
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.commands import ExplainDeterministicAssessmentCommand
from app.services.explanation import ExplainDeterministicAssessment, ExplainTrustedPrediction
from app.services.training_commands import ExplainTrustedPredictionCommand
from scripts._shared import (
    add_backend_argument,
    build_clock,
    open_phase5a_bundles,
    print_json_object,
    run,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", required=True, choices=("logistic", "rules"))
    parser.add_argument("--model-id", type=UUID, default=None)
    parser.add_argument("--dataset-snapshot-id", type=UUID, default=None)
    parser.add_argument("--scenario-id", type=UUID, default=None)
    parser.add_argument("--assessment-id", type=UUID, default=None)
    parser.add_argument("--retrieval-run-id", type=UUID, default=None)
    parser.add_argument("--evidence-bundle-id", type=UUID, default=None)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.kind == "logistic":
        if args.model_id is None or args.dataset_snapshot_id is None or args.scenario_id is None:
            build_parser().error(
                "--kind logistic requires --model-id, --dataset-snapshot-id, --scenario-id"
            )
    else:
        if args.assessment_id is None:
            build_parser().error("--kind rules requires --assessment-id")

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            clock = build_clock()
            if args.kind == "logistic":
                artifact_store = build_filesystem_artifact_store(get_artifact_root())
                loader = TrustedArtifactLoader(
                    bundles.training.model_manifests,
                    bundles.training.model_artifacts,
                    bundles.training.training_runs,
                    artifact_store,
                )
                logistic_service = ExplainTrustedPrediction(
                    bundles.evaluation.dataset_manifests,
                    bundles.training.model_manifests,
                    loader,
                    bundles.retrieval.explanations,
                    bundles.main.audit,
                    clock,
                )
                packet = await logistic_service.execute(
                    ExplainTrustedPredictionCommand(
                        model_id=args.model_id,
                        dataset_snapshot_id=args.dataset_snapshot_id,
                        scenario_id=args.scenario_id,
                        retrieval_run_id=args.retrieval_run_id,
                        evidence_bundle_id=args.evidence_bundle_id,
                    )
                )
            else:
                rules_service = ExplainDeterministicAssessment(
                    bundles.main.assessments,
                    bundles.retrieval.explanations,
                    bundles.main.audit,
                    clock,
                )
                packet = await rules_service.execute(
                    ExplainDeterministicAssessmentCommand(
                        assessment_id=args.assessment_id,
                        retrieval_run_id=args.retrieval_run_id,
                        evidence_bundle_id=args.evidence_bundle_id,
                    )
                )

            print_json_object(
                explanation_id=str(packet.explanation_id),
                explanation_kind=packet.explanation_kind.value,
            )

    run(_body)


if __name__ == "__main__":
    main()
