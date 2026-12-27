"""Phase 6 analyst error family (ADR-0014, Task 6A).

Mirrors ``app.repositories.errors``'s exact style: two new sibling error
families rooted directly in ``app.errors.DomainError`` (not in
``ApplicationServiceError``/``RepositoryError``), one per concern --
provider-invocation errors and configuration-time errors -- each with its
own subtypes and a docstring on every class explaining exactly when it is
raised.
"""

from app.errors import DomainError


class AnalystProviderError(DomainError):
    """Base class for errors originating in an ``AnalystModelProvider``
    adapter (construction-time or per-invocation). Sibling to
    ``ApplicationServiceError``/``RepositoryError``, not a subclass of
    either -- every provider adapter raises only these types, never a
    provider-SDK-specific exception, so callers have one root to catch
    regardless of which provider is wired in.
    """


class AnthropicCredentialMissingError(AnalystProviderError):
    """Raised at ``AnthropicAnalystProvider`` construction when
    ``ANALYST_PROVIDER=anthropic`` but ``ANTHROPIC_API_KEY`` is unset.
    Corresponds to ``FailureCategory.CREDENTIAL_MISSING``."""


class AnthropicModelIdMissingError(AnalystProviderError):
    """Raised at ``AnthropicAnalystProvider`` construction when
    ``ANALYST_PROVIDER=anthropic`` but ``ANALYST_MODEL_ID`` is unset.
    Corresponds to ``FailureCategory.MODEL_ID_MISSING``."""


class AnalystProviderTimeoutError(AnalystProviderError):
    """Raised when a provider call exceeds its allotted time. Corresponds
    to ``FailureCategory.PROVIDER_TIMEOUT``."""


class AnalystProviderRateLimitError(AnalystProviderError):
    """Raised when a provider reports rate limiting. Corresponds to
    ``FailureCategory.PROVIDER_RATE_LIMITED``."""


class AnalystProviderResponseInvalidError(AnalystProviderError):
    """Raised when a provider's response cannot be decoded/normalized into
    ``AnalystGenerationResult``/``AnalystNarrativeSegmentDraft``.
    Corresponds to ``FailureCategory.PROVIDER_RESPONSE_INVALID``."""


class AnalystConfigurationError(DomainError):
    """Base class for Phase 6 configuration-time errors (``app.config``
    functions, prompt-template resolution). Sibling to
    ``AnalystProviderError``, not a subclass of it -- configuration
    mistakes (an unset/invalid environment variable, an untrusted prompt
    path) are a distinct concern from a provider adapter failing at
    invocation time.
    """


class UnknownAnalystProviderError(AnalystConfigurationError):
    """Raised by ``get_analyst_provider()`` for any ``ANALYST_PROVIDER``
    value outside ``{"deterministic", "anthropic"}``."""


class PromptTemplateNotFoundError(AnalystConfigurationError):
    """Raised by ``get_analyst_prompt_template_path()`` when the resolved
    path does not exist as a file."""


class UntrustedPromptTemplatePathError(AnalystConfigurationError):
    """Raised by ``get_analyst_prompt_template_path()`` when the resolved
    path falls outside the checked-in ``backend/app/analyst/prompts/``
    directory."""


class UnsupportedPromptVersionError(AnalystConfigurationError):
    """Raised by Task 6B's ``resolve_prompt_template()`` for an
    unregistered ``(prompt_id, prompt_version)`` pair. Declared here (Task
    6A) since it is part of the shared error family, even though the
    function that raises it is Task 6B's own -- Task 6A does not implement
    ``resolve_prompt_template``."""


class ContextBudgetExceededError(AnalystConfigurationError):
    """Raised by Task 6B's context builder when the minimum required
    context cannot fit within ``AnalystContextBudget``. Declared here for
    the same reason as ``UnsupportedPromptVersionError`` -- Task 6A does
    not implement the context builder."""
