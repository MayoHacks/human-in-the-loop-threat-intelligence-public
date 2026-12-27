"""HTTP-level tests for the review-lifecycle routes: submit, start, and
every completion disposition (APPROVE/MODIFY/REJECT/ESCALATE), transition
errors, and original-assessment preservation after MODIFIED.

Every ``FixedClock`` advance below happens between lifecycle steps so no
two audit events / reviews in the same test ever share a timestamp -- see
the module docstring convention established by
``tests/api/test_lifecycle_and_isolation.py`` at the service layer. This
avoids depending on the audit log's ``(occurred_at, event_id)`` tie-break,
whose second component is a random ``uuid4``.
"""

from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.adapters.memory_retrieval import InMemoryRetrievalRepositoryBundle
from app.adapters.postgres.retrieval_mappers import (
    recompute_bundle_checksum,
    recompute_explanation_checksum,
    recompute_human_review_packet_checksum,
)
from app.api.v1.errors import register_exception_handlers
from app.clock import FixedClock
from app.explanation.packet import assemble_rules_packet
from app.explanation.rules_explainer import compute_rule_explanation
from app.repositories.errors import TerminalReviewConflictError
from app.schemas.claims import HumanReviewPacket
from app.schemas.provenance import Provenance
from tests.api.http_factories import (
    SAMPLE_TIME,
    complete_review_payload,
    create_assessment_payload,
    evidence_item_payload,
    observed_event_payload,
    revised_assessment_payload,
    start_review_payload,
    submit_for_review_payload,
    synthetic_entity_payload,
)
from tests.fixtures.explanation.rules_explanation_fixtures import (
    build_adversarial_affiliation_assessment,
)
from tests.unit.schemas.factories import (
    make_evidence_bundle,
    make_human_review_packet,
    make_retrieval_configuration,
    make_retrieval_run,
)


async def _seed_review_packet(
    retrieval_repositories: InMemoryRetrievalRepositoryBundle, *, assessment_id: UUID
) -> HumanReviewPacket:
    """Builds and persists a minimal, real ``HumanReviewPacket`` -- with a
    real, registered linked ``ExplanationPacket`` and ``EvidenceBundle`` (so
    ``HumanReviewPacketRepository.add``'s own ownership validation passes) --
    directly against ``retrieval_repositories``, without going through the
    full ``BuildHumanReviewPacket`` orchestration. ``assessment_id`` on the
    resulting packet is the only field that matters to the
    ``reviewed_packet_id`` tests below; every other field is an arbitrary,
    internally-consistent fixture value.
    """
    assessment = build_adversarial_affiliation_assessment()
    rule_explanation = compute_rule_explanation(assessment)
    explanation_id = uuid4()
    explanation_provenance = Provenance(
        source_system="test-fixture",
        source_id=str(explanation_id),
        retrieved_or_ingested_at=SAMPLE_TIME,
    )
    explanation_packet, rule_components = assemble_rules_packet(
        rule_explanation,
        explanation_id=explanation_id,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        provenance=explanation_provenance,
        created_at=SAMPLE_TIME,
    )
    explanation_checksum = recompute_explanation_checksum(explanation_packet, [], rule_components)
    explanation_packet = explanation_packet.model_copy(update={"checksum": explanation_checksum})
    await retrieval_repositories.explanations.add(explanation_packet, [], rule_components)

    retrieval_config = make_retrieval_configuration()
    run = make_retrieval_run(retrieval_configuration_id=retrieval_config.retrieval_configuration_id)
    bundle = make_evidence_bundle(
        retrieval_run_id=run.retrieval_run_id,
        retrieval_configuration_id=run.retrieval_configuration_id,
        dataset_snapshot_id=run.dataset_snapshot_id,
        scenario_id=run.scenario_id,
        items=[],
    )
    bundle_checksum = recompute_bundle_checksum(run, [], bundle)
    bundle = bundle.model_copy(update={"checksum": bundle_checksum})
    await retrieval_repositories.retrieval_runs.add_complete_aggregate(run, [], bundle)

    packet = make_human_review_packet(
        assessment_id=assessment_id,
        explanation_id=explanation_packet.explanation_id,
        evidence_bundle_id=bundle.bundle_id,
    )
    packet_checksum = recompute_human_review_packet_checksum(packet, [], [], [])
    packet = packet.model_copy(update={"checksum": packet_checksum})
    await retrieval_repositories.human_review_packets.add(packet, [], [], [])
    return packet


async def _create_assessment(client: AsyncClient) -> str:
    """Ingests a minimal event (no evidence, no entities -- so evidence_ids
    and subject_entity_ids are empty on the resulting assessment) and
    creates an assessment from it over HTTP. Returns the assessment_id."""
    event_response = await client.post(
        "/api/v1/events", json=observed_event_payload(event_id=str(uuid4()))
    )
    assert event_response.status_code == 201
    event_id = event_response.json()["event_id"]

    created = await client.post(
        "/api/v1/assessments", json=create_assessment_payload(source_event_id=event_id)
    )
    assert created.status_code == 201
    assessment_id: str = created.json()["assessment_id"]
    return assessment_id


async def test_full_lifecycle_over_http_submit_start_approve(
    api_client: AsyncClient, api_clock: FixedClock
) -> None:
    """Ingests an entity and an evidence item alongside the event, creates
    an assessment linked to both, then drives it through submit -> start ->
    approve entirely over HTTP."""
    entity_response = await api_client.post("/api/v1/entities", json=synthetic_entity_payload())
    assert entity_response.status_code == 201
    entity_id = entity_response.json()["entity_id"]

    event_response = await api_client.post(
        "/api/v1/events",
        json=observed_event_payload(event_id=str(uuid4()), entity_ids=[entity_id]),
    )
    assert event_response.status_code == 201
    event_id = event_response.json()["event_id"]

    evidence_response = await api_client.post(
        "/api/v1/evidence",
        json=evidence_item_payload(observed_event_id=event_id),
    )
    assert evidence_response.status_code == 201

    created = await api_client.post(
        "/api/v1/assessments", json=create_assessment_payload(source_event_id=event_id)
    )
    assert created.status_code == 201
    assessment_id = created.json()["assessment_id"]
    assert created.json()["subject_entity_ids"] == [entity_id]
    assert len(created.json()["evidence_ids"]) == 1

    api_clock.advance(timedelta(minutes=1))
    submit = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/submit",
        json=submit_for_review_payload(assessment_id=assessment_id),
    )
    assert submit.status_code == 201
    assert submit.json()["action"] == "submitted_for_review"

    api_clock.advance(timedelta(minutes=1))
    start = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews/start",
        json=start_review_payload(assessment_id=assessment_id),
    )
    assert start.status_code == 201
    assert start.json()["action"] == "review_started"

    api_clock.advance(timedelta(minutes=1))
    approve = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(assessment_id=assessment_id, decision="approved"),
    )
    assert approve.status_code == 201
    body = approve.json()
    assert body["decision"] == "approved"
    assert body["assessment_id"] == assessment_id
    assert body["revised_assessment"] is None
    assert body["escalation_reason"] is None

    reviews = await api_client.get(f"/api/v1/assessments/{assessment_id}/reviews")
    assert reviews.status_code == 200
    assert [r["review_id"] for r in reviews.json()] == [body["review_id"]]

    fetched_assessment = await api_client.get(f"/api/v1/assessments/{assessment_id}")
    assert fetched_assessment.status_code == 200
    assert fetched_assessment.json()["assessment_id"] == assessment_id


async def test_reject_disposition_over_http(api_client: AsyncClient) -> None:
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="rejected",
            rationale="Not consistent with the available evidence.",
        ),
    )

    assert response.status_code == 201
    assert response.json()["decision"] == "rejected"


async def test_escalate_disposition_over_http_requires_escalation_reason(
    api_client: AsyncClient,
) -> None:
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="escalated",
            rationale="Needs senior review.",
            escalation_reason="Ambiguous adversarial affiliation.",
        ),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["decision"] == "escalated"
    assert body["escalation_reason"] == "Ambiguous adversarial affiliation."


async def test_escalated_disposition_allows_a_further_review_after_clock_advance(
    api_client: AsyncClient, api_clock: FixedClock
) -> None:
    assessment_id = await _create_assessment(api_client)

    escalate = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="escalated",
            rationale="Needs senior review.",
            escalation_reason="Ambiguous adversarial affiliation.",
        ),
    )
    assert escalate.status_code == 201

    # A second disposition after ESCALATED is only legal if reviewed_at is
    # strictly after the first review's reviewed_at -- the clock must move
    # forward first.
    api_clock.advance(timedelta(minutes=1))
    approve = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            reviewer_id="analyst-2",
            decision="approved",
            rationale="Escalation resolved; approving.",
        ),
    )

    assert approve.status_code == 201
    assert approve.json()["decision"] == "approved"

    reviews = await api_client.get(f"/api/v1/assessments/{assessment_id}/reviews")
    assert reviews.status_code == 200
    assert [r["review_id"] for r in reviews.json()] == [
        escalate.json()["review_id"],
        approve.json()["review_id"],
    ]


async def test_second_disposition_without_clock_advance_is_non_monotonic_conflict(
    api_client: AsyncClient,
) -> None:
    assessment_id = await _create_assessment(api_client)

    escalate = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="escalated",
            rationale="Needs senior review.",
            escalation_reason="Ambiguous adversarial affiliation.",
        ),
    )
    assert escalate.status_code == 201

    # Clock was never advanced -- reviewed_at ties the first review exactly.
    conflict = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            reviewer_id="analyst-2",
            decision="approved",
            rationale="Escalation resolved; approving.",
        ),
    )

    assert conflict.status_code == 409
    assert conflict.json()["code"] == "non_monotonic_review_timestamp"


async def test_reviewing_an_already_finalized_assessment_returns_409(
    api_client: AsyncClient, api_clock: FixedClock
) -> None:
    assessment_id = await _create_assessment(api_client)

    approve = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(assessment_id=assessment_id, decision="approved"),
    )
    assert approve.status_code == 201

    api_clock.advance(timedelta(minutes=1))
    second = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="rejected",
            rationale="Changed my mind.",
        ),
    )

    assert second.status_code == 409
    assert second.json()["code"] == "assessment_already_finalized"


async def test_terminal_review_conflict_error_maps_to_409_over_http() -> None:
    """Task 9C (ADR-0017 D2): the concurrent-completion race-loser error is a
    distinct, honestly-labeled 409 -- never confused with
    ``assessment_already_finalized``'s existing sequential-case mapping.

    The in-memory backend used by ``api_client`` elsewhere in this module
    has no real concurrency and cannot raise ``TerminalReviewConflictError``
    itself (ADR-0017 D2/§15.12) -- so, mirroring
    ``tests/api/test_reviewed_packet_error_mapping.py``'s established
    technique, this test exercises the real, unmodified
    ``app.api.v1.errors`` handler directly, against a throwaway route that
    raises the real exception type, independent of the review route's own
    request/response wiring.
    """
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/raise-terminal-review-conflict")
    async def _raise() -> None:
        raise TerminalReviewConflictError(
            f"assessment {uuid4()} already has a terminal HumanReview "
            "(a concurrent completion committed first)."
        )

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/raise-terminal-review-conflict")

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "terminal_review_conflict"
    raw = response.text
    assert "uq_human_reviews_one_terminal_per_assessment" not in raw
    assert "SELECT" not in raw
    assert "IntegrityError" not in raw
    assert "asyncpg" not in raw
    assert "Traceback" not in raw
    assert "traceback" not in raw


async def test_modified_disposition_preserves_the_original_assessment_over_http(
    api_client: AsyncClient,
) -> None:
    assessment_id = await _create_assessment(api_client)

    original_before = await api_client.get(f"/api/v1/assessments/{assessment_id}")
    assert original_before.status_code == 200

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="modified",
            rationale="Adjusted narrative for clarity.",
            revised_assessment=revised_assessment_payload(),
        ),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["decision"] == "modified"
    assert body["revised_assessment"] is not None
    assert body["revised_assessment"]["assessment_id"] != assessment_id
    assert body["revised_assessment"]["narrative"] == "Analyst-clarified narrative."

    original_after = await api_client.get(f"/api/v1/assessments/{assessment_id}")
    assert original_after.status_code == 200
    # The original, stored Assessment is byte-for-byte unchanged --
    # MODIFIED never mutates or replaces it, it only carries the revision
    # inside the new HumanReview record.
    assert original_after.json() == original_before.json()

    # The revised assessment was never stored as a second AssessmentRepository
    # entry -- it only exists inside the HumanReview.
    revised_lookup = await api_client.get(
        f"/api/v1/assessments/{body['revised_assessment']['assessment_id']}"
    )
    assert revised_lookup.status_code == 404
    assert revised_lookup.json()["code"] == "record_not_found"


async def test_modified_disposition_reusing_the_original_assessment_id_returns_422(
    api_client: AsyncClient,
) -> None:
    """Task 11B: ``InvalidAssessmentRevisionError`` -> ``invalid_assessment_revision``
    (422, ``app.review.workflow.submit_review``) is registered but, at Task
    11A closeout, had zero HTTP-boundary test coverage of any kind --
    reachable only via a MODIFIED decision whose ``revised_assessment``
    reuses the original ``assessment_id``, the simplest of this handler's
    three trigger conditions. No response detail may leak internal
    implementation text; only the fixed public code and a bounded message
    are asserted."""
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="modified",
            rationale="Adjusted narrative for clarity.",
            revised_assessment=revised_assessment_payload(assessment_id=assessment_id),
        ),
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "invalid_assessment_revision"
    raw = response.text
    assert "Traceback" not in raw
    assert "traceback" not in raw
    assert "app.review" not in raw
    assert '  File "' not in raw

    # The rejected revision was never persisted as a HumanReview at all.
    reviews = await api_client.get(f"/api/v1/assessments/{assessment_id}/reviews")
    assert reviews.status_code == 200
    assert reviews.json() == []


async def test_submit_for_review_missing_assessment_returns_404(api_client: AsyncClient) -> None:
    missing_id = str(uuid4())
    response = await api_client.post(
        f"/api/v1/assessments/{missing_id}/submit",
        json=submit_for_review_payload(assessment_id=missing_id),
    )

    assert response.status_code == 404
    assert response.json()["code"] == "record_not_found"


async def test_start_review_missing_assessment_returns_404(api_client: AsyncClient) -> None:
    missing_id = str(uuid4())
    response = await api_client.post(
        f"/api/v1/assessments/{missing_id}/reviews/start",
        json=start_review_payload(assessment_id=missing_id),
    )

    assert response.status_code == 404
    assert response.json()["code"] == "record_not_found"


async def test_missing_rationale_is_rejected_by_the_api(api_client: AsyncClient) -> None:
    """``rationale`` has a domain-level minimum length of 1 (``SafeText``),
    enforced when ``HumanReview`` is constructed inside the service layer --
    not by the request DTO itself (``CompleteReviewRequest.rationale`` is a
    plain, unconstrained ``str``). The bare pydantic ``ValidationError`` this
    raises deep in domain-model construction is translated by a dedicated
    exception handler (``app.api.v1.errors``) into the same 422
    ``validation_error`` envelope FastAPI's own request-body validation
    uses, so callers see one consistent contract for input-validation
    failures regardless of where they were caught. The response body must
    not leak pydantic internals: no ``url`` (docs link), no ``ctx``
    (internal exception context), no ``input`` (raw echoed value), and no
    Python class name or module path."""
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(assessment_id=assessment_id, rationale=""),
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert "traceback" not in response.text.lower()
    assert "pydantic" not in response.text.lower()
    for error in body["details"]["errors"]:
        assert "url" not in error
        assert "ctx" not in error
        assert "input" not in error


async def test_missing_escalation_reason_on_escalate_is_rejected_by_the_api(
    api_client: AsyncClient,
) -> None:
    """Mirrors ``test_missing_rationale_is_rejected_by_the_api``: an
    ESCALATED decision with no ``escalation_reason`` fails a domain-level
    ``HumanReview`` validator, and is translated the same way into a 422
    ``validation_error`` with a sanitised error list -- no ``url``, no
    ``ctx``, no ``input``, and no Python class name or module path leaked
    into the response body."""
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id,
            decision="escalated",
            rationale="Needs senior review.",
            escalation_reason=None,
        ),
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert "traceback" not in response.text.lower()
    assert "pydantic" not in response.text.lower()
    for error in body["details"]["errors"]:
        assert "url" not in error
        assert "ctx" not in error
        assert "input" not in error


async def test_complete_review_with_non_json_simple_request_body_is_rejected(
    api_client: AsyncClient,
) -> None:
    """Task 10E.2 CSRF/cross-origin threat-model regression (ADR-0018 D10,
    corrected planning analysis).

    CORS governs whether a browser script may *read* a cross-origin
    response -- it does not gate whether a same-shape request can be
    constructed and sent in the first place. A CORS-"simple" request (one
    requiring no preflight at all -- e.g. a plain HTML
    ``<form enctype="application/x-www-form-urlencoded">`` POST) is not
    gated on ``Content-Type`` by this route's own body parsing: the
    ``CompleteReviewRequest`` body parameter is parsed as JSON by FastAPI
    regardless of the asserted ``Content-Type`` header. A form-encoded body
    is not, and cannot be made to be, well-formed JSON at the same time, so
    this request fails body parsing -- 422 ``validation_error`` -- never
    201, and never constructs a ``HumanReview``. This is the actual, narrow
    reason this specific forgery shape fails; it is not because the origin
    or the ``Content-Type`` header itself was rejected -- this project's
    CORS policy plays no role in this test (httpx's in-process
    ``ASGITransport`` does not enforce CORS, exactly like a same-origin
    request or a direct non-browser caller would not either). See
    ``tests/api/test_cors_policy.py`` for the separate, CORS-*method-list*
    -only tests Task 10E.2 also added.
    """
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        content="reviewer_id=forged-reviewer&decision=approved&rationale=forged",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"

    reviews = await api_client.get(f"/api/v1/assessments/{assessment_id}/reviews")
    assert reviews.status_code == 200
    assert reviews.json() == []


async def test_audit_history_retrieval_and_ordering_on_distinct_timestamps_over_http(
    api_client: AsyncClient, api_clock: FixedClock
) -> None:
    assessment_id = await _create_assessment(api_client)

    api_clock.advance(timedelta(minutes=1))
    submit = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/submit",
        json=submit_for_review_payload(assessment_id=assessment_id),
    )
    assert submit.status_code == 201

    api_clock.advance(timedelta(minutes=1))
    start = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews/start",
        json=start_review_payload(assessment_id=assessment_id),
    )
    assert start.status_code == 201

    api_clock.advance(timedelta(minutes=1))
    approve = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(assessment_id=assessment_id, decision="approved"),
    )
    assert approve.status_code == 201

    audit = await api_client.get(f"/api/v1/assessments/{assessment_id}/audit-events")

    assert audit.status_code == 200
    events = audit.json()
    assert [e["action"] for e in events] == [
        "created",
        "submitted_for_review",
        "review_started",
        "approved",
    ]
    timestamps = [e["occurred_at"] for e in events]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == len(timestamps)
    assert {e["subject_id"] for e in events} == {assessment_id}


async def test_audit_history_for_unknown_assessment_is_empty_over_http(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get(f"/api/v1/assessments/{uuid4()}/audit-events")

    assert response.status_code == 200
    assert response.json() == []


# --- Task 8E: reviewed_packet_id threading (ADR-0016) -----------------------
#
# Every existing test above already proves that omitting reviewed_packet_id
# still works (it is never sent in any of their payloads); no redundant
# "omitted still works" test is added here.


async def test_complete_review_with_valid_reviewed_packet_id_is_accepted(
    api_client: AsyncClient, api_app: FastAPI
) -> None:
    assessment_id = await _create_assessment(api_client)
    packet = await _seed_review_packet(
        api_app.state.retrieval_repositories, assessment_id=UUID(assessment_id)
    )

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id, reviewed_packet_id=str(packet.packet_id)
        ),
    )

    assert response.status_code == 201
    assert response.json()["reviewed_packet_id"] == str(packet.packet_id)


async def test_complete_review_with_nonexistent_reviewed_packet_id_returns_404(
    api_client: AsyncClient,
) -> None:
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id, reviewed_packet_id=str(uuid4())
        ),
    )

    assert response.status_code == 404
    assert response.json()["code"] == "record_not_found"


async def test_complete_review_with_ownership_mismatched_reviewed_packet_id_returns_422(
    api_client: AsyncClient, api_app: FastAPI
) -> None:
    assessment_id = await _create_assessment(api_client)
    other_assessment_id = await _create_assessment(api_client)
    packet = await _seed_review_packet(
        api_app.state.retrieval_repositories, assessment_id=UUID(other_assessment_id)
    )

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id, reviewed_packet_id=str(packet.packet_id)
        ),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "reviewed_packet_ownership_error"


async def test_complete_review_with_malformed_reviewed_packet_id_returns_422(
    api_client: AsyncClient,
) -> None:
    assessment_id = await _create_assessment(api_client)

    response = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(assessment_id=assessment_id, reviewed_packet_id="not-a-uuid"),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


async def test_list_assessment_reviews_surfaces_reviewed_packet_id(
    api_client: AsyncClient, api_app: FastAPI
) -> None:
    assessment_id = await _create_assessment(api_client)
    packet = await _seed_review_packet(
        api_app.state.retrieval_repositories, assessment_id=UUID(assessment_id)
    )

    completed = await api_client.post(
        f"/api/v1/assessments/{assessment_id}/reviews",
        json=complete_review_payload(
            assessment_id=assessment_id, reviewed_packet_id=str(packet.packet_id)
        ),
    )
    assert completed.status_code == 201

    reviews = await api_client.get(f"/api/v1/assessments/{assessment_id}/reviews")

    assert reviews.status_code == 200
    body = reviews.json()
    assert len(body) == 1
    assert body[0]["reviewed_packet_id"] == str(packet.packet_id)
