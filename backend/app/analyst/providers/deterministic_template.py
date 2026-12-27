"""``DeterministicTemplateAnalystProvider`` (Phase 6 Task 6B, ADR-0014 D3).

The permanent, credential-free default ``AnalystModelProvider``
implementation: no network call, no credential, no randomness, no wall-clock
read. It restates the request's already-bounded, provider-neutral content
(``AnalystGenerationRequest.available_citation_ids``) through fixed,
checked-in template functions, mirroring ``app.claims.templates``'s exact
construction discipline -- plain f-string functions with only numeric/id
substitution, never free-form narrative.

Deliberately simple by design (ADR-0014 D3, plan Task 6B): this provider
does not simulate sophisticated LLM reasoning. Since ``AnalystGenerationRequest``
carries no raw claims/citations objects (only ``available_citation_ids``, the
closed set of citation ids the provider may cite -- see
``app.analyst.interfaces`` module docstring on the provider's context-
selection boundary), this provider's only grounded material is that id set:
it produces one ``SUPPORTING_SYNTHESIS`` segment citing every available
citation id (bounded to at most ``request.context_budget.max_segments``
entries, defensively re-applying the same ceiling the context builder already
enforced when it built ``available_citation_ids``), or, when no citation id
is available at all, one ``ABSTENTION_STATEMENT`` segment stating that no
grounded citation was available in scope. It never invents a citation id
outside ``available_citation_ids``.

Byte-for-byte reproducible: identical ``AnalystGenerationRequest`` input
always produces an identical ``AnalystGenerationResult`` output. Mints no
``output_id``/``segment_id``/``attempt_id``/``created_at`` -- those are
Task 6E's ``AnalystAgent`` hydration-boundary responsibility (ADR-0014 D2).
"""

from app.schemas.analyst import (
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AnalystNarrativeSegmentDraft,
    AnalystSegmentKind,
)

PROVIDER_ID = "deterministic"
PROVIDER_ADAPTER_VERSION = "deterministic-provider-v1"
PROVIDER_MODEL_ID = "deterministic-template-v1"

# A short, fixed literal -- never free text describing what happened
# internally (no hidden-reasoning/chain-of-thought surface).
_FINISH_REASON = "deterministic_complete"


def _supporting_synthesis_text(*, citation_count: int) -> str:
    return (
        f"The retrieved evidence set includes {citation_count} citation(s) supporting "
        "this assessment; see cited references for detail."
    )


def _no_grounded_citation_text() -> str:
    return "No grounded citation was available in scope for this assessment."


class DeterministicTemplateAnalystProvider:
    """Credential-free, network-free ``AnalystModelProvider`` implementation
    (ADR-0014 D3). ``provider_id``/``provider_adapter_version`` are plain
    class attributes, satisfying the ``AnalystModelProvider`` Protocol's
    instance-attribute shape."""

    provider_id: str = PROVIDER_ID
    provider_adapter_version: str = PROVIDER_ADAPTER_VERSION

    async def generate_narrative(
        self, request: AnalystGenerationRequest
    ) -> AnalystGenerationResult:
        """Resolves immediately -- ``async`` only to satisfy the Protocol
        (ADR-0014 D2); no ``await`` on any I/O ever occurs here."""
        max_citations = request.context_budget.max_segments
        bounded_citation_ids = tuple(request.available_citation_ids[:max_citations])

        if bounded_citation_ids:
            segments = (
                AnalystNarrativeSegmentDraft(
                    segment_kind=AnalystSegmentKind.SUPPORTING_SYNTHESIS,
                    text=_supporting_synthesis_text(citation_count=len(bounded_citation_ids)),
                    cited_citation_ids=bounded_citation_ids,
                ),
            )
        else:
            segments = (
                AnalystNarrativeSegmentDraft(
                    segment_kind=AnalystSegmentKind.ABSTENTION_STATEMENT,
                    text=_no_grounded_citation_text(),
                    cited_citation_ids=(),
                ),
            )

        return AnalystGenerationResult(
            provider_id=self.provider_id,
            provider_adapter_version=self.provider_adapter_version,
            provider_model_id=PROVIDER_MODEL_ID,
            segments=segments,
            finish_reason=_FINISH_REASON,
        )
