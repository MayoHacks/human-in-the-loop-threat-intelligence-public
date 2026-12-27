"""Pairing of a label-blind predictor input with its ground-truth label.

An ``EvaluationCase`` is assembled and consumed only inside the benchmark
runner and metrics code (later tasks under ADR-0011) -- never passed to
``Predictor.predict()``, which only ever receives ``case.input``. Keeping
``EvaluationCase`` (which carries the label) entirely separate from
``PredictorInput`` (which never does) is what keeps the label from leaking
to a predictor: no predictor implementation ever sees an ``EvaluationCase``
at all.
"""

from pydantic import BaseModel, ConfigDict

from app.evaluation.predictor import PredictorInput
from app.labeling.labels import LabelResult


class EvaluationCase(BaseModel):
    """One benchmark case: a label-blind ``PredictorInput`` alongside the
    ``LabelResult`` it will be scored against.

    Only benchmark/metrics code should ever unpack this model's ``label``
    field. Predictor implementations must only ever receive ``.input``.
    """

    model_config = ConfigDict(frozen=True)

    input: PredictorInput
    label: LabelResult
