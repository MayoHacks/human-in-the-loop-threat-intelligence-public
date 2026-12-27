"""Generates one analyst narrative for an already-built ``HumanReviewPacket``
(ADR-0014, Task 6E) -- the only mutating entry point over
``GenerateAnalystNarrative``. State-changing.

CLI-only, per ADR-0014's API/CLI boundary: no HTTP route ever triggers
narrative generation. Uses whichever provider ``ANALYST_PROVIDER`` selects
(``app.services.analyst.resolve_configured_analyst_provider``) --
``"deterministic"`` (the default) or ``"anthropic"`` (Task 6F's
``AnthropicAnalystProvider``, requiring ``ANTHROPIC_API_KEY``/
``ANALYST_MODEL_ID``).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.generate_analyst_narrative --packet-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID, uuid4

from app.clock import SystemClock
from app.services.analyst import (
    DEFAULT_ANALYST_PROMPT_ID,
    DEFAULT_ANALYST_PROMPT_VERSION,
    GenerateAnalystNarrative,
    default_analyst_context_budget,
    resolve_configured_analyst_provider,
)
from app.services.analyst_commands import GenerateAnalystNarrativeCommand
from scripts._shared import (
    add_backend_argument,
    open_analyst_repository_session_factory,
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
        provider_id, provider_adapter_version, provider_factory = (
            resolve_configured_analyst_provider()
        )
        async with (
            open_phase5a_bundles(args.backend) as bundles,
            open_analyst_repository_session_factory(args.backend) as repository_session_factory,
        ):
            service = GenerateAnalystNarrative(
                human_review_packets=bundles.retrieval.human_review_packets,
                explanations=bundles.retrieval.explanations,
                evidence_bundles=bundles.retrieval.evidence_bundles,
                repository_session_factory=repository_session_factory,
                audit=bundles.main.audit,
                clock=SystemClock(),
                id_factory=uuid4,
                provider_id=provider_id,
                provider_adapter_version=provider_adapter_version,
                provider_factory=provider_factory,
                context_budget=default_analyst_context_budget(),
                prompt_id=DEFAULT_ANALYST_PROMPT_ID,
                prompt_version=DEFAULT_ANALYST_PROMPT_VERSION,
            )
            result = await service.execute(
                GenerateAnalystNarrativeCommand(human_review_packet_id=args.packet_id)
            )
            print_json_object(
                attempt_id=str(result.attempt.attempt_id),
                status=result.attempt.status.value,
                failure_category=(
                    result.attempt.failure_category.value
                    if result.attempt.failure_category is not None
                    else None
                ),
                analyst_output_id=(
                    str(result.output.output_id) if result.output is not None else None
                ),
                verification_id=(
                    str(result.verification.verification_id)
                    if result.verification is not None
                    else None
                ),
                overall_status=(
                    result.verification.overall_status.value
                    if result.verification is not None
                    else None
                ),
            )

    run(_body)


if __name__ == "__main__":
    main()
