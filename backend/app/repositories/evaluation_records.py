"""Row-shaped Pydantic types for Phase 4A evaluation-record persistence
(ADR-0011).

``app.evaluation.benchmark.BenchmarkRunResult`` bundles a whole benchmark run
into one pure, in-memory object -- but persistence decomposes it into three
tables (``benchmark_runs``, ``metric_results``, ``predictions``; see
``app.db.evaluation_models``) with independently-assigned row ids. This
module defines only the shapes that decomposition produces; the
decomposition itself (splitting one ``BenchmarkRunResult`` into a
``BenchmarkRunRecord`` plus a list of ``MetricResultRecord``/
``PredictionRecord`` rows, each with a freshly assigned id) is a later
service-layer task's responsibility, not this module's.

Every type here is frozen, matching every other Pydantic model in this
codebase (``app.schemas``, ``app.evaluation``, ``app.labeling``), and is
addressed only by domain types -- no SQLAlchemy type appears here, mirroring
``app.repositories.interfaces``'s own module docstring rule.
"""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.evaluation.metrics import MetricsReport
from app.evaluation.predictor import PredictionResult
from app.evaluation.warnings import EvaluationWarning
from app.labeling.labels import LabelResult
from app.schemas.validators import UtcDatetime


class BenchmarkRunRecord(BaseModel):
    """The ``benchmark_runs`` row for one benchmark run.

    Carries everything about a run except its per-metric and per-prediction
    detail, which are persisted separately as ``MetricResultRecord`` and
    ``PredictionRecord`` rows addressed by the same ``benchmark_run_id``.
    """

    model_config = ConfigDict(frozen=True)

    benchmark_run_id: UUID
    dataset_id: UUID
    predictor_name: str
    predictor_version: str
    status: Literal["completed", "failed"]
    config_manifest: dict[str, Any]
    environment: dict[str, str]
    warnings: list[EvaluationWarning]
    disclosure: str = Field(min_length=1)
    created_at: UtcDatetime


class MetricResultRecord(BaseModel):
    """One ``metric_results`` row: one ``MetricsReport`` for one run, either
    the aggregate report or one subgroup's report.

    ``subgroup`` is ``None`` for the aggregate (test-split) report and a
    subgroup key (e.g. an ``EventCategory`` value or a label severity value)
    for a per-subgroup report -- see
    ``app.evaluation.benchmark.BenchmarkRunResult.subgroup_by_category`` /
    ``.subgroup_by_severity``.
    """

    model_config = ConfigDict(frozen=True)

    metric_result_id: UUID
    benchmark_run_id: UUID
    subgroup: str | None
    metrics: MetricsReport
    created_at: UtcDatetime


class PredictionRecord(BaseModel):
    """One ``predictions`` row: one scenario's label and predicted verdict
    for one benchmark run.
    """

    model_config = ConfigDict(frozen=True)

    prediction_id: UUID
    benchmark_run_id: UUID
    scenario_id: UUID
    split: str
    label: LabelResult
    predicted: PredictionResult
    created_at: UtcDatetime
