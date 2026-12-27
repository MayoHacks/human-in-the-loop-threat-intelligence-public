from app.errors import DomainError


class RepositoryError(DomainError):
    """Base class for repository-layer domain errors.

    Every repository adapter -- the in-memory one now, a future PostgreSQL
    one in Phase 3B -- raises only these types, never an adapter-specific
    exception (a SQLAlchemy ``IntegrityError``, a KeyError), so the API
    layer maps from one root regardless of which adapter is wired in.
    """


class RecordNotFoundError(RepositoryError):
    """No record exists for the given identifier.

    Raised by any ``get``-style lookup (a single record addressed by its
    own id) that finds nothing. Methods that list records by a foreign key
    (e.g. ``list_for_event``) are not lookups by primary identifier and
    return an empty list instead of raising this -- see each repository
    Protocol's docstring in ``app.repositories.interfaces``.
    """


class DuplicateIdentifierError(RepositoryError):
    """An ``add``/``append`` call reused an identifier already present in
    the store. Every aggregate's identifier is assigned once at
    construction (via each schema's ``default_factory=uuid4``) and is
    never reassigned, so a duplicate on write always indicates a caller
    error, not a legitimate update path -- there is no update path."""


class ConcurrentLifecycleModificationError(RepositoryError):
    """Raised by ``ModelManifestRepository.apply_lifecycle_transition``
    (ADR-0012) when the caller-supplied ``expected_state_version`` does not
    match the model's currently stored ``state_version`` -- either a real
    concurrent modification by another actor, or a stale read the caller
    must re-fetch and retry against, never silently retried by the
    repository itself."""


class InvalidLifecycleEventError(RepositoryError):
    """Raised by ``ModelManifestRepository.add``/``.apply_lifecycle_transition``
    (ADR-0012) when a supplied ``ModelLifecycleEventRecord`` does not have
    the required shape for its position in the sequence -- the initial
    event must have ``previous_state=None``, ``new_state=TRAINED``, and
    ``state_version=0``; every later event's ``state_version`` must equal
    ``expected_state_version + 1`` exactly, preventing any version gap."""


class EvaluationLinkageConflictError(RepositoryError):
    """Raised by ``ModelManifestRepository.record_evaluation`` (ADR-0012)
    when ``model_manifests.evaluation_linkage`` is already set for the
    given ``model_id`` -- a model can be linked to a benchmark run at most
    once; a second attempt (whether from a genuine re-evaluation attempt or
    a concurrent racing call) is rejected rather than silently overwriting
    the existing linkage."""


class ArtifactStoreError(RepositoryError):
    """Base class for errors raised by an ``app.repositories.artifact_store
    .ArtifactStore`` implementation. A generic root (rather than one type
    per implementation) since callers only ever depend on the Protocol,
    never a concrete adapter."""


class ArtifactPathConfinementError(ArtifactStoreError):
    """Raised when a resolved artifact path would fall outside the
    configured artifact root, or when any path component along the way is
    absolute, contains a parent-traversal (``..``) segment, is a symlink,
    or is a Windows junction (ADR-0012 Task #7). Raised before any file
    content is ever read or written -- never after."""


class ArtifactNotFoundError(ArtifactStoreError):
    """Raised by ``ArtifactStore.read`` when no file exists at the resolved,
    confined path for a given ``artifact_key``."""


class ArtifactIntegrityError(ArtifactStoreError):
    """Raised when a freshly written or freshly read artifact's recomputed
    checksum does not match the expected value, or when a path resolves to
    an unexpected file type (not a plain regular file) -- a partially
    written or tampered file is never treated as valid."""


class ArtifactTooLargeError(ArtifactStoreError):
    """Raised when an artifact's on-disk size exceeds the approved maximum
    (``app.training.artifact.MAX_ARTIFACT_SIZE_BYTES``), checked before any
    byte is read into memory for parsing."""


class ChecksumIntegrityError(RepositoryError):
    """Raised when a persisted ``EvidenceDocument``/``EvidenceChunk``'s
    recomputed content checksum does not match its stored
    ``content_checksum`` -- at write time (the supplied checksum disagrees
    with the recomputed one) or at load time (the persisted content no
    longer matches its stored checksum). A mismatched or corrupted record is
    never treated as valid; the repository never silently recalculates and
    overwrites the stored checksum."""


class OwnershipIntegrityError(RepositoryError):
    """Raised when a ``RankedEvidenceItem``'s referenced evidence does not
    belong to the same ``dataset_snapshot_id``/``scenario_id`` as the
    ``RetrievalRun``/``EvidenceBundle`` it's being persisted under, or when
    the caller-supplied ownership fields disagree with the actual,
    registered relationship resolved from Task 5A-2A's evidence tables.
    Never silently corrected -- a disagreement always fails the write."""


class ExplanationAggregateError(RepositoryError):
    """Raised when an ``ExplanationPacket`` aggregate's child-record family
    does not match its ``explanation_kind`` (ADR-0013, Task 5A-4A, plan
    section H/L) -- a ``LOGISTIC_REGRESSION`` packet with zero
    ``FeatureContribution`` rows, any ``RuleExplanationComponent`` rows, or
    both; a ``DETERMINISTIC_RULES`` packet with the symmetric problem; or a
    packet with no matching child rows at all (neither family). Also raised
    when a child row's ``explanation_id`` does not match the packet it is
    being persisted alongside in the same ``add`` call -- the same
    "resolve and compare before insert, never trust a caller-supplied
    linkage on its own" discipline ``OwnershipIntegrityError`` already
    established for Task 5A-2B's cross-snapshot/cross-scenario ownership.
    Never silently corrected -- a mismatch always rejects the whole write,
    before any row is written."""


class ApprovedModelConflictError(RepositoryError):
    """Raised by ``ModelManifestRepository.apply_lifecycle_transition``
    (ADR-0012) when a transition would set ``current_status =
    APPROVED_FOR_SYNTHETIC_EVALUATION`` while another model already holds
    that status for the same ``(feature_set_version,
    label_definition_version)`` contract -- enforced at the database layer
    by a partial unique index, never silently demoting the existing holder.
    An explicit, separate retirement transition on the existing holder is
    required before another model may be approved for the same contract."""


class TerminalReviewConflictError(RepositoryError):
    """Raised by ``PostgresReviewRepository.add`` (ADR-0017 D2) when a
    concurrent ``CompleteAssessmentReview`` call already committed a
    terminal (APPROVED/MODIFIED/REJECTED) ``HumanReview`` for the same
    ``assessment_id`` first -- enforced at the database layer by the
    ``uq_human_reviews_one_terminal_per_assessment`` partial unique index,
    the last-line-of-defense for the race window the existing
    application-level ``is_finalized()`` pre-check cannot close on its
    own. Propagates unchanged through ``CompleteAssessmentReview.execute``
    (never modified by this task) to the API/CLI boundary, where a new,
    narrow handler maps it to the same HTTP 409 and the same bounded-
    error-mapping convention already used for
    ``AssessmentAlreadyFinalizedError``, so the race loser and the
    ordinary sequential case present the same *kind* of user-facing
    outcome (a 409 conflict) under a distinct, honestly-labeled code."""


class ReviewedPacketOwnershipError(RepositoryError):
    """Raised by ``CompleteAssessmentReview.execute`` (ADR-0016 D7) when a
    ``HumanReview.reviewed_packet_id`` is supplied, the referenced
    ``HumanReviewPacket`` exists, that packet's own ``assessment_id`` is not
    ``None``, and it does not equal the command's ``assessment_id`` -- a
    reviewer's provenance reference must point at a packet drawn from the
    same Assessment being reviewed, never silently accepted otherwise."""


class ReviewedPacketRepositoryUnavailableError(RepositoryError):
    """Raised by ``CompleteAssessmentReview.execute`` (ADR-0016 D7) when a
    ``HumanReview.reviewed_packet_id`` is supplied but no
    ``HumanReviewPacketRepository`` was injected into
    ``CompleteAssessmentReview`` -- the referenced packet cannot be
    validated, so the write is refused (fail closed) rather than persisting
    an unvalidated packet reference."""
