"""Unit tests for ``app.analyst.diagnostics`` (ADR-0014, Phase 6 Task 6A):
registry completeness, the narrow-signature security property of
``build_failure_detail``, output-length bounds, and
``AnalystDiagnosticText`` domain-safety validation.
"""

import inspect
from collections.abc import Callable

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from app.analyst.diagnostics import (
    _MESSAGE_BUILDERS,
    build_failure_detail,
    context_budget_exceeded_message,
    credential_missing_message,
    model_id_missing_message,
    provider_rate_limited_message,
    provider_response_invalid_message,
    provider_timeout_message,
    unknown_provider_error_message,
)
from app.schemas.analyst import AnalystDiagnosticText, FailureCategory


class _DiagnosticTextHolder(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: AnalystDiagnosticText


# --- registry completeness ---


def test_every_failure_category_has_exactly_one_registered_template() -> None:
    registered = set(_MESSAGE_BUILDERS.keys())
    assert registered == set(FailureCategory)


@pytest.mark.parametrize("category", list(FailureCategory))
def test_build_failure_detail_resolves_every_category(category: FailureCategory) -> None:
    kwargs: dict[str, int | str] = {}
    if category is FailureCategory.CONTEXT_BUDGET_EXCEEDED:
        kwargs = {"max_claims": 12, "max_segments": 24}
    elif category is FailureCategory.PROVIDER_TIMEOUT:
        kwargs = {"elapsed_ms": 5000}
    detail = build_failure_detail(category, **kwargs)
    assert isinstance(detail, str)
    assert len(detail) > 0


# --- narrow-signature security property: no catch-all **kwargs-to-raw-text path ---


@pytest.mark.parametrize(
    "builder",
    [
        credential_missing_message,
        model_id_missing_message,
        context_budget_exceeded_message,
        provider_timeout_message,
        provider_rate_limited_message,
        provider_response_invalid_message,
        unknown_provider_error_message,
    ],
)
def test_message_builders_reject_unexpected_keyword_argument(builder: Callable[..., str]) -> None:
    """Every registered builder's signature is a fixed, narrow set of
    numeric/enum/bounded-string keyword parameters -- passing an
    unexpected keyword must raise TypeError, proving no catch-all
    ``**kwargs``-to-raw-text path exists anywhere in this module."""
    assert not any(
        parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in inspect.signature(builder).parameters.values()
    )
    with pytest.raises(TypeError):
        builder(raw_untrusted_message="anything the caller wants")


def test_provider_response_invalid_message_accepts_no_arguments() -> None:
    """``provider_response_invalid_message`` is the SEC-1 remediation
    target: it must be zero-argument, so there is no supported call shape
    equivalent to ``provider_response_invalid_message(reason_code=str(exc))``
    or ``provider_response_invalid_message(reason_code=raw_provider_text)``.
    """
    signature = inspect.signature(provider_response_invalid_message)
    assert len(signature.parameters) == 0
    with pytest.raises(TypeError):
        provider_response_invalid_message(reason_code="anything")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        provider_response_invalid_message("anything")  # type: ignore[call-arg]


def test_build_failure_detail_provider_response_invalid_rejects_any_keyword() -> None:
    """The registry-dispatch path (``build_failure_detail``) must reject a
    caller-supplied ``reason_code``/exception-derived string exactly like
    the builder itself does -- proving the closure holds at both the direct
    and dispatched call sites."""
    with pytest.raises(TypeError):
        build_failure_detail(FailureCategory.PROVIDER_RESPONSE_INVALID, reason_code="missing_field")
    with pytest.raises(TypeError):
        build_failure_detail(
            FailureCategory.PROVIDER_RESPONSE_INVALID, reason_code=str(ValueError("boom"))
        )
    assert build_failure_detail(FailureCategory.PROVIDER_RESPONSE_INVALID) == (
        provider_response_invalid_message()
    )


def test_build_failure_detail_rejects_unexpected_keyword_for_zero_arg_category() -> None:
    with pytest.raises(TypeError):
        build_failure_detail(
            FailureCategory.CREDENTIAL_MISSING, raw_untrusted_message="anything"
        )


def test_build_failure_detail_rejects_unexpected_keyword_for_parameterized_category() -> None:
    with pytest.raises(TypeError):
        build_failure_detail(
            FailureCategory.PROVIDER_TIMEOUT, elapsed_ms=100, raw_untrusted_message="anything"
        )


# --- output-length bounds (must stay under 500 chars, matching the schema field's max_length) ---


def test_context_budget_exceeded_message_stays_under_500_chars_for_realistic_bounds() -> None:
    message = context_budget_exceeded_message(max_claims=50, max_segments=100)
    assert len(message) < 500


def test_provider_timeout_message_stays_under_500_chars_for_large_elapsed() -> None:
    message = provider_timeout_message(elapsed_ms=999_999_999)
    assert len(message) < 500


def test_provider_response_invalid_message_stays_under_500_chars() -> None:
    message = provider_response_invalid_message()
    assert len(message) < 500


@pytest.mark.parametrize("category", list(FailureCategory))
def test_zero_and_no_arg_messages_stay_under_500_chars(category: FailureCategory) -> None:
    kwargs: dict[str, int | str] = {}
    if category is FailureCategory.CONTEXT_BUDGET_EXCEEDED:
        kwargs = {"max_claims": 1, "max_segments": 1}
    elif category is FailureCategory.PROVIDER_TIMEOUT:
        kwargs = {"elapsed_ms": 0}
    assert len(build_failure_detail(category, **kwargs)) < 500


# --- AnalystDiagnosticText domain-safety validation ---


def test_analyst_diagnostic_text_rejects_operational_language() -> None:
    with pytest.raises(ValidationError):
        _DiagnosticTextHolder(text="This describes an attack plan against the facility.")


def test_analyst_diagnostic_text_rejects_real_data_indicator() -> None:
    with pytest.raises(ValidationError):
        _DiagnosticTextHolder(text="Contact analyst at test@example.com for more.")


def test_analyst_diagnostic_text_accepts_every_registered_template_output() -> None:
    for category in FailureCategory:
        kwargs: dict[str, int | str] = {}
        if category is FailureCategory.CONTEXT_BUDGET_EXCEEDED:
            kwargs = {"max_claims": 12, "max_segments": 24}
        elif category is FailureCategory.PROVIDER_TIMEOUT:
            kwargs = {"elapsed_ms": 5000}
        detail = build_failure_detail(category, **kwargs)
        holder = _DiagnosticTextHolder(text=detail)
        assert holder.text == detail
