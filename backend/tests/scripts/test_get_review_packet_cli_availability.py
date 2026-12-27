"""CLI-level regression test for the Task 6E defect fix (ADR-0014 D7 point
4): ``scripts/get_review_packet.py`` consumes the same, already-gated
``GetHumanReviewPacket`` service the HTTP API route uses, so a ``FAILED``
verification's narrative must never appear in this script's printed JSON
output either.

Invokes ``get_review_packet.main(argv)`` in-process (never a subprocess) --
mirroring ``test_cli_commands.py``'s established ``_patch_memory_bundle``
convention: rather than a real ``--backend memory`` (which builds a fresh,
unseeded bundle scoped to one CLI invocation), ``scripts._shared``'s
module-level ``build_in_memory_retrieval_repository_bundle``/
``build_in_memory_analyst_repository_bundle`` builder functions are
monkeypatched to return one pre-seeded bundle apiece, so the script's own
in-process ``asyncio.run`` sees known data. Test functions are plain,
synchronous ``def``s (never ``async def``) -- exactly like every other
``.main([...])``-invoking test in this package -- since ``main()`` itself
calls ``asyncio.run()`` internally and cannot be invoked from within an
already-running event loop."""

import asyncio
import json
from uuid import UUID

import pytest

from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
)
from app.schemas.analyst import AnalystOutput, VerificationCheckId, VerificationStatus
from scripts import get_review_packet
from tests.integration.test_review_packet_analyst_availability import (
    _CANARY_MARKER,
    _make_output,
    _make_verification_result,
    _seed_packet,
)


def _patch_memory_bundles(
    monkeypatch: pytest.MonkeyPatch,
    retrieval_bundle: InMemoryRetrievalRepositoryBundle,
    analyst_bundle: InMemoryAnalystRepositoryBundle,
) -> None:
    monkeypatch.setattr(
        "scripts._shared.build_in_memory_retrieval_repository_bundle",
        lambda **_kwargs: retrieval_bundle,
    )
    monkeypatch.setattr(
        "scripts._shared.build_in_memory_analyst_repository_bundle", lambda: analyst_bundle
    )


def test_cli_reports_not_generated_when_no_analyst_output_exists(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    retrieval_bundle, packet_id = asyncio.run(_seed_packet())
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    _patch_memory_bundles(monkeypatch, retrieval_bundle, analyst_bundle)

    get_review_packet.main(["--packet-id", str(packet_id), "--backend", "memory"])

    body = json.loads(capsys.readouterr().out)
    assert body["analyst_output"] is None
    assert body["verification_result"] is None
    assert body["analyst_composition_availability"] == "not_generated"


def test_cli_reports_available_and_prints_narrative_when_passed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def _seed() -> tuple[
        InMemoryRetrievalRepositoryBundle,
        InMemoryAnalystRepositoryBundle,
        tuple[UUID, AnalystOutput],
    ]:
        retrieval_bundle, packet_id = await _seed_packet()
        analyst_bundle = build_in_memory_analyst_repository_bundle()
        output = _make_output(packet_id=packet_id)
        await analyst_bundle.analyst_outputs.add(output)
        verification_result = _make_verification_result(
            output_id=output.output_id,
            overall_status=VerificationStatus.PASSED,
            check_id=VerificationCheckId.PROHIBITED_LANGUAGE_CHECK,
        )
        await analyst_bundle.verification_results.add(verification_result)
        return retrieval_bundle, analyst_bundle, (packet_id, output)

    retrieval_bundle, analyst_bundle, (packet_id, output) = asyncio.run(_seed())
    _patch_memory_bundles(monkeypatch, retrieval_bundle, analyst_bundle)

    get_review_packet.main(["--packet-id", str(packet_id), "--backend", "memory"])

    body = json.loads(capsys.readouterr().out)
    assert body["analyst_output"] is not None
    assert body["analyst_output"]["output_id"] == str(output.output_id)
    assert body["verification_result"] is not None
    assert body["analyst_composition_availability"] == "available"


def test_cli_never_prints_a_failed_verifications_narrative(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The regression case: a FAILED-verification ``AnalystOutput`` (with an
    embedded synthetic canary marker) is fully persisted, but the CLI's
    printed JSON must never contain ``analyst_output``/``verification_result``
    content for it -- only the honest ``agent_narrative_unavailable``
    availability marker."""

    async def _seed() -> tuple[
        InMemoryRetrievalRepositoryBundle, InMemoryAnalystRepositoryBundle, UUID
    ]:
        retrieval_bundle, packet_id = await _seed_packet()
        analyst_bundle = build_in_memory_analyst_repository_bundle()
        output = _make_output(packet_id=packet_id, canary=True)
        await analyst_bundle.analyst_outputs.add(output)
        verification_result = _make_verification_result(
            output_id=output.output_id,
            overall_status=VerificationStatus.FAILED,
            check_id=VerificationCheckId.ENTITY_VOCABULARY_CONSISTENCY,
        )
        await analyst_bundle.verification_results.add(verification_result)
        return retrieval_bundle, analyst_bundle, packet_id

    retrieval_bundle, analyst_bundle, packet_id = asyncio.run(_seed())
    _patch_memory_bundles(monkeypatch, retrieval_bundle, analyst_bundle)

    get_review_packet.main(["--packet-id", str(packet_id), "--backend", "memory"])

    raw_output = capsys.readouterr().out
    body = json.loads(raw_output)
    assert body["analyst_output"] is None
    assert body["verification_result"] is None
    assert body["analyst_composition_availability"] == "agent_narrative_unavailable"
    assert _CANARY_MARKER not in raw_output
