"""Reads one persisted ``HumanReviewPacket`` aggregate by ``packet_id``
(ADR-0013, Task 5A-5) -- read-only, via ``GetHumanReviewPacket``.

Additively widened (ADR-0014, Task 6E, resolves AR-2): also reports the
latest analyst ``(AnalystOutput, VerificationResult)`` pair for this packet,
if any analyst narrative has been generated for it yet -- ``null``/``null``
otherwise, never an error.

Further widened (ADR-0014 D7 point 4, Task 6E defect fix): the
``analyst_output``/``verification_result`` fields printed below are always
whatever ``GetHumanReviewPacket.execute`` -- the same service the HTTP API
route uses -- already gated; this script never re-derives eligibility and
never prints an ineligible artifact's narrative content. A new
``analyst_composition_availability`` field (``not_generated`` /
``agent_narrative_unavailable`` / ``available``) is always printed alongside
so a caller can honestly distinguish "never attempted" from "attempted but
withheld" from "composed" without ever seeing withheld narrative text.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_review_packet --packet-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.review_packet import GetHumanReviewPacket
from scripts._shared import (
    add_backend_argument,
    open_analyst_bundle,
    open_phase5a_bundles,
    print_json_object,
    run,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with (
            open_phase5a_bundles(args.backend) as bundles,
            open_analyst_bundle(args.backend) as analyst_bundle,
        ):
            service = GetHumanReviewPacket(
                bundles.retrieval.human_review_packets,
                analyst_bundle.analyst_outputs,
                analyst_bundle.verification_results,
            )
            (
                packet,
                claims,
                citations,
                links,
                analyst_composition,
                availability,
            ) = await service.execute(args.packet_id)
            # analyst_composition is already gated by the service -- never
            # ``None`` unless generation is either absent or ineligible for
            # default composition (ADR-0014 D7 point 4); never re-derived
            # here.
            analyst_output = (
                analyst_composition[0] if analyst_composition is not None else None
            )
            verification_result = (
                analyst_composition[1] if analyst_composition is not None else None
            )
            print_json_object(
                packet=packet,
                claims=claims,
                citations=citations,
                links=links,
                analyst_output=analyst_output,
                verification_result=verification_result,
                analyst_composition_availability=availability.value,
            )

    run(_body)


if __name__ == "__main__":
    main()
