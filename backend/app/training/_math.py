"""Small numerically-stable math helpers shared across ``app.training``.

Kept dependency-free (stdlib ``math`` only) and private to this package
(leading underscore) -- these are implementation details of the
logistic-regression predictor, not part of the training contract.
"""

import math


def sigmoid(z: float) -> float:
    """Numerically stable logistic sigmoid, avoiding overflow in ``exp``
    for large-magnitude ``z`` by evaluating the equivalent form on the
    negative branch."""
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    exp_z = math.exp(z)
    return exp_z / (1.0 + exp_z)


def dot(a: tuple[float, ...], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))
