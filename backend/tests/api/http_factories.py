"""JSON request-body builders for the HTTP-level API test suite.

Every builder returns a plain ``dict`` matching one of the request DTOs in
``app.api.v1.schemas`` exactly -- these are deliberately hand-built JSON
payloads, not domain objects serialized through a mapper, so the tests that
use them exercise the real HTTP/JSON boundary (request validation included)
rather than bypassing it.

``provenance_payload`` defaults to ``origin_type: "synthetic_generator"``
with populated ``generation_metadata`` -- the shape every ingestion route
requires to pass the synthetic-data attestation gate (``app.services.
ingestion``). Tests that specifically exercise the *rejection* path pass
``origin_type="ingested_source"`` (or omit ``generation_metadata``) via the
``**overrides`` kwarg.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

SAMPLE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _iso(value: datetime) -> str:
    return value.isoformat()


def provenance_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "source_system": "operation-tabletop-generator",
        "source_id": "fixture-1",
        "retrieved_or_ingested_at": _iso(SAMPLE_TIME),
        "transformation_chain": [],
        "origin_type": "synthetic_generator",
        "generation_metadata": {
            "generator_name": "operation-tabletop-generator",
            "generator_version": "0.1.0",
            "seed": 42,
            "generated_at": _iso(SAMPLE_TIME),
        },
    }
    payload.update(overrides)
    return payload


def non_synthetic_provenance_payload(**overrides: Any) -> dict[str, Any]:
    """A provenance payload that fails the synthetic-data attestation gate:
    default ``origin_type`` (``ingested_source``) with no generation
    metadata."""
    payload: dict[str, Any] = {
        "source_system": "some-external-feed",
        "source_id": "fixture-1",
        "retrieved_or_ingested_at": _iso(SAMPLE_TIME),
        "transformation_chain": [],
    }
    payload.update(overrides)
    return payload


def observed_event_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "category": "force_protection_anomaly",
        "occurred_at": _iso(SAMPLE_TIME),
        "observed_at": _iso(SAMPLE_TIME),
        "entity_ids": [],
        "summary": "Fixture event summary.",
        "provenance": provenance_payload(),
    }
    payload.update(overrides)
    return payload


def evidence_item_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "evidence_type": "direct_observation",
        "reliability": "medium",
        "corroboration_status": "uncorroborated",
        "content": "Fixture evidence content.",
        "collected_at": _iso(SAMPLE_TIME),
        "provenance": provenance_payload(),
    }
    payload.update(overrides)
    return payload


def synthetic_entity_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "entity_type": "organization",
        "affiliation": "neutral",
        "display_name": "Meridian Logistics Corp",
        "attributes": {},
        "provenance": provenance_payload(),
    }
    payload.update(overrides)
    return payload


def create_assessment_payload(source_event_id: UUID, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "source_event_id": str(source_event_id),
        "actor": "rule-based-risk-model",
    }
    payload.update(overrides)
    return payload


def submit_for_review_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "submitted_by": "system",
        "actor_type": "system",
    }
    payload.update(overrides)
    return payload


def start_review_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "reviewer_id": "analyst-1",
    }
    payload.update(overrides)
    return payload


def revised_assessment_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "subject_entity_ids": [],
        "evidence_ids": [],
        "risk_score": 0.4,
        "risk_tier": "moderate",
        "risk_factors": [],
        "confidence": {"score": 0.5, "basis": "Fixture basis."},
        "uncertainty": {
            "level": "moderate",
            "lower_bound": None,
            "upper_bound": None,
            "rationale": "Fixture rationale.",
        },
        "narrative": "Analyst-clarified narrative.",
        "information_gaps": [],
        "generated_at": _iso(SAMPLE_TIME),
        "model_version": "0.1.0",
        "provenance": provenance_payload(),
    }
    payload.update(overrides)
    return payload


def complete_review_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "reviewer_id": "analyst-1",
        "decision": "approved",
        "rationale": "Consistent with the available evidence.",
    }
    payload.update(overrides)
    return payload
