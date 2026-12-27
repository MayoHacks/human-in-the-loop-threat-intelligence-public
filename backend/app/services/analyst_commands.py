"""Command DTO for Phase 6's one mutating analyst use case (ADR-0014, Task
6E).

Mirrors ``app.services.commands``'s existing convention exactly (see that
module's docstring): only a mutating use case gets a Command here.
``GenerateAnalystNarrative`` is Phase 6's only mutating use case
(``GetAnalystOutput``/``GetVerificationResult``/``ListGenerationAttempts``
are pure lookups that take a plain identifier directly on ``execute``, per
that same convention). Kept as its own sibling module (rather than an
addition to ``app.services.commands``) since Phase 6 is a new, siblinged
package family (ADR-0014's "Consequences" section) -- mirrors how
``app/analyst/`` sits beside ``app/explanation/``/``app/claims/`` rather
than being folded into them.
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict


class GenerateAnalystNarrativeCommand(BaseModel):
    """Input to ``GenerateAnalystNarrative`` (Task 6E).

    Names only one already-registered, trusted identifier -- the
    ``HumanReviewPacket`` to synthesize a narrative for -- mirroring
    ``BuildHumanReviewPacketCommand``'s "only trusted ids" convention. Every
    other input (claims/citations/links, the resolved explanation/evidence
    bundle, the provider, the prompt/context-budget configuration) is
    resolved or injected by the service itself, never trusted from caller
    input.
    """

    model_config = ConfigDict(frozen=True)

    human_review_packet_id: UUID
