"""Phase 4A evaluation API v1 DTOs (ADR-0011).

Read-only: there is no request DTO here because no route in
``app.api.v1.routes.evaluation`` ever creates or mutates a dataset manifest
or benchmark run -- both are produced out-of-band (CLI/script), never via
HTTP (see that module's docstring). Every response type below carries a
non-empty ``disclosure`` field: a security-reviewed, load-bearing
requirement (ADR-0011 Section G.2), not optional polish -- every synthetic
evaluation result surfaced through this API must be accompanied by a plain
statement of its synthetic-benchmark-only scope.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DatasetManifestResponse(BaseModel):
    """Response-side mirror of a stored ``DatasetManifest``.

    ``disclosure`` is mandatory and non-empty (ADR-0011 Section G.2): every
    dataset manifest surfaced via this API must carry a plain statement that
    its metrics measure recovery of synthetic generator structure, not
    general real-world predictive validity.
    """

    model_config = ConfigDict(frozen=True)

    dataset_id: UUID
    schema_version: str
    generator_name: str
    generator_version: str
    seed: int
    scenario_count: int
    feature_set_version: str
    label_definition_version: str
    created_at: datetime
    row_count: int
    class_counts: dict[str, int]
    checksum: str
    disclosure: str = Field(min_length=1)


class MetricResultResponse(BaseModel):
    """Response-side mirror of one stored ``MetricResultRecord``.

    Carries no ``disclosure`` field of its own -- it is always returned
    nested inside a ``BenchmarkRunDetailResponse``, whose own ``disclosure``
    field covers every metric result attached to that run.
    """

    model_config = ConfigDict(frozen=True)

    subgroup: str | None
    metrics: dict[str, object]


class BenchmarkRunSummaryResponse(BaseModel):
    """Response-side summary of a stored ``BenchmarkRunRecord``, for the
    list endpoint.

    ``disclosure`` is mandatory and non-empty (ADR-0011 Section G.2): every
    benchmark run surfaced via this API must carry a plain statement that
    its metrics measure recovery of synthetic generator structure, not
    general real-world predictive validity.
    """

    model_config = ConfigDict(frozen=True)

    benchmark_run_id: UUID
    dataset_id: UUID
    predictor_name: str
    predictor_version: str
    status: str
    created_at: datetime
    disclosure: str = Field(min_length=1)


class BenchmarkRunDetailResponse(BaseModel):
    """Response-side detail of a stored ``BenchmarkRunRecord`` plus all of
    its ``MetricResultRecord``s, for the single-run endpoint.

    ``disclosure`` is mandatory and non-empty (ADR-0011 Section G.2): every
    benchmark run surfaced via this API must carry a plain statement that
    its metrics measure recovery of synthetic generator structure, not
    general real-world predictive validity.
    """

    model_config = ConfigDict(frozen=True)

    benchmark_run_id: UUID
    dataset_id: UUID
    predictor_name: str
    predictor_version: str
    status: str
    config: dict[str, object]
    environment: dict[str, str]
    warnings: list[dict[str, object]]
    created_at: datetime
    disclosure: str = Field(min_length=1)
    metrics: list[MetricResultResponse]
