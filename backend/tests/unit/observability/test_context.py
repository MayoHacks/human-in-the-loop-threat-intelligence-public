"""Unit tests for Phase 12 Task 12C's correlation-id context storage
(ADR-0019 D4, D6): ``backend/app/observability/context.py``.

Pure, HTTP-layer-free tests -- every behavior here (default value, set/
reset round-tripping via the returned token, UUID4 generation, and the
full validation grammar) is exercised directly against the ``ContextVar``
and its helper functions, with no FastAPI/Starlette app involved at all.

Every test that mutates the module-level ``ContextVar`` restores it via
``try/finally`` so no state ever leaks into a later test in this process.
"""

import re
import uuid

from app.observability.context import (
    _reset_correlation_id,
    _set_correlation_id,
    generate_correlation_id,
    get_correlation_id,
    is_valid_correlation_id,
)


def test_default_correlation_id_is_none() -> None:
    assert get_correlation_id() is None


def test_set_and_reset_round_trips_to_none() -> None:
    assert get_correlation_id() is None
    token = _set_correlation_id("request-one")
    try:
        assert get_correlation_id() == "request-one"
    finally:
        _reset_correlation_id(token)
    assert get_correlation_id() is None


def test_reset_restores_exact_prior_value_not_merely_none() -> None:
    """Proves ``.reset(token)`` restores whatever value was active before
    the matching ``_set_correlation_id`` call -- not just ``None`` -- by
    nesting a second set/reset pair inside an already-active outer value."""
    outer_token = _set_correlation_id("outer-value")
    try:
        assert get_correlation_id() == "outer-value"
        inner_token = _set_correlation_id("inner-value")
        try:
            assert get_correlation_id() == "inner-value"
        finally:
            _reset_correlation_id(inner_token)
        # The inner reset must restore "outer-value", not None.
        assert get_correlation_id() == "outer-value"
    finally:
        _reset_correlation_id(outer_token)
    assert get_correlation_id() is None


def test_generate_correlation_id_produces_a_valid_uuid4_string() -> None:
    generated = generate_correlation_id()
    assert isinstance(generated, str)
    parsed = uuid.UUID(generated, version=4)
    assert str(parsed) == generated
    assert is_valid_correlation_id(generated)


def test_generate_correlation_id_produces_distinct_values_across_calls() -> None:
    assert generate_correlation_id() != generate_correlation_id()


def test_generate_correlation_id_does_not_affect_the_active_context() -> None:
    """Calling the generator alone must never set the ``ContextVar`` --
    only ``_set_correlation_id`` does that."""
    assert get_correlation_id() is None
    generate_correlation_id()
    assert get_correlation_id() is None


class TestIsValidCorrelationId:
    """Directly exercises the full ``^[A-Za-z0-9_-]{1,64}$`` grammar
    (ADR-0019 D6), with no HTTP layer involved."""

    def test_accepts_a_typical_alphanumeric_value(self) -> None:
        assert is_valid_correlation_id("abc123") is True

    def test_accepts_a_real_uuid4_string(self) -> None:
        assert is_valid_correlation_id(str(uuid.uuid4())) is True

    def test_accepts_hyphen_and_underscore(self) -> None:
        assert is_valid_correlation_id("abc-123_def") is True

    def test_accepts_a_single_character(self) -> None:
        assert is_valid_correlation_id("a") is True

    def test_accepts_exactly_sixty_four_characters(self) -> None:
        assert is_valid_correlation_id("a" * 64) is True

    def test_rejects_empty_string(self) -> None:
        assert is_valid_correlation_id("") is False

    def test_rejects_sixty_five_characters(self) -> None:
        assert is_valid_correlation_id("a" * 65) is False

    def test_rejects_a_much_longer_value(self) -> None:
        assert is_valid_correlation_id("a" * 5000) is False

    def test_rejects_control_characters(self) -> None:
        assert is_valid_correlation_id("abc\x00def") is False
        assert is_valid_correlation_id("abc\x1fdef") is False

    def test_rejects_carriage_return_and_newline(self) -> None:
        assert is_valid_correlation_id("abc\r\ndef") is False
        assert is_valid_correlation_id("abc\rdef") is False
        assert is_valid_correlation_id("abc\ndef") is False

    def test_rejects_non_ascii_characters(self) -> None:
        assert is_valid_correlation_id("abcédef") is False
        assert is_valid_correlation_id("漢字") is False

    def test_rejects_forbidden_punctuation(self) -> None:
        for value in ("abc def", "abc.def", "abc/def", "abc:def", "abc;def", "abc!def", "a@b"):
            assert is_valid_correlation_id(value) is False, value

    def test_rejects_whitespace_only(self) -> None:
        assert is_valid_correlation_id(" ") is False
        assert is_valid_correlation_id("\t") is False

    def test_pattern_has_no_catastrophic_backtracking_risk_on_long_non_matching_input(
        self,
    ) -> None:
        """A single fixed-quantifier character class -- no nested/
        alternating quantifiers -- so a long, non-matching input resolves
        immediately rather than exhibiting exponential-time behavior."""
        hostile_input = ("a" * 200) + "!"
        assert is_valid_correlation_id(hostile_input) is False

    def test_matches_the_documented_regex_directly(self) -> None:
        pattern = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
        for value in ("abc123", "a-b_c", str(uuid.uuid4())):
            assert bool(pattern.fullmatch(value)) == is_valid_correlation_id(value)
