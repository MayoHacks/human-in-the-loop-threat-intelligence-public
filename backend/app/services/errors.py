"""Application-layer errors (Phase 3A; ADR-0009).

All subclass ``app.errors.DomainError`` -- the single shared root the API
layer (task 3/4) will map to HTTP statuses -- rather than introducing a
second, parallel error hierarchy.
"""

from app.errors import DomainError


class ApplicationServiceError(DomainError):
    """Base class for errors raised by ``app.services`` use cases, distinct
    from the repository-layer errors in ``app.repositories.errors`` and the
    domain-rule errors in ``app.review.errors``. Both of those are allowed
    to propagate through a service unchanged -- this base is only for
    violations that originate in the service layer itself."""


class SyntheticDataViolationError(ApplicationServiceError):
    """Raised by an ingestion use case when a payload's ``Provenance`` does
    not attest a synthetic-generator origin.

    This is an ATTESTATION gate, not verification: every domain model's
    ``is_synthetic`` field is typed ``Literal[True]``, so checking it is a
    no-op -- it can never be ``False``. The only meaningful structural gate
    available is provenance, so ingestion requires
    ``provenance.origin_type == ProvenanceOrigin.SYNTHETIC_GENERATOR`` with a
    populated ``generation_metadata`` (generator name, version, seed,
    generated_at). ``Provenance``'s own validator already couples the two,
    so this only proves the payload *claims* a named generator run -- it is
    not proof the content is genuinely synthetic. ``reject_real_data_indicators``
    (``app.schemas.validators``) remains a separate, heuristic PII guard and
    is not strengthened or replaced by this gate.
    """
