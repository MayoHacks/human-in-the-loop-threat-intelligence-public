"""The default in-memory composition roots validate a review packet's human
decision against the same bundle's reviews (Phase 14 task C6, Codex review of
the pull request).

``InMemoryHumanReviewPacketRepository`` only checks a packet's decision fields
when it was constructed with a ``ReviewRepository``; these tests pin that the
three production in-memory composition roots (the API app, the MCP runtime, and
the CLI bundles) all pass their own main bundle's ``reviews`` in. Behavior of the
check itself is covered in ``tests/contract/test_claims_repositories.py``.
"""

import asyncio

import pytest

from app.api.app import create_app
from app.mcp.server import build_runtime
from scripts import _shared


def _reviews_seen_by_packet_repository(retrieval_bundle: object) -> object:
    # The attribute is private by design; this is a wiring assertion only.
    return retrieval_bundle.human_review_packets._reviews  # type: ignore[attr-defined]


def test_api_in_memory_app_wires_its_reviews_into_the_packet_repository() -> None:
    app = create_app()

    assert _reviews_seen_by_packet_repository(app.state.retrieval_repositories) is (
        app.state.repositories.reviews
    )


def test_mcp_in_memory_runtime_wires_its_reviews_into_the_packet_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "memory")

    runtime = build_runtime()

    assert runtime.memory_bundle is not None
    assert runtime.memory_retrieval_bundle is not None
    assert _reviews_seen_by_packet_repository(runtime.memory_retrieval_bundle) is (
        runtime.memory_bundle.reviews
    )


def test_cli_in_memory_bundles_wire_their_reviews_into_the_packet_repository() -> None:
    async def _check() -> None:
        async with _shared.open_phase5a_bundles("memory") as bundles:
            assert _reviews_seen_by_packet_repository(bundles.retrieval) is bundles.main.reviews

    asyncio.run(_check())
