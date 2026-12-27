"""Builds and persists one ``HumanReviewPacket`` (ADR-0013, Task 5A-5) --
the first CLI entry point over Task 5A-4B's ``BuildHumanReviewPacket``.

State-changing.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.build_review_packet --explanation-id <uuid> \\
        --evidence-bundle-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.commands import BuildHumanReviewPacketCommand
from app.services.review_packet import BuildHumanReviewPacket
from scripts._shared import (
    add_backend_argument,
    build_clock,
    open_phase5a_bundles,
    print_json_object,
    run,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--explanation-id", required=True, type=UUID)
    parser.add_argument("--evidence-bundle-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            service = BuildHumanReviewPacket(
                bundles.main.assessments,
                bundles.retrieval.explanations,
                bundles.retrieval.evidence_bundles,
                bundles.retrieval.evidence_chunks,
                bundles.main.reviews,
                bundles.retrieval.human_review_packets,
                bundles.main.audit,
                build_clock(),
            )
            packet = await service.execute(
                BuildHumanReviewPacketCommand(
                    explanation_id=args.explanation_id,
                    evidence_bundle_id=args.evidence_bundle_id,
                )
            )
            print_json_object(
                packet_id=str(packet.packet_id),
                explanation_id=str(packet.explanation_id),
                evidence_bundle_id=str(packet.evidence_bundle_id),
            )

    run(_body)


if __name__ == "__main__":
    main()
