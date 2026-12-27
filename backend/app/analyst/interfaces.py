"""``AnalystModelProvider`` protocol (Phase 6 Task 6A, ADR-0014).

Defines the single async provider abstraction every Phase 6 model backend
implements, following this project's ``Protocol``-first interface
convention (ADR-0003). A provider owns model invocation and
provider-response normalization into ``AnalystGenerationResult`` only -- it
owns no retrieval, no context selection, no domain-identity generation, no
verification, no persistence, no audit lifecycle, and no human-review
authority. Every one of those responsibilities belongs to a different,
later Phase 6 component (Task 6B's context builder, Task 6C's
``GroundingVerifier``, Task 6D's persistence layer, and Task 6E's
``AnalystAgent`` orchestrator, respectively).

No provider SDK object (e.g. an ``anthropic`` client/response type) may
ever appear as a parameter or return type of any method on an
implementation of this Protocol -- every implementation must normalize its
own SDK's response shape into this module's provider-neutral
``AnalystGenerationResult`` before returning.

No implementation of this Protocol is provided by this task. Task 6B
implements ``DeterministicTemplateAnalystProvider`` (no network calls) and
Task 6F implements ``AnthropicAnalystProvider`` (the only network-capable
provider in this codebase).
"""

from typing import Protocol

from app.schemas.analyst import AnalystGenerationRequest, AnalystGenerationResult


class AnalystModelProvider(Protocol):
    """Async provider abstraction for analyst-narrative generation.

    ``provider_id``/``provider_adapter_version`` are plain instance
    attributes (not methods) so every persisted record that references a
    provider can copy them verbatim without invoking anything.
    """

    provider_id: str
    provider_adapter_version: str

    async def generate_narrative(
        self, request: AnalystGenerationRequest
    ) -> AnalystGenerationResult: ...
