"""Security regression tests for Phase 12 Task 12B structured logging
(ADR-0019 D3): the credential/raw-provider-response leakage discipline
ADR-0014 already established must extend to this new logging surface.
Alongside the existing ``test_real_data_indicators.py``/
``test_theming_boundaries.py`` negative-leakage tests in this package.
"""

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.adapters.memory import build_in_memory_repository_bundle
from app.adapters.memory_analyst import build_in_memory_analyst_repository_bundle
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import build_in_memory_retrieval_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.api.app import create_app
from app.observability import configure_logging, get_logger, log_event
from app.observability.logging import JsonFormatter
from app.schemas.analyst import (
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AnalystNarrativeSegmentDraft,
    AnalystSegmentKind,
)
from app.services.analyst import in_memory_analyst_repository_session_factory
from scripts import generate_analyst_narrative
from scripts._shared import Phase5ABundles
from tests.fixtures.analyst.memory_seed import seed_human_review_packet_in_memory

_ANTHROPIC_SENTINEL = "SECRET_MUST_NOT_APPEAR"
_DB_SENTINEL = "SECRET_DB_CREDENTIAL_MUST_NOT_APPEAR"
_PROVIDER_SENTINEL = "RAW_PROVIDER_RESPONSE_MUST_NOT_APPEAR"


def _formatted_records(records: list[Any]) -> str:
    formatter = JsonFormatter()
    return "\n".join(formatter.format(record) for record in records)


def test_no_credential_appears_in_real_application_lifecycle_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Drives a real, unmodified 12B logging path -- ``create_app()``'s
    actual lifespan (``application.started``/``application.stopped``) plus
    the CLI's ``cli.completed`` event -- with both of this system's
    credential-shaped environment variables set to sentinel values, and
    proves neither sentinel ever appears in any captured, formatted record.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", _ANTHROPIC_SENTINEL)
    monkeypatch.setenv(
        "DATABASE_URL", f"postgresql+asyncpg://user:{_DB_SENTINEL}@host/db"
    )
    configure_logging(level="INFO")
    caplog.clear()

    app = create_app()
    with TestClient(app):
        pass

    log_event(get_logger("cli"), "cli.completed", component="cli")

    combined = _formatted_records(caplog.records)
    assert _ANTHROPIC_SENTINEL not in combined
    assert _DB_SENTINEL not in combined


class _FakeLeakyAnalystProvider:
    """A fake ``AnalystModelProvider`` (mirrors the
    ``backend/tests/unit/analyst/test_agent.py`` stub-provider pattern and
    ``backend/tests/integration/test_generate_analyst_narrative_service.py``'s
    own custom-provider-factory convention) whose narrative text contains a
    sentinel standing in for a raw, un-sanitized provider response -- this
    test proves the existing, unmodified 12B call sites never surface it,
    without adding any new logging call inside ``app/analyst/``."""

    provider_id = "fake-leaky-test-provider"
    provider_adapter_version = "fake-leaky-test-provider-v1"

    async def generate_narrative(
        self, request: AnalystGenerationRequest
    ) -> AnalystGenerationResult:
        return AnalystGenerationResult(
            provider_id=self.provider_id,
            provider_adapter_version=self.provider_adapter_version,
            provider_model_id="fake-leaky-test-model",
            segments=(
                AnalystNarrativeSegmentDraft(
                    segment_kind=AnalystSegmentKind.ABSTENTION_STATEMENT,
                    text=(
                        "No grounded citation was available in scope for this "
                        f"assessment. {_PROVIDER_SENTINEL}"
                    ),
                    cited_citation_ids=(),
                ),
            ),
        )


def test_no_raw_provider_response_appears_in_cli_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Drives ``scripts/generate_analyst_narrative.py``'s real ``main()`` --
    through ``_shared.run()``, so ``cli.completed`` fires for real -- against
    a real, fully-seeded ``HumanReviewPacket`` and a fake provider that
    returns a sentinel narrative, then asserts the sentinel never appears in
    any captured, formatted log record.

    Deliberately a plain ``def``, not ``async def``: ``main()`` calls
    ``asyncio.run(...)`` itself (``scripts._shared.run``), which raises if
    invoked from inside an already-running event loop -- exactly the loop
    ``asyncio_mode = "auto"`` would open for an ``async def`` test, mirroring
    ``test_cli_commands.py``'s own established convention. The one ``await``
    this test needs (seeding) runs through its own explicit
    ``asyncio.run(...)`` call, before ``main()`` runs.
    """
    configure_logging(level="INFO")
    caplog.clear()

    main_bundle = build_in_memory_repository_bundle()
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = asyncio.run(
        seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)
    )

    bundles = Phase5ABundles(
        main=main_bundle,
        evaluation=build_in_memory_evaluation_repository_bundle(),
        training=build_in_memory_training_repository_bundle(),
        retrieval=retrieval_bundle,
    )

    @asynccontextmanager
    async def _fake_open_phase5a_bundles(backend: str) -> Any:
        yield bundles

    @asynccontextmanager
    async def _fake_open_analyst_repository_session_factory(backend: str) -> Any:
        yield in_memory_analyst_repository_session_factory(analyst_bundle)

    monkeypatch.setattr(
        generate_analyst_narrative,
        "resolve_configured_analyst_provider",
        lambda: (
            "fake-leaky-test-provider",
            "fake-leaky-test-provider-v1",
            lambda: _FakeLeakyAnalystProvider(),
        ),
    )
    monkeypatch.setattr(
        generate_analyst_narrative, "open_phase5a_bundles", _fake_open_phase5a_bundles
    )
    monkeypatch.setattr(
        generate_analyst_narrative,
        "open_analyst_repository_session_factory",
        _fake_open_analyst_repository_session_factory,
    )

    generate_analyst_narrative.main(["--packet-id", str(packet_id), "--backend", "memory"])

    assert any(record.message == "cli.completed" for record in caplog.records)
    combined = _formatted_records(caplog.records)
    assert _PROVIDER_SENTINEL not in combined
