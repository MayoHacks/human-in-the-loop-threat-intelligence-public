"""HTTP-level tests for the Phase 6 Task 6E read-only analyst API and the
widened human-review-packet composition (ADR-0014).

Builds its own isolated ``FastAPI`` app/client per test, mirroring
``test_phase_5a_read_routes.py``'s exact ``_build_app``/``_client`` shape.
Every route under test here is a GET; every test additionally asserts
``response.request.method == "GET"`` -- matching D-API-CLI (no bounded POST
narrative-generation endpoint anywhere in this API).
"""

from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.adapters.memory import InMemoryRepositoryBundle, build_in_memory_repository_bundle
from app.adapters.memory_analyst import (
    InMemoryAnalystRepositoryBundle,
    build_in_memory_analyst_repository_bundle,
)
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_retrieval import (
    InMemoryRetrievalRepositoryBundle,
    build_in_memory_retrieval_repository_bundle,
)
from app.analyst.agent import AnalystAgentResult
from app.analyst.providers.deterministic_template import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    DeterministicTemplateAnalystProvider,
)
from app.api.app import create_app
from app.clock import FixedClock
from app.schemas.analyst import VerificationCheckId, VerificationStatus
from app.scoring.rules import RuleBasedRiskModel
from app.services.analyst import (
    GenerateAnalystNarrative,
    default_analyst_context_budget,
    in_memory_analyst_repository_session_factory,
)
from app.services.analyst_commands import GenerateAnalystNarrativeCommand
from tests.fixtures.analyst.memory_seed import seed_human_review_packet_in_memory
from tests.integration.test_review_packet_analyst_availability import (
    _CANARY_MARKER,
    _make_output,
    _make_verification_result,
)
from tests.unit.analyst.test_agent import FIXTURE_TIME, _SequentialIdFactory

_FORBIDDEN_ERROR_SUBSTRINGS = (
    "Traceback",
    "traceback",
    "Error'>",
    "<class '",
    "app.repositories",
    "app.services",
)


def _build_app(
    retrieval_repositories: InMemoryRetrievalRepositoryBundle,
    analyst_repositories: InMemoryAnalystRepositoryBundle,
) -> FastAPI:
    return create_app(
        repositories=build_in_memory_repository_bundle(),
        evaluation_repositories=build_in_memory_evaluation_repository_bundle(),
        retrieval_repositories=retrieval_repositories,
        analyst_repositories=analyst_repositories,
        clock=FixedClock(start=FIXTURE_TIME),
        risk_model=RuleBasedRiskModel(),
    )


async def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    )


async def _generate(
    retrieval_bundle: InMemoryRetrievalRepositoryBundle,
    main_bundle: InMemoryRepositoryBundle,
    analyst_bundle: InMemoryAnalystRepositoryBundle,
    packet_id: UUID,
) -> AnalystAgentResult:
    service = GenerateAnalystNarrative(
        human_review_packets=retrieval_bundle.human_review_packets,
        explanations=retrieval_bundle.explanations,
        evidence_bundles=retrieval_bundle.evidence_bundles,
        repository_session_factory=in_memory_analyst_repository_session_factory(analyst_bundle),
        audit=main_bundle.audit,
        clock=FixedClock(start=FIXTURE_TIME),
        id_factory=_SequentialIdFactory(),
        provider_id=PROVIDER_ID,
        provider_adapter_version=PROVIDER_ADAPTER_VERSION,
        provider_factory=lambda: DeterministicTemplateAnalystProvider(),
        context_budget=default_analyst_context_budget(),
        prompt_id="analyst_v1",
        prompt_version="1.0",
    )
    command = GenerateAnalystNarrativeCommand(human_review_packet_id=packet_id)
    return await service.execute(command)


# --- GET /analyst/outputs/{output_id} ---------------------------------------


async def test_get_analyst_output_returns_output_with_disclosure() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)
    result = await _generate(retrieval_bundle, main_bundle, analyst_bundle, packet_id)
    assert result.output is not None

    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/analyst/outputs/{result.output.output_id}")

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    assert body["output_id"] == str(result.output.output_id)
    assert body["disclosure"]
    assert "diagnostic_excerpt" not in body


async def test_get_analyst_output_missing_returns_404() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/analyst/outputs/{uuid4()}")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "record_not_found"
    raw = response.text
    for forbidden in _FORBIDDEN_ERROR_SUBSTRINGS:
        assert forbidden not in raw


# --- GET /analyst/verification-results/{verification_id} -------------------


async def test_get_verification_result_returns_result_with_checks() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)
    result = await _generate(retrieval_bundle, main_bundle, analyst_bundle, packet_id)
    assert result.verification is not None

    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(
            f"/api/v1/analyst/verification-results/{result.verification.verification_id}"
        )

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    assert body["verification_id"] == str(result.verification.verification_id)
    assert len(body["checks"]) == 19
    assert body["disclosure"]


async def test_get_verification_result_missing_returns_404() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/analyst/verification-results/{uuid4()}")
    assert response.status_code == 404


# --- GET /analyst/packets/{packet_id}/generation-attempts -------------------


async def test_list_generation_attempts_returns_attempts_for_packet() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)
    result = await _generate(retrieval_bundle, main_bundle, analyst_bundle, packet_id)

    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/analyst/packets/{packet_id}/generation-attempts")

    assert response.status_code == 200
    assert response.request.method == "GET"
    body = response.json()
    assert len(body) == 1
    assert body[0]["attempt_id"] == str(result.attempt.attempt_id)
    assert "failure_detail" not in body[0]


async def test_list_generation_attempts_unknown_packet_returns_empty_list() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/analyst/packets/{uuid4()}/generation-attempts")
    assert response.status_code == 200
    assert response.json() == []


# --- diagnostic_excerpt / failure_detail never exposed by any GET route -----


async def test_diagnostic_fields_never_appear_in_any_analyst_get_response_dto() -> None:
    """Structural DTO-shape check (ADR-0014 D11/D6): neither
    ``diagnostic_excerpt`` nor ``failure_detail`` is a field on any response
    DTO in ``app.api.v1.schemas.analyst`` -- not merely absent from one
    example response body."""
    from app.api.v1.schemas.analyst import (
        AnalystOutputResponse,
        GenerationAttemptResponse,
        VerificationResultResponse,
    )
    from app.api.v1.schemas.review_packets import HumanReviewPacketResponse

    for model in (
        AnalystOutputResponse,
        GenerationAttemptResponse,
        VerificationResultResponse,
        HumanReviewPacketResponse,
    ):
        assert "diagnostic_excerpt" not in model.model_fields
        assert "failure_detail" not in model.model_fields


# --- widened human-review-packet composition --------------------------------


async def test_get_review_packet_renders_fully_without_an_analyst_output() -> None:
    """A packet that has never had a narrative generated for it still
    renders fully -- ``analyst_output``/``verification_result`` are simply
    ``null``, never an error (ADR-0014's AR-2 resolution)."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["packet_id"] == str(packet_id)
    assert body["analyst_output"] is None
    assert body["verification_result"] is None
    assert body["analyst_composition_availability"] == "not_generated"


async def test_get_review_packet_includes_analyst_composition_when_present() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)
    result = await _generate(retrieval_bundle, main_bundle, analyst_bundle, packet_id)
    assert result.output is not None and result.verification is not None

    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["analyst_output"] is not None
    assert body["analyst_output"]["output_id"] == str(result.output.output_id)
    assert body["verification_result"] is not None
    assert body["verification_result"]["verification_id"] == str(
        result.verification.verification_id
    )
    assert body["analyst_composition_availability"] == "available"


# --- ADR-0014 D7 point 4 (Task 6E defect fix): FAILED verification never leaks --


async def test_get_review_packet_never_exposes_a_failed_verification_narrative() -> None:
    """A ``FAILED``-verification ``AnalystOutput`` is fully persisted but
    never reaches the default HTTP composition -- ``analyst_output``/
    ``verification_result`` stay ``null``, ``analyst_composition_availability``
    reports ``agent_narrative_unavailable``, and the response body never
    contains the synthetic canary marker embedded in the withheld
    narrative's segment text."""
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    main_bundle = build_in_memory_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    packet_id = await seed_human_review_packet_in_memory(retrieval_bundle, main_bundle)

    output = _make_output(packet_id=packet_id, canary=True)
    await analyst_bundle.analyst_outputs.add(output)
    verification_result = _make_verification_result(
        output_id=output.output_id,
        overall_status=VerificationStatus.FAILED,
        check_id=VerificationCheckId.PROHIBITED_LANGUAGE_CHECK,
    )
    await analyst_bundle.verification_results.add(verification_result)

    app = _build_app(retrieval_bundle, analyst_bundle)
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/review-packets/{packet_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["analyst_output"] is None
    assert body["verification_result"] is None
    assert body["analyst_composition_availability"] == "agent_narrative_unavailable"
    assert _CANARY_MARKER not in response.text

    # The withheld artifact remains retrievable, unchanged, through its own
    # dedicated by-id route.
    async with await _client(app) as client:
        output_response = await client.get(f"/api/v1/analyst/outputs/{output.output_id}")
        verification_response = await client.get(
            f"/api/v1/analyst/verification-results/{verification_result.verification_id}"
        )
    assert output_response.status_code == 200
    assert _CANARY_MARKER in output_response.text
    assert verification_response.status_code == 200
    assert verification_response.json()["overall_status"] == "failed"


# --- no free-text query parameter anywhere ----------------------------------


async def test_no_analyst_route_accepts_a_free_text_query_parameter() -> None:
    retrieval_bundle = build_in_memory_retrieval_repository_bundle()
    analyst_bundle = build_in_memory_analyst_repository_bundle()
    app = _build_app(retrieval_bundle, analyst_bundle)
    openapi = app.openapi()
    new_route_paths = {
        "/api/v1/analyst/outputs/{output_id}",
        "/api/v1/analyst/verification-results/{verification_id}",
        "/api/v1/analyst/packets/{packet_id}/generation-attempts",
    }
    for path, methods in openapi["paths"].items():
        if path not in new_route_paths:
            continue
        for method, operation in methods.items():
            assert method == "get"
            for parameter in operation.get("parameters", []):
                assert parameter["in"] == "path", (
                    f"{path} exposes a non-path (e.g. query-string) parameter: {parameter}"
                )
