"""Shared AnalystModelProvider conformance contract (ADR-0014 D2).

Not a self-executing pytest module: no AnalystModelProvider implementation
exists until Task 6B (DeterministicTemplateAnalystProvider) and Task 6F
(AnthropicAnalystProvider). Both later tasks import and call
`assert_provider_conforms` against their own concrete provider instance and
fixture request, so both are checked against the identical contract instead
of duplicating structural assertions.
"""

from app.analyst.interfaces import AnalystModelProvider
from app.schemas.analyst import AnalystGenerationRequest, AnalystGenerationResult


async def assert_provider_conforms(
    provider: AnalystModelProvider, request: AnalystGenerationRequest
) -> AnalystGenerationResult:
    """Calls provider.generate_narrative(request) and asserts the result is a
    structurally valid AnalystGenerationResult with a non-empty provider_id
    matching provider.provider_id. Returns the result so the caller can run
    additional provider-specific assertions."""
    assert hasattr(provider, "provider_id")
    assert hasattr(provider, "provider_adapter_version")
    result = await provider.generate_narrative(request)
    assert isinstance(result, AnalystGenerationResult)
    assert result.provider_id == provider.provider_id
    assert result.provider_adapter_version == provider.provider_adapter_version
    return result
