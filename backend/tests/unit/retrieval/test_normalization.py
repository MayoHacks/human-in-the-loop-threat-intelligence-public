"""Unit tests for ``app.retrieval.normalization`` (ADR-0013, Task 5A-3,
plan sections D/S)."""

import unicodedata

from app.retrieval.normalization import STOPWORDS, normalize_and_tokenize


def test_lowercases_and_strips_punctuation() -> None:
    assert normalize_and_tokenize("Convoy, sighted!") == ["convoy", "sighted"]


def test_removes_stopwords() -> None:
    assert normalize_and_tokenize("a convoy of the bridge") == ["convoy", "bridge"]


def test_preserves_numeric_tokens() -> None:
    assert normalize_and_tokenize("127 units detected") == ["127", "units", "detected"]


def test_whitespace_normalization_collapses_runs() -> None:
    assert normalize_and_tokenize("convoy    sighted\n\tnear") == ["convoy", "sighted", "near"]


def test_empty_string_returns_empty_list() -> None:
    assert normalize_and_tokenize("") == []


def test_whitespace_and_punctuation_only_returns_empty_list() -> None:
    assert normalize_and_tokenize("   ...  !! -- ") == []


def test_repeated_terms_are_preserved_not_deduplicated() -> None:
    assert normalize_and_tokenize("convoy convoy convoy") == ["convoy", "convoy", "convoy"]


def test_composed_and_decomposed_unicode_forms_tokenize_identically() -> None:
    composed = "café"  # NFC: e-acute as one codepoint
    decomposed = unicodedata.normalize("NFD", composed)  # e + combining acute
    assert decomposed != composed  # sanity: genuinely different byte forms
    assert normalize_and_tokenize(composed) == normalize_and_tokenize(decomposed)


def test_stable_left_to_right_ordering() -> None:
    assert normalize_and_tokenize("bridge convoy sighted") == ["bridge", "convoy", "sighted"]


def test_deterministic_across_repeated_calls() -> None:
    text = "Convoy sighted near the Bridge at 0400."
    first = normalize_and_tokenize(text)
    second = normalize_and_tokenize(text)
    assert first == second


def test_stopwords_list_contains_expected_closed_class_words() -> None:
    for word in ("a", "an", "and", "the", "of", "is", "are", "this", "that"):
        assert word in STOPWORDS
