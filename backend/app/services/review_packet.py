"""``BuildHumanReviewPacket`` application service (ADR-0013, Task 5A-4B).

Performs the full, deterministic, sixteen-step composition flow: resolve
trusted assessment/inference -> resolve ``ExplanationPacket`` -> resolve
``EvidenceBundle`` -> resolve registered documents/chunks -> validate
ownership (the repository layer's job at write time, see
``app.repositories.retrieval_interfaces.HumanReviewPacketRepository.add``)
-> construct claims -> construct citations from bundle members only ->
construct claim-evidence links -> preserve uncertainty/abstention ->
construct the complete packet -> (evaluation-truth isolation is a
structural property enforced by ``app.schemas.claims`` never carrying such
a field -- nothing to check at runtime here) -> compute canonical checksum
-> persist the complete aggregate -> persist the audit event -> commit in
one unit-of-work -> return typed output.

Performs the one I/O call ``ReviewRepository.list_for_assessment(...)``
itself and passes the already-loaded, most-recent ``HumanReview | None``
into the pure ``app.claims.review_packet.compose_human_review_packet``
composition function (plan section J's I/O-boundary design) -- this
service never calls ``submit_review()`` and never constructs a
``HumanReview`` itself.

One transaction owns the packet + all its children
(``HumanReviewPacketRepository.add`` is a single, atomic unit-of-work
call); the audit-event append goes through the SEPARATE, pre-existing
``AuditRepository``, called strictly after that write succeeds -- the same
accepted, deliberate consequence ``ExplainTrustedPrediction``/
``ExplainDeterministicAssessment`` already document: a failed transaction
can never produce a misleading successful audit record.
"""

from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.postgres.retrieval_mappers import recompute_human_review_packet_checksum
from app.audit.service import record_event
from app.claims.review_packet import compose_human_review_packet
from app.clock import Clock
from app.repositories.analyst_interfaces import (
    AnalystOutputRepository,
    VerificationResultRepository,
)
from app.repositories.interfaces import AssessmentRepository, AuditRepository, ReviewRepository
from app.repositories.retrieval_interfaces import (
    EvidenceBundleRepository,
    EvidenceChunkRepository,
    ExplanationRepository,
    HumanReviewPacketRepository,
)
from app.schemas.analyst import (
    AnalystCompositionAvailability,
    AnalystOutput,
    VerificationResult,
    VerificationStatus,
)
from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.enums import AuditAction, ExplanationKind
from app.schemas.provenance import Provenance
from app.schemas.review import HumanReview
from app.services.claims import resolve_claims_citations_and_links
from app.services.commands import BuildHumanReviewPacketCommand

_PACKET_SCHEMA_VERSION = "human-review-packet-v1"
_PROVENANCE_SOURCE_SYSTEM = "human-review-packet-builder"

# ADR-0014 D7 point 4: only a VerificationResult whose overall_status is on
# this explicit allowlist is composed into the *default* human-review view.
# Deliberately an allowlist (membership check), never a blocklist
# (`!= VerificationStatus.FAILED`) -- a hypothetical future VerificationStatus
# member is excluded by default (fail-closed) unless explicitly added here,
# not accidentally treated as eligible. See GetHumanReviewPacket.execute.
_ELIGIBLE_VERIFICATION_STATUSES: frozenset[VerificationStatus] = frozenset(
    {VerificationStatus.PASSED, VerificationStatus.PASSED_WITH_UNVERIFIED_PROPERTIES}
)


class _GeneratedId(BaseModel):
    """A single fresh id, produced via a ``default_factory=uuid4`` field --
    mirrors ``app.services.explanation``'s/``app.services.retrieval``'s
    identical ``_GeneratedId``/``_new_id`` indirection."""

    model_config = ConfigDict(frozen=True)

    value: UUID = Field(default_factory=uuid4)


def _new_id() -> UUID:
    return _GeneratedId().value


class BuildHumanReviewPacket:
    """Constructs and persists a complete ``HumanReviewPacket`` aggregate
    (packet + claims + citations + links) for one already-registered
    ``ExplanationPacket``/``EvidenceBundle`` pair. See module docstring for
    the full required sequence."""

    def __init__(
        self,
        assessments: AssessmentRepository,
        explanations: ExplanationRepository,
        evidence_bundles: EvidenceBundleRepository,
        evidence_chunks: EvidenceChunkRepository,
        reviews: ReviewRepository,
        human_review_packets: HumanReviewPacketRepository,
        audit: AuditRepository,
        clock: Clock,
    ) -> None:
        self._assessments = assessments
        self._explanations = explanations
        self._evidence_bundles = evidence_bundles
        self._evidence_chunks = evidence_chunks
        self._reviews = reviews
        self._human_review_packets = human_review_packets
        self._audit = audit
        self._clock = clock

    async def execute(self, command: BuildHumanReviewPacketCommand) -> HumanReviewPacket:
        # 1-2. Resolve the trusted ExplanationPacket (RecordNotFoundError
        # propagates unchanged for an unknown id -- a dedicated failure
        # path that short-circuits before any persistence/audit call).
        explanation, _features, _rules = await self._explanations.get(command.explanation_id)

        # 1. Resolve the trusted assessment (DETERMINISTIC_RULES path) --
        # the LOGISTIC_REGRESSION path has no Assessment to resolve at all
        # (a Phase 2 Assessment concept does not apply to a trained-model
        # inference), mirroring ExplanationPacket's own kind-conditional
        # assessment_id/model_id duality.
        assessment = None
        if explanation.explanation_kind == ExplanationKind.DETERMINISTIC_RULES:
            assert explanation.assessment_id is not None
            assessment = await self._assessments.get(explanation.assessment_id)

        # 3. Resolve the trusted EvidenceBundle.
        evidence_bundle = await self._evidence_bundles.get(command.evidence_bundle_id)

        computed_at = self._clock.now()

        # 4, 6-9. Resolve registered chunks, construct claims, construct
        # citations from bundle members only, construct links (all I/O +
        # pure construction, see app.services.claims's own docstring).
        claims, citations, links = await resolve_claims_citations_and_links(
            evidence_chunks=self._evidence_chunks,
            explanation=explanation,
            evidence_bundle=evidence_bundle,
            assessment=assessment,
            created_at=computed_at,
        )

        # 10 (partial). Resolve the current human-review disposition, if
        # any -- read-only; never writes a HumanReview. append-only, so
        # more than one review may exist -- the most recent by
        # reviewed_at wins, mirroring HumanReviewPacketRepository
        # .get_for_assessment's own latest-wins selection rule.
        human_review = None
        if explanation.assessment_id is not None:
            prior_reviews = await self._reviews.list_for_assessment(explanation.assessment_id)
            if prior_reviews:
                human_review = max(prior_reviews, key=lambda review: review.reviewed_at)

        packet_id = _new_id()
        provenance = Provenance(
            source_system=_PROVENANCE_SOURCE_SYSTEM,
            source_id=str(packet_id),
            retrieved_or_ingested_at=computed_at,
        )

        # 9-11. Compose the complete packet (pure), preserving
        # uncertainty/abstention verbatim from the explanation.
        packet = compose_human_review_packet(
            packet_id=packet_id,
            schema_version=_PACKET_SCHEMA_VERSION,
            explanation=explanation,
            evidence_bundle=evidence_bundle,
            assessment=assessment,
            human_review=human_review,
            created_at=computed_at,
            provenance=provenance,
        )

        # 12. Compute the canonical checksum (Decision 4).
        checksum = recompute_human_review_packet_checksum(packet, claims, citations, links)
        packet = packet.model_copy(update={"checksum": checksum})

        # 13. Persist the complete aggregate atomically -- ownership/
        # checksum validation happens inside this call, before any row is
        # written (see HumanReviewPacketRepository.add's docstring).
        await self._human_review_packets.add(packet, claims, citations, links)

        # 14-15. Persist the audit event (separate, non-atomic call, after
        # the aggregate write succeeds -- see module docstring).
        audit_event = record_event(
            action=AuditAction.HUMAN_REVIEW_PACKET_BUILT,
            subject_type="HumanReviewPacket",
            subject_id=packet.packet_id,
            actor=_PROVENANCE_SOURCE_SYSTEM,
            actor_type="human_review_packet_generator",
            occurred_at=computed_at,
            new_state="built",
            reason=(
                f"Human-review packet {packet.packet_id} built from explanation "
                f"{explanation.explanation_id} and evidence bundle {evidence_bundle.bundle_id}."
            ),
            provenance=provenance,
            details={
                "explanation_id": str(explanation.explanation_id),
                "evidence_bundle_id": str(evidence_bundle.bundle_id),
                "explanation_kind": explanation.explanation_kind.value,
                "claim_count": str(len(claims)),
                "citation_count": str(len(citations)),
            },
        )
        await self._audit.append(audit_event)

        # 16. Return typed output.
        return packet


class GetHumanReviewPacket:
    """Loads one complete ``HumanReviewPacket`` aggregate by ``packet_id``
    via ``HumanReviewPacketRepository.get`` (Task 5A-5, ADR-0013), plus --
    additively, backward-compatibly (ADR-0014's AR-2 resolution, Task 6E) --
    the latest ``(AnalystOutput, VerificationResult)`` sibling pair for that
    packet, if any analyst narrative has been generated for it yet.
    Read-only -- appends no audit event.

    Mirrors ``ExplanationRepository``'s existing ``(packet, feature_contributions,
    rule_components)`` tuple-return convention: this is a widened *return
    shape*, never a change to the frozen ``HumanReviewPacket`` schema itself.

    If ``AnalystOutputRepository.get_latest_for_packet`` returns ``None``
    (no analyst narrative generated yet for this packet), the fifth tuple
    element is ``None`` -- a legitimate, expected state, never an error. If
    it returns an ``AnalystOutput``, ``VerificationResultRepository
    .get_for_output`` is called next and is **not** treated as optional: per
    ADR-0014 D7's atomic three-row transaction guarantee, a
    ``VerificationResult`` always exists whenever an ``AnalystOutput`` does,
    so a ``RecordNotFoundError`` here would be a genuine data-integrity
    defect, not an expected ``None`` case, and is left to propagate
    unchanged.

    **Default-composition eligibility gate (ADR-0014 D7 point 4, Task 6E
    defect fix).** The latest ``(AnalystOutput, VerificationResult)`` pair
    is only ever returned as the fifth tuple element (and therefore only
    ever reaches the API mapper/CLI) when ``VerificationResult
    .overall_status`` is on ``_ELIGIBLE_VERIFICATION_STATUSES``'s explicit
    allowlist. This is a *service-layer* gate -- every caller of this
    service (the HTTP route and ``scripts/get_review_packet.py`` alike) sees
    an already-gated result; neither is trusted to re-derive eligibility
    itself. The sixth tuple element, ``AnalystCompositionAvailability``,
    always additionally distinguishes "no attempt exists yet"
    (``NOT_GENERATED``) from "an attempt exists but is not eligible for
    default composition" (``AGENT_NARRATIVE_UNAVAILABLE``) from "composed
    normally" (``AVAILABLE``) -- ``analyst_composition`` alone is ``None``
    in both of the first two cases, so a caller that only inspects
    ``analyst_composition`` observes identical, safe behavior to before this
    fix; ``AnalystCompositionAvailability`` is purely additive. This gate
    never touches the underlying persisted rows -- an ineligible
    ``AnalystOutput``/``VerificationResult`` remains fully retrievable,
    unchanged, through ``GetAnalystOutput``/``GetVerificationResult``/
    ``ListGenerationAttempts`` (``app.services.analyst``).
    """

    def __init__(
        self,
        human_review_packets: HumanReviewPacketRepository,
        analyst_outputs: AnalystOutputRepository | None = None,
        verification_results: VerificationResultRepository | None = None,
        reviews: ReviewRepository | None = None,
    ) -> None:
        self._human_review_packets = human_review_packets
        self._analyst_outputs = analyst_outputs
        self._verification_results = verification_results
        self._reviews = reviews

    async def execute(
        self, packet_id: UUID
    ) -> tuple[
        HumanReviewPacket,
        list[AnalysisClaim],
        list[EvidenceCitation],
        list[ClaimEvidenceLink],
        tuple[AnalystOutput, VerificationResult] | None,
        AnalystCompositionAvailability,
    ]:
        packet, claims, citations, links = await self._human_review_packets.get(packet_id)
        return await self._compose(packet, claims, citations, links)

    async def execute_for_assessment(
        self, assessment_id: UUID
    ) -> tuple[
        HumanReviewPacket,
        list[AnalysisClaim],
        list[EvidenceCitation],
        list[ClaimEvidenceLink],
        tuple[AnalystOutput, VerificationResult] | None,
        AnalystCompositionAvailability,
    ]:
        """Task 10D.1 (ADR-0018 D17's stop-and-propose contingency): the
        assessment-keyed sibling of ``execute()``, resolving the packet via
        ``HumanReviewPacketRepository.get_for_assessment`` -- the packet
        with the latest ``created_at`` for ``assessment_id``, ties broken
        by ``packet_id`` ascending (unchanged repository semantics; not
        modified by this method) -- instead of by ``packet_id``. Raises
        ``RecordNotFoundError`` if no packet has been built yet for this
        assessment, exactly as ``get_for_assessment`` itself does -- a
        legitimate, expected state (an assessment may exist long before any
        packet is built for it, or the id may not name a real assessment at
        all; both produce the identical, honest 404 here, since this method
        never separately checks assessment existence), never an error to
        hide. Never requires a ``HumanReview`` to exist first: this is a
        pure query over already-built ``HumanReviewPacket`` rows, entirely
        independent of review state -- ``HumanReview.reviewed_packet_id``
        is never consulted here or anywhere in this class."""
        packet, claims, citations, links = await self._human_review_packets.get_for_assessment(
            assessment_id
        )
        return await self._compose(packet, claims, citations, links)

    async def _compose(
        self,
        packet: HumanReviewPacket,
        claims: list[AnalysisClaim],
        citations: list[EvidenceCitation],
        links: list[ClaimEvidenceLink],
    ) -> tuple[
        HumanReviewPacket,
        list[AnalysisClaim],
        list[EvidenceCitation],
        list[ClaimEvidenceLink],
        tuple[AnalystOutput, VerificationResult] | None,
        AnalystCompositionAvailability,
    ]:
        """Shared analyst-output/verification-result composition tail for
        ``execute()``/``execute_for_assessment()`` -- extracted (Task
        10D.1) so the two public entry points (by ``packet_id`` vs. by
        ``assessment_id``) can never diverge in default-composition-
        eligibility behavior (ADR-0014 D7 point 4)."""
        analyst_composition: tuple[AnalystOutput, VerificationResult] | None = None
        availability = AnalystCompositionAvailability.NOT_GENERATED
        if self._analyst_outputs is not None and self._verification_results is not None:
            output = await self._analyst_outputs.get_latest_for_packet(packet.packet_id)
            if output is not None:
                verification_result = await self._verification_results.get_for_output(
                    output.output_id
                )
                if verification_result.overall_status in _ELIGIBLE_VERIFICATION_STATUSES:
                    analyst_composition = (output, verification_result)
                    availability = AnalystCompositionAvailability.AVAILABLE
                else:
                    availability = AnalystCompositionAvailability.AGENT_NARRATIVE_UNAVAILABLE

        return packet, claims, citations, links, analyst_composition, availability

    async def get_current_review(self, assessment_id: UUID) -> HumanReview | None:
        """The latest ``HumanReview`` for ``assessment_id``, or ``None``.

        Additive, separately-callable method (ADR-0016 D8, corrected -- see
        the amendment note in ``docs/adr/0016-...md``): does **not** change
        ``execute()``'s return arity, which stays the existing 6-tuple.
        Returns ``None`` if no ``ReviewRepository`` was injected at
        construction, or if the assessment has no reviews yet. When more
        than one review exists, the most recent by ``reviewed_at`` wins --
        the same latest-wins selection rule ``BuildHumanReviewPacket`` and
        ``HumanReviewPacketRepository.get_for_assessment`` already use.
        """
        if self._reviews is None:
            return None
        reviews = await self._reviews.list_for_assessment(assessment_id)
        if not reviews:
            return None
        return max(reviews, key=lambda review: review.reviewed_at)
