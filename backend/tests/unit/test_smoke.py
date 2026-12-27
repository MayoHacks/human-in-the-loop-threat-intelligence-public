from datetime import UTC, datetime

from app.schemas import Provenance


def test_provenance_requires_is_synthetic_and_validates() -> None:
    provenance = Provenance(
        source_system="synthetic-fixture-generator",
        source_id="evt-0001",
        retrieved_or_ingested_at=datetime.now(UTC),
        transformation_chain=["ingested"],
        is_synthetic=True,
    )

    assert provenance.is_synthetic is True
    assert provenance.transformation_chain == ["ingested"]
