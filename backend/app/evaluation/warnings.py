"""Non-fatal evaluation warnings (ADR-0011).

Some conditions encountered while building a dataset split or snapshot are
worth surfacing to a caller without aborting the operation -- for example,
a synthetic dataset that is small enough that one split ends up with fewer
positive or negative examples than a configured minimum. ``EvaluationWarning``
is the shared, structured shape every such condition is reported through,
so downstream code (CLI output, a later benchmark report, an API response)
has one warning shape to render rather than ad hoc strings.
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict


class EvaluationWarning(BaseModel):
    """One non-fatal condition surfaced during dataset/split construction.

    ``scenario_id`` is ``None`` for warnings that describe a property of an
    entire split or dataset rather than a single scenario.
    """

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    scenario_id: UUID | None = None
