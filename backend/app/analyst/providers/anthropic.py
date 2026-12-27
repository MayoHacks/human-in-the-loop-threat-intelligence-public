"""``AnthropicAnalystProvider`` (Phase 6 Task 6F, ADR-0014 D4).

The only network-capable ``AnalystModelProvider`` implementation in this
codebase, and the only module anywhere in this codebase permitted to import
the ``anthropic`` SDK (``app.analyst.providers.__init__``'s module docstring;
enforced structurally by ``tests/unit/analyst/test_anthropic_provider_structural
.py``'s no-forbidden-import check over every *other* ``app.analyst`` module,
mirroring ``test_deterministic_provider.py``'s identical convention). Every
other module in this application sees only
``AnalystGenerationRequest -> AnalystModelProvider -> AnalystGenerationResult``
(ADR-0014 D2) -- no ``anthropic``-native request/response shape ever crosses
this module's boundary.

**Credential/model-id resolution (ADR-0014 D4/D7).** Construction reads
``ANTHROPIC_API_KEY``/``ANALYST_MODEL_ID`` via ``app.config
.get_anthropic_api_key``/``get_analyst_model_id`` only when the caller does
not pass an explicit override (tests inject both directly, never touching
process environment). Missing either fails construction immediately with
``AnthropicCredentialMissingError``/``AnthropicModelIdMissingError`` -- never
a silent fallback to the deterministic provider, and never a network call at
construction time. ``app.services.analyst.resolve_configured_analyst_provider``
wraps this constructor in a ``provider_factory`` closure that
``AnalystAgent.generate()`` calls fresh on every invocation (never memoized,
never called at DI/startup time), so credentials are re-validated on every
call.

**Structured output, not free-form prose parsing.** Every invocation sends
``request.rendered_prompt`` (already fully assembled and disclosure-bearing
by Task 6B's context builder) as the sole user turn, plus a short system
instruction, and constrains the response with ``output_config.format`` (a
``json_schema`` structured-output request, GA on the Messages API -- no beta
header). The per-request schema's ``cited_citation_ids`` item enum is built
directly from ``request.available_citation_ids`` -- the model is
schema-constrained to cite only an id already present in that closed set (an
empty ``available_citation_ids`` yields an empty enum, which forces every
segment's ``cited_citation_ids`` to stay empty), mirroring
``DeterministicTemplateAnalystProvider``'s identical "never invent a citation
id outside ``available_citation_ids``" discipline through the API surface
itself rather than through post-hoc filtering.

**Raw-response boundary (ADR-0014 D2/D11).** The raw ``anthropic.types
.Message`` object returned by the SDK is transient, adapter-local material
only -- read once, immediately normalized into ``AnalystGenerationResult``/
``AnalystNarrativeSegmentDraft``, and discarded. It is never stored on
``self``, never returned, and never logged. ``response.stop_reason`` is
passed through as ``finish_reason`` verbatim only because it is one of a
small, API-defined enumerated literal set (``"end_turn"``, ``"max_tokens"``,
etc.) -- never free-form text, never hidden reasoning/chain-of-thought.

**Error boundary (ADR-0014 D4).** Every ``anthropic`` SDK exception raised by
the one network call this module makes is caught here and re-raised as a
typed ``AnalystProviderError`` subtype -- ``anthropic.APITimeoutError`` ->
``AnalystProviderTimeoutError``, ``anthropic.RateLimitError`` ->
``AnalystProviderRateLimitError``, every other ``anthropic.AnthropicError``
subtype (bad request, auth/permission, connection, 5xx, overloaded, etc.) ->
a bare ``AnalystProviderError`` (``AnalystAgent._category_for_provider_error``
maps this to ``FailureCategory.UNKNOWN_PROVIDER_ERROR``, the correct fallback
for a caught, taxonomized-but-unnamed provider failure). A structurally
invalid, refused, truncated, or unparseable response --
``response.stop_reason != "end_turn"``, a missing/absent text content block,
malformed JSON, a JSON shape that does not match the requested schema, or a
parsed segment that fails ``AnalystNarrativeSegmentDraft``'s own domain
validation (``NonActionableText``/``reject_real_data_indicators``) -- is
raised as ``AnalystProviderResponseInvalidError``. No raw SDK exception, raw
HTTP body, or raw model text ever escapes this module uncaught. The
``anthropic.AsyncAnthropic`` client is constructed with ``max_retries=0``
(deliberate, not an oversight) to disable the SDK's own hidden retry
behavior, so every ``generate_narrative()`` call makes exactly one HTTP
attempt -- consistent with ADR-0014 D7's one-attempt-per-``GenerationAttempt``
model; a 429/5xx/timeout the SDK silently retried on our behalf would be
invisible to ``AnalystAgent`` and would corrupt the recorded attempt's
timing/failure semantics.

**Diagnostic-message construction contract (ADR-0014 D6).** Every exception
raised by this module carries a message built exclusively from
``app.analyst.diagnostics``'s fixed, checked-in template registry -- never a
string built from a caught exception's own text, a raw HTTP body, or raw
model output. This satisfies D6's contract only because
``app.analyst.agent.AnalystAgent`` (the sole caller) never reads an
exception's ``str()`` when populating ``GenerationAttempt.failure_detail`` --
it calls ``build_failure_detail(category, ...)`` itself, with only
numeric/enum parameters, regardless of what this module's exception message
says. This module's own exception messages exist for developer-facing
logs/tracebacks only; they are never persisted anywhere.
"""

import json
import time
from uuid import UUID

import anthropic
from anthropic.types import Message
from pydantic import ValidationError

from app.analyst.diagnostics import (
    credential_missing_message,
    model_id_missing_message,
    provider_rate_limited_message,
    provider_response_invalid_message,
    provider_timeout_message,
    unknown_provider_error_message,
)
from app.analyst.errors import (
    AnalystProviderError,
    AnalystProviderRateLimitError,
    AnalystProviderResponseInvalidError,
    AnalystProviderTimeoutError,
    AnthropicCredentialMissingError,
    AnthropicModelIdMissingError,
)
from app.config import get_analyst_model_id, get_anthropic_api_key
from app.schemas.analyst import (
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AnalystNarrativeSegmentDraft,
    AnalystSegmentKind,
)

PROVIDER_ID = "anthropic"
PROVIDER_ADAPTER_VERSION = "anthropic-provider-v1"

# Default per-request wall-clock timeout passed to the anthropic client
# constructor when the caller does not inject its own client. Overridable
# per instance via the constructor's ``request_timeout_seconds`` parameter --
# never read from the environment (ADR-0014 D5 names no such variable; only
# ``ANTHROPIC_API_KEY``/``ANALYST_MODEL_ID`` are configuration surface here).
DEFAULT_REQUEST_TIMEOUT_SECONDS = 60.0

# A fixed, checked-in system instruction -- never caller-supplied, never
# templated from untrusted input. Reinforces the structured-output contract
# on top of (never a replacement for) the schema-level enforcement
# ``output_config.format`` already provides, and the full grounding/
# no-operational-language/no-hidden-reasoning instructions already present in
# ``request.rendered_prompt`` (Task 6B's ``analyst_v1.txt`` template).
_SYSTEM_PROMPT = (
    "You are producing exactly one structured JSON object that matches the "
    "provided response schema -- no prose outside the JSON, no markdown code "
    "fences, and no hidden reasoning or chain-of-thought in any field. The "
    "cited_citation_ids schema on each segment already restricts you to only "
    "the citation ids explicitly provided in the user message; never attempt "
    "to cite any id outside that set."
)

# Only this literal indicates a complete, un-truncated response the model
# finished generating on its own -- every other documented stop_reason
# (refusal, max_tokens, pause_turn, tool_use, stop_sequence,
# model_context_window_exceeded) means the content is either absent,
# truncated, or not the structured-output payload this module expects, so
# every one of them is treated as PROVIDER_RESPONSE_INVALID uniformly.
_VALID_STOP_REASON = "end_turn"


def _segments_response_schema(available_citation_ids: tuple[UUID, ...]) -> dict[str, object]:
    """Builds the per-request ``json_schema`` structured-output schema.

    ``cited_citation_ids`` items are constrained to an ``enum`` of exactly
    ``available_citation_ids`` (as strings) -- an empty tuple yields an empty
    enum, which structurally forces every segment's ``cited_citation_ids`` to
    stay empty. Never uses ``minItems``/``maxItems`` (unsupported by the
    Messages API's structured-output schema subset)."""
    return {
        "type": "object",
        "properties": {
            "segments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "segment_kind": {
                            "type": "string",
                            "enum": [kind.value for kind in AnalystSegmentKind],
                        },
                        "text": {"type": "string"},
                        "cited_citation_ids": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": [str(cid) for cid in available_citation_ids],
                            },
                        },
                    },
                    "required": ["segment_kind", "text", "cited_citation_ids"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["segments"],
        "additionalProperties": False,
    }


def _extract_response_text(message: Message) -> str:
    """Returns the first ``text`` content block's text. Raises
    ``AnalystProviderResponseInvalidError`` if no ``text`` block is present
    (e.g. an empty ``content`` array on a pre-output refusal)."""
    for block in message.content:
        if block.type == "text":
            return block.text
    raise AnalystProviderResponseInvalidError(provider_response_invalid_message())


def _parse_segments(raw_text: str) -> tuple[AnalystNarrativeSegmentDraft, ...]:
    """Decodes ``raw_text`` as JSON and normalizes it into a tuple of
    ``AnalystNarrativeSegmentDraft``. Every failure mode -- invalid JSON, a
    missing/mistyped ``segments``/``segment_kind``/``text``/
    ``cited_citation_ids`` field, a non-UUID citation id string, or a
    constructed segment failing ``AnalystNarrativeSegmentDraft``'s own
    domain-safety validation -- is caught here and re-raised as the single
    typed ``AnalystProviderResponseInvalidError``; no raw parse/validation
    exception ever escapes this function."""
    try:
        payload = json.loads(raw_text)
        raw_segments = payload["segments"]
        return tuple(
            AnalystNarrativeSegmentDraft(
                segment_kind=AnalystSegmentKind(entry["segment_kind"]),
                text=entry["text"],
                cited_citation_ids=tuple(UUID(cid) for cid in entry["cited_citation_ids"]),
            )
            for entry in raw_segments
        )
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, ValidationError) as exc:
        raise AnalystProviderResponseInvalidError(provider_response_invalid_message()) from exc


class AnthropicAnalystProvider:
    """The real, network-calling ``AnalystModelProvider`` implementation
    (ADR-0014 D4). ``provider_id``/``provider_adapter_version`` are plain
    instance attributes, satisfying the ``AnalystModelProvider`` Protocol's
    instance-attribute shape -- identical convention to
    ``DeterministicTemplateAnalystProvider``."""

    provider_id: str = PROVIDER_ID
    provider_adapter_version: str = PROVIDER_ADAPTER_VERSION

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_id: str | None = None,
        client: anthropic.AsyncAnthropic | None = None,
        request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        """Resolves credentials/model id (explicit overrides win; otherwise
        ``app.config.get_anthropic_api_key``/``get_analyst_model_id``) and
        fails immediately -- never a deferred/first-call check -- if either
        is missing. Performs no network call: the ``anthropic.AsyncAnthropic``
        client is constructed but never used until ``generate_narrative`` is
        awaited."""
        resolved_api_key = api_key if api_key is not None else get_anthropic_api_key()
        if not resolved_api_key:
            raise AnthropicCredentialMissingError(credential_missing_message())

        resolved_model_id = model_id if model_id is not None else get_analyst_model_id()
        if not resolved_model_id:
            raise AnthropicModelIdMissingError(model_id_missing_message())

        self._model_id = resolved_model_id
        self._client = (
            client
            if client is not None
            else anthropic.AsyncAnthropic(
                api_key=resolved_api_key,
                timeout=request_timeout_seconds,
                max_retries=0,
            )
        )

    async def generate_narrative(
        self, request: AnalystGenerationRequest
    ) -> AnalystGenerationResult:
        """Sends ``request.rendered_prompt`` as the sole user turn with a
        per-request structured-output schema, normalizes the response into
        an ``AnalystGenerationResult``, and raises a typed
        ``AnalystProviderError`` subtype for every failure mode. See module
        docstring for the complete error-mapping and raw-response-boundary
        contract."""
        schema = _segments_response_schema(request.available_citation_ids)

        start = time.monotonic()
        try:
            response = await self._client.messages.create(
                model=self._model_id,
                max_tokens=request.context_budget.max_output_tokens,
                system=_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": request.rendered_prompt}],
                output_config={"format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.APITimeoutError as exc:
            elapsed_ms = int((time.monotonic() - start) * 1000)
            raise AnalystProviderTimeoutError(
                provider_timeout_message(elapsed_ms=max(elapsed_ms, 0))
            ) from exc
        except anthropic.RateLimitError as exc:
            raise AnalystProviderRateLimitError(provider_rate_limited_message()) from exc
        except anthropic.AnthropicError as exc:
            raise AnalystProviderError(unknown_provider_error_message()) from exc
        latency_ms = int((time.monotonic() - start) * 1000)

        if response.stop_reason != _VALID_STOP_REASON:
            raise AnalystProviderResponseInvalidError(provider_response_invalid_message())

        raw_text = _extract_response_text(response)
        segments = _parse_segments(raw_text)

        return AnalystGenerationResult(
            provider_id=self.provider_id,
            provider_adapter_version=self.provider_adapter_version,
            provider_model_id=str(response.model),
            segments=segments,
            finish_reason=response.stop_reason,
            provider_request_id=getattr(response, "_request_id", None),
            token_usage_prompt=response.usage.input_tokens,
            token_usage_completion=response.usage.output_tokens,
            token_usage_total=response.usage.input_tokens + response.usage.output_tokens,
            latency_ms=max(latency_ms, 0),
        )
