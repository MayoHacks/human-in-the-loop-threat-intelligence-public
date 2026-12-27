from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from tests.unit.schemas.factories import (
    make_evidence_item,
    make_observed_event,
    make_provenance,
    make_source_record,
)

NAIVE = datetime(2025, 6, 1)
NON_UTC = datetime(2025, 6, 1, tzinfo=timezone(timedelta(hours=5)))
VALID_UTC = datetime(2025, 6, 1, tzinfo=UTC)


def test_provenance_rejects_naive_datetime() -> None:
    with pytest.raises(ValidationError):
        make_provenance(retrieved_or_ingested_at=NAIVE)


def test_provenance_rejects_non_utc_offset() -> None:
    with pytest.raises(ValidationError):
        make_provenance(retrieved_or_ingested_at=NON_UTC)


def test_provenance_accepts_utc_datetime() -> None:
    assert make_provenance(retrieved_or_ingested_at=VALID_UTC).retrieved_or_ingested_at == VALID_UTC


def test_source_record_rejects_naive_collected_at() -> None:
    with pytest.raises(ValidationError):
        make_source_record(collected_at=NAIVE)


def test_evidence_item_rejects_non_utc_collected_at() -> None:
    with pytest.raises(ValidationError):
        make_evidence_item(collected_at=NON_UTC)


def test_observed_event_rejects_naive_occurred_at() -> None:
    with pytest.raises(ValidationError):
        make_observed_event(occurred_at=NAIVE)


def test_observed_event_rejects_observed_before_occurred() -> None:
    with pytest.raises(ValidationError):
        make_observed_event(
            occurred_at=VALID_UTC,
            observed_at=VALID_UTC - timedelta(hours=1),
        )


def test_observed_event_accepts_observed_after_occurred() -> None:
    event = make_observed_event(
        occurred_at=VALID_UTC,
        observed_at=VALID_UTC + timedelta(hours=1),
    )
    assert event.observed_at > event.occurred_at
