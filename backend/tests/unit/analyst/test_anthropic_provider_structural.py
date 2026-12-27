"""Structural (no real network call) unit tests for
``app.analyst.providers.anthropic.AnthropicAnalystProvider`` (Phase 6 Task
6F, ADR-0014 D4): construction/credential resolution, shared contract
conformance, structured-output request shaping, response normalization, the
provider-error mapping boundary, and the no-``anthropic``-import-anywhere-
else-in-this-codebase structural check.

Every test here injects a fake, in-process ``client`` (duck-typing
``anthropic.AsyncAnthropic``'s ``.messages.create`` surface) -- no test in
this file ever opens a real network connection or requires
``ANTHROPIC_API_KEY``. The real-network path is covered separately by
``tests/integration/test_anthropic_provider_live.py`` (skipped unless
``ANTHROPIC_API_KEY`` is set).
"""

import ast
import json
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import anthropic
import httpx2
import pytest

import app.analyst.providers.anthropic as anthropic_provider_module
from app.analyst.context_builder import build_analyst_generation_request
from app.analyst.diagnostics import (
    credential_missing_message,
    model_id_missing_message,
    provider_rate_limited_message,
    provider_response_invalid_message,
)
from app.analyst.errors import (
    AnalystProviderError,
    AnalystProviderRateLimitError,
    AnalystProviderResponseInvalidError,
    AnalystProviderTimeoutError,
    AnthropicCredentialMissingError,
    AnthropicModelIdMissingError,
)
from app.analyst.providers.anthropic import (
    PROVIDER_ADAPTER_VERSION,
    PROVIDER_ID,
    AnthropicAnalystProvider,
)
from app.schemas.analyst import AnalystContextBudget, AnalystGenerationRequest, AnalystSegmentKind
from tests.contract.test_analyst_provider_contract import assert_provider_conforms
from tests.fixtures.analyst.packet_fixtures import build_fixture_bundle

PROMPT_ID = "analyst_v1"
PROMPT_VERSION = "1.0"

_FIXTURE_API_KEY = "sk-ant-fixture-not-a-real-key"
_FIXTURE_MODEL_ID = "fixture-analyst-model"
_FIXTURE_REQUEST_ID = "req_fixture0000000000000000"


def make_budget(**overrides: Any) -> AnalystContextBudget:
    defaults: dict[str, Any] = {"budget_version": "budget-v1"}
    defaults.update(overrides)
    return AnalystContextBudget(**defaults)


def build_fixture_request(**budget_overrides: Any) -> AnalystGenerationRequest:
    packet, claims, citations, links = build_fixture_bundle()
    return build_analyst_generation_request(
        packet,
        claims,
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(**budget_overrides),
    )


# --- fake anthropic.AsyncAnthropic client (duck-typed; no SDK subclassing) -


class _FakeUsage:
    def __init__(self, *, input_tokens: int = 111, output_tokens: int = 222) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class _FakeTextBlock:
    type = "text"

    def __init__(self, text: str) -> None:
        self.text = text


class _FakeToolUseBlock:
    type = "tool_use"


class _FakeMessage:
    def __init__(
        self,
        *,
        content: list[Any],
        stop_reason: str = "end_turn",
        model: str = "fixture-served-model",
        usage: _FakeUsage | None = None,
        request_id: str | None = _FIXTURE_REQUEST_ID,
    ) -> None:
        self.content = content
        self.stop_reason = stop_reason
        self.model = model
        self.usage = usage if usage is not None else _FakeUsage()
        self._request_id = request_id


class _FakeMessagesResource:
    def __init__(
        self, *, response: _FakeMessage | None = None, exception: Exception | None = None
    ) -> None:
        self._response = response
        self._exception = exception
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> _FakeMessage:
        self.calls.append(kwargs)
        if self._exception is not None:
            raise self._exception
        assert self._response is not None
        return self._response


class _FakeAsyncAnthropicClient:
    def __init__(
        self, *, response: _FakeMessage | None = None, exception: Exception | None = None
    ) -> None:
        self.messages = _FakeMessagesResource(response=response, exception=exception)


def _text_response(segments: list[dict[str, Any]], **message_overrides: Any) -> _FakeMessage:
    payload = json.dumps({"segments": segments})
    return _FakeMessage(content=[_FakeTextBlock(payload)], **message_overrides)


def _valid_segment(
    *,
    citation_ids: tuple[UUID, ...],
    text: str = "The retrieved evidence supports this assessment.",
) -> dict[str, Any]:
    return {
        "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS.value,
        "text": text,
        "cited_citation_ids": [str(cid) for cid in citation_ids],
    }


def make_provider(
    *,
    api_key: str | None = _FIXTURE_API_KEY,
    model_id: str | None = _FIXTURE_MODEL_ID,
    client: _FakeAsyncAnthropicClient | None = None,
) -> tuple[AnthropicAnalystProvider, _FakeAsyncAnthropicClient]:
    """Constructs a real ``AnthropicAnalystProvider`` with a fake,
    duck-typed ``client`` (never a real ``anthropic.AsyncAnthropic``
    instance -- no test in this file opens a network connection). The
    ``cast`` below only satisfies mypy's declared ``AsyncAnthropic | None``
    parameter type; it changes no runtime behavior -- the fake is passed
    through exactly as constructed."""
    fake_client = client if client is not None else _FakeAsyncAnthropicClient()
    provider = AnthropicAnalystProvider(
        api_key=api_key,
        model_id=model_id,
        client=cast(anthropic.AsyncAnthropic, fake_client),
    )
    return provider, fake_client


def _httpx_response(status_code: int) -> httpx2.Response:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return httpx2.Response(status_code, request=request)


# --- provider_id / provider_adapter_version constants -----------------------


def test_provider_id_and_adapter_version_constants() -> None:
    assert PROVIDER_ID == "anthropic"
    provider, _client = make_provider()
    assert provider.provider_id == PROVIDER_ID
    assert provider.provider_adapter_version == PROVIDER_ADAPTER_VERSION


# --- construction / credential resolution -----------------------------------


def test_construction_raises_credential_missing_when_api_key_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANALYST_MODEL_ID", _FIXTURE_MODEL_ID)
    with pytest.raises(AnthropicCredentialMissingError) as excinfo:
        AnthropicAnalystProvider()
    assert str(excinfo.value) == credential_missing_message()


def test_construction_raises_model_id_missing_when_model_id_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", _FIXTURE_API_KEY)
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)
    with pytest.raises(AnthropicModelIdMissingError) as excinfo:
        AnthropicAnalystProvider()
    assert str(excinfo.value) == model_id_missing_message()


def test_construction_checks_credential_before_model_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)
    with pytest.raises(AnthropicCredentialMissingError):
        AnthropicAnalystProvider()


def test_explicit_overrides_bypass_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANALYST_MODEL_ID", raising=False)
    provider, _client = make_provider()
    assert provider.provider_id == PROVIDER_ID


def test_construction_never_makes_a_network_call() -> None:
    provider, fake_client = make_provider()
    assert provider is not None
    assert fake_client.messages.calls == []


def test_default_construction_passes_max_retries_zero_to_real_sdk_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercises the *real* ``client=None`` default-construction code path
    (never the ``client=`` fake-injection path the rest of this file uses) by
    patching ``anthropic.AsyncAnthropic`` itself with a recording spy class,
    proving the constructor is called with ``max_retries=0`` -- a deliberate
    decision disabling the SDK's own hidden retry behavior so every
    ``generate_narrative()`` call makes exactly one HTTP attempt (ADR-0014
    D7's one-attempt-per-``GenerationAttempt`` model)."""
    captured_kwargs: list[dict[str, Any]] = []

    class _SpyAsyncAnthropic:
        def __init__(self, **kwargs: Any) -> None:
            captured_kwargs.append(kwargs)

    monkeypatch.setattr(anthropic, "AsyncAnthropic", _SpyAsyncAnthropic)
    provider = AnthropicAnalystProvider(api_key=_FIXTURE_API_KEY, model_id=_FIXTURE_MODEL_ID)

    assert provider is not None
    assert len(captured_kwargs) == 1
    assert captured_kwargs[0]["max_retries"] == 0
    assert captured_kwargs[0]["api_key"] == _FIXTURE_API_KEY


# --- shared contract conformance --------------------------------------------


async def test_conforms_to_shared_provider_contract() -> None:
    request = build_fixture_request()
    response = _text_response([_valid_segment(citation_ids=request.available_citation_ids)])
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    await assert_provider_conforms(provider, request)


# --- structured-output request shaping --------------------------------------


async def test_request_carries_model_max_tokens_and_prompt() -> None:
    request = build_fixture_request()
    response = _text_response([_valid_segment(citation_ids=request.available_citation_ids)])
    provider, fake_client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    await provider.generate_narrative(request)

    assert len(fake_client.messages.calls) == 1
    call_kwargs = fake_client.messages.calls[0]
    assert call_kwargs["model"] == _FIXTURE_MODEL_ID
    assert call_kwargs["max_tokens"] == request.context_budget.max_output_tokens
    assert call_kwargs["messages"] == [{"role": "user", "content": request.rendered_prompt}]
    assert call_kwargs["system"] == anthropic_provider_module._SYSTEM_PROMPT


async def test_structured_output_schema_enum_matches_available_citation_ids() -> None:
    request = build_fixture_request()
    response = _text_response([_valid_segment(citation_ids=request.available_citation_ids)])
    provider, fake_client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    await provider.generate_narrative(request)

    schema = fake_client.messages.calls[0]["output_config"]["format"]["schema"]
    citation_enum = schema["properties"]["segments"]["items"]["properties"]["cited_citation_ids"][
        "items"
    ]["enum"]
    assert citation_enum == [str(cid) for cid in request.available_citation_ids]


async def test_structured_output_schema_enum_is_empty_when_no_citations_available() -> None:
    packet, _claims, citations, links = build_fixture_bundle()
    request = build_analyst_generation_request(
        packet,
        [],
        citations,
        links,
        prompt_id=PROMPT_ID,
        prompt_version=PROMPT_VERSION,
        context_budget=make_budget(),
    )
    assert request.available_citation_ids == ()
    response = _text_response(
        [
            {
                "segment_kind": AnalystSegmentKind.ABSTENTION_STATEMENT.value,
                "text": "No grounded citation was available in scope for this assessment.",
                "cited_citation_ids": [],
            }
        ]
    )
    provider, fake_client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    result = await provider.generate_narrative(request)

    schema = fake_client.messages.calls[0]["output_config"]["format"]["schema"]
    citation_enum = schema["properties"]["segments"]["items"]["properties"]["cited_citation_ids"][
        "items"
    ]["enum"]
    assert citation_enum == []
    assert result.segments[0].cited_citation_ids == ()


# --- response normalization --------------------------------------------------


async def test_successful_response_is_normalized_into_analyst_generation_result() -> None:
    request = build_fixture_request()
    response = _text_response(
        [_valid_segment(citation_ids=request.available_citation_ids)],
        model="fixture-served-model-v2",
        usage=_FakeUsage(input_tokens=50, output_tokens=75),
        request_id="req_abc123",
    )
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    result = await provider.generate_narrative(request)

    assert result.provider_id == PROVIDER_ID
    assert result.provider_adapter_version == PROVIDER_ADAPTER_VERSION
    assert result.provider_model_id == "fixture-served-model-v2"
    assert result.finish_reason == "end_turn"
    assert result.provider_request_id == "req_abc123"
    assert result.token_usage_prompt == 50
    assert result.token_usage_completion == 75
    assert result.token_usage_total == 125
    assert result.latency_ms is not None
    assert result.latency_ms >= 0
    assert len(result.segments) == 1
    segment = result.segments[0]
    assert segment.segment_kind == AnalystSegmentKind.SUPPORTING_SYNTHESIS
    assert segment.cited_citation_ids == request.available_citation_ids


async def test_cited_citation_ids_are_subset_of_available_citation_ids() -> None:
    request = build_fixture_request()
    response = _text_response([_valid_segment(citation_ids=request.available_citation_ids[:1])])
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    result = await provider.generate_narrative(request)

    available = set(request.available_citation_ids)
    for segment in result.segments:
        assert set(segment.cited_citation_ids) <= available


async def test_missing_provider_request_id_is_normalized_to_none() -> None:
    request = build_fixture_request()
    response = _text_response(
        [_valid_segment(citation_ids=request.available_citation_ids)], request_id=None
    )
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    result = await provider.generate_narrative(request)
    assert result.provider_request_id is None


# --- provider-error mapping boundary -----------------------------------------


async def test_api_timeout_error_maps_to_analyst_provider_timeout_error() -> None:
    request = build_fixture_request()
    exc = anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(exception=exc))
    with pytest.raises(AnalystProviderTimeoutError) as excinfo:
        await provider.generate_narrative(request)
    assert excinfo.value.__cause__ is exc
    assert str(excinfo.value).startswith("provider call timed out after")
    assert str(excinfo.value).endswith("ms.")


async def test_rate_limit_error_maps_to_analyst_provider_rate_limit_error() -> None:
    request = build_fixture_request()
    exc = anthropic.RateLimitError(
        "rate limited", response=_httpx_response(429), body=None
    )
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(exception=exc))
    with pytest.raises(AnalystProviderRateLimitError) as excinfo:
        await provider.generate_narrative(request)
    assert excinfo.value.__cause__ is exc
    assert str(excinfo.value) == provider_rate_limited_message()


async def test_other_anthropic_error_maps_to_bare_analyst_provider_error() -> None:
    request = build_fixture_request()
    exc = anthropic.APIConnectionError(
        message="connection failed",
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
    )
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(exception=exc))
    with pytest.raises(AnalystProviderError) as excinfo:
        await provider.generate_narrative(request)
    assert not isinstance(excinfo.value, AnalystProviderTimeoutError)
    assert not isinstance(excinfo.value, AnalystProviderRateLimitError)
    assert excinfo.value.__cause__ is exc


async def test_bad_request_error_maps_to_bare_analyst_provider_error() -> None:
    request = build_fixture_request()
    exc = anthropic.BadRequestError("bad request", response=_httpx_response(400), body=None)
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(exception=exc))
    with pytest.raises(AnalystProviderError) as excinfo:
        await provider.generate_narrative(request)
    assert not isinstance(excinfo.value, AnalystProviderRateLimitError)


# --- malformed/invalid response mapping (AnalystProviderResponseInvalidError)


async def _run_invalid_response_case(response: _FakeMessage) -> None:
    request = build_fixture_request()
    provider, _client = make_provider(client=_FakeAsyncAnthropicClient(response=response))
    with pytest.raises(AnalystProviderResponseInvalidError) as excinfo:
        await provider.generate_narrative(request)
    assert str(excinfo.value) == provider_response_invalid_message()


async def test_non_end_turn_stop_reason_is_invalid() -> None:
    request = build_fixture_request()
    response = _text_response(
        [_valid_segment(citation_ids=request.available_citation_ids)], stop_reason="max_tokens"
    )
    await _run_invalid_response_case(response)


async def test_refusal_stop_reason_is_invalid() -> None:
    await _run_invalid_response_case(_FakeMessage(content=[], stop_reason="refusal"))


async def test_missing_text_block_is_invalid() -> None:
    await _run_invalid_response_case(_FakeMessage(content=[_FakeToolUseBlock()]))


async def test_malformed_json_is_invalid() -> None:
    await _run_invalid_response_case(_FakeMessage(content=[_FakeTextBlock("not valid json {")]))


async def test_missing_segments_key_is_invalid() -> None:
    await _run_invalid_response_case(
        _FakeMessage(content=[_FakeTextBlock(json.dumps({"not_segments": []}))])
    )


async def test_invalid_segment_kind_is_invalid() -> None:
    request = build_fixture_request()
    payload = [
        {
            "segment_kind": "not_a_real_segment_kind",
            "text": "Some text.",
            "cited_citation_ids": [str(cid) for cid in request.available_citation_ids],
        }
    ]
    await _run_invalid_response_case(_text_response(payload))


async def test_invalid_citation_id_uuid_is_invalid() -> None:
    payload = [
        {
            "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS.value,
            "text": "Some text.",
            "cited_citation_ids": ["not-a-valid-uuid"],
        }
    ]
    await _run_invalid_response_case(_text_response(payload))


async def test_prohibited_operational_language_is_invalid() -> None:
    """Layer-1 (provider-adapter) domain validation: a segment whose text
    fails ``AnalystNarrativeText``'s ``reject_operational_language`` check is
    normalized to ``AnalystProviderResponseInvalidError``, never let through
    as a constructed ``AnalystNarrativeSegmentDraft``."""
    payload = [
        {
            "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS.value,
            "text": "Recommend we engage the target immediately based on this evidence.",
            "cited_citation_ids": [],
        }
    ]
    await _run_invalid_response_case(_text_response(payload))


# --- no-anthropic-import-anywhere-else structural check ----------------------


def test_anthropic_sdk_is_imported_only_by_its_own_provider_module() -> None:
    """Mirrors ``test_deterministic_provider.py``'s identical AST-based
    no-forbidden-import check, but scoped to the whole ``app`` package and
    checking specifically for the ``anthropic`` SDK: ADR-0014 D4 requires the
    ``anthropic`` package be imported "only inside
    app/analyst/providers/anthropic.py; no other module imports it"."""
    app_root = Path(anthropic_provider_module.__file__).resolve().parents[2]
    assert app_root.name == "app"
    exempt = Path(anthropic_provider_module.__file__).resolve()

    offenders: list[str] = []
    for path in app_root.rglob("*.py"):
        if path.resolve() == exempt:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imported_names.add(node.module)
        for name in imported_names:
            if name == "anthropic" or name.startswith("anthropic."):
                offenders.append(f"{path}: {name}")
    assert offenders == []
