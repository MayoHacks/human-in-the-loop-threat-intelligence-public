"""Deterministic entity-vocabulary extraction/normalization/matching
(Phase 6 Task 6C, ADR-0014 D8, ``ENTITY_VOCABULARY_CONSISTENCY``; resolves
security-governance-reviewer finding SEC-2).

This module implements exactly one runtime safeguard: a deterministic,
capitalization-based heuristic that extracts candidate entity-like lexical
sequences from generated narrative text and checks whether each one appears
in a trusted vocabulary built *only* from the packet's own already-trusted
``AnalysisClaim.claim_text``/``EvidenceCitation.quoted_excerpt`` content.

**What this proves, and nothing more (mandatory framing, carried in
``ENTITY_VOCABULARY_LIMITATION_TEXT`` below and required on every
``ENTITY_VOCABULARY_CONSISTENCY`` check result, pass or fail):** passing
proves only that candidate lexical references detected by this deterministic
heuristic are consistent with the trusted vocabulary. It does NOT prove:
exhaustive named-entity detection (this is a capitalization heuristic, not a
named-entity recognizer); semantic identity; non-reality of every string;
absence of undetected lowercase/rephrased entities; or full semantic safety
of generated prose. This module never claims otherwise, in code, comments,
or docstrings.

No LLM, no external NER service, no new runtime dependency -- pure ``re``/
``unicodedata`` from the standard library only, matching this project's
existing dependency-free, inspectable-over-powerful precedent (BM25,
ADR-0013).

**Extraction rule** (ADR-0014 D8, verbatim): a candidate is a maximal run of
one or more consecutive tokens, each matching ``^[A-Z][a-zA-Z']*$`` after
punctuation-stripping, joined by single spaces, OR a hyphenated compound
where each hyphen-segment independently matches that pattern (treated as one
single-token candidate, e.g. ``Kestrel-Vantage``). A single capitalized
token in sentence-initial position (segment start, or immediately after
``.``/``!``/``?``) is excluded from candidacy *unless* it is followed by
another capitalized token (making it part of a multi-word run).

**Normalization:** Unicode NFC normalization; internal whitespace collapsed
to a single space; leading/trailing punctuation (quotes, commas, periods,
parentheses) stripped from each token; internal apostrophes and hyphens
within a token are preserved. Matching is case-insensitive.
"""

import re
import unicodedata

from app.schemas.claims import AnalysisClaim, EvidenceCitation

ENTITY_VOCABULARY_LIMITATION_TEXT = (
    "This check proves only that candidate lexical references detected by this "
    "deterministic heuristic are consistent with the trusted vocabulary derived from "
    "this packet's own claim text and citation excerpts. It does NOT prove exhaustive "
    "named-entity detection, semantic identity, non-reality of every string, absence of "
    "undetected lowercase/rephrased entities, or full semantic safety of generated prose."
)

# ADR-0014 D8's exact candidate-token pattern: a leading uppercase letter,
# followed by zero or more ASCII letters/apostrophes. Applied per
# hyphen-segment for a hyphenated compound (see _is_capitalized_unit).
_BASE_TOKEN_PATTERN = re.compile(r"^[A-Z][a-zA-Z']*$")

# Characters stripped from *both ends* of a raw whitespace-delimited token
# before candidacy is evaluated -- quotes (straight and curly), commas,
# periods, semicolons, colons, terminal punctuation, and brackets/parens.
# Internal apostrophes/hyphens are never touched, since ``str.strip`` only
# removes matching characters from the ends.
_TOKEN_STRIP_CHARS = "\"'“”‘’(),.;:!?[]{}"

# Trailing characters ignored when deciding whether a raw token *ends* a
# sentence (a token like ``site."`` should still count as sentence-ending
# even though a closing quote follows the period).
_TRAILING_QUOTE_CHARS = "\"'“”‘’)]}"
_SENTENCE_END_CHARS = (".", "!", "?")


def _clean_token(raw_token: str) -> str:
    """Strips leading/trailing punctuation from one whitespace-delimited
    token, preserving internal apostrophes/hyphens."""
    return raw_token.strip(_TOKEN_STRIP_CHARS)


def _raw_token_ends_sentence(raw_token: str) -> bool:
    trimmed = raw_token.rstrip(_TRAILING_QUOTE_CHARS)
    return bool(trimmed) and trimmed[-1] in _SENTENCE_END_CHARS


def _is_capitalized_unit(cleaned_token: str) -> bool:
    """A cleaned token is a "capitalized unit" if it matches the base
    pattern directly, or is a hyphenated compound whose every hyphen-segment
    independently matches the base pattern (ADR-0014 D8)."""
    if not cleaned_token:
        return False
    if "-" in cleaned_token:
        segments = cleaned_token.split("-")
        if any(not segment for segment in segments):
            return False
        return all(_BASE_TOKEN_PATTERN.match(segment) is not None for segment in segments)
    return _BASE_TOKEN_PATTERN.match(cleaned_token) is not None


def extract_candidate_entities(text: str) -> tuple[str, ...]:
    """Extracts every candidate entity-like lexical sequence from ``text``,
    per ADR-0014 D8's extraction rule -- in first-occurrence order, *not*
    deduplicated (callers wanting deduplication, e.g. ``verifier.py``,
    dedupe on the normalized form across every segment of a full
    ``AnalystOutput``, not per-call here).
    """
    raw_tokens = text.split()
    candidates: list[str] = []
    current_run: list[str] = []
    current_run_is_sentence_initial = False
    next_token_is_sentence_initial = True

    def flush_run() -> None:
        nonlocal current_run, current_run_is_sentence_initial
        if len(current_run) >= 2:
            candidates.append(" ".join(current_run))
        elif len(current_run) == 1 and not current_run_is_sentence_initial:
            candidates.append(current_run[0])
        current_run = []
        current_run_is_sentence_initial = False

    for raw_token in raw_tokens:
        cleaned = _clean_token(raw_token)
        token_is_sentence_initial = next_token_is_sentence_initial
        next_token_is_sentence_initial = _raw_token_ends_sentence(raw_token)

        if cleaned and _is_capitalized_unit(cleaned):
            if not current_run:
                current_run_is_sentence_initial = token_is_sentence_initial
            current_run.append(cleaned)
        else:
            flush_run()
    flush_run()
    return tuple(candidates)


def _normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalize_candidate(value: str) -> str:
    """NFC-normalizes and lowercases ``value`` for case-insensitive
    substring matching -- applied identically to both a candidate and the
    trusted vocabulary blob before comparison."""
    return unicodedata.normalize("NFC", value).lower()


def build_trusted_entity_vocabulary(
    claims: tuple[AnalysisClaim, ...], citations: tuple[EvidenceCitation, ...]
) -> str:
    """Deterministically concatenates exactly two trusted text sources
    belonging to the packet under verification -- every ``AnalysisClaim
    .claim_text`` and every ``EvidenceCitation.quoted_excerpt`` -- ordered by
    ``claim_id``/``citation_id`` ascending for reproducibility, into one
    NFC-normalized, whitespace-collapsed text blob used only for this
    check's substring matching.

    Never reads ``RetrievalGroundTruthLabel``, raw evidence-chunk full text
    beyond what is actually cited (``quoted_excerpt`` only), or any Phase 6
    (``AnalystOutput``/``GenerationAttempt``) field. Only the ``claims``/
    ``citations`` the caller explicitly passes in contribute to the
    resulting vocabulary -- this function performs no lookup of its own, so
    a claim/citation not belonging to the packet under verification simply
    never reaches it.
    """
    ordered_claim_texts = [
        claim.claim_text for claim in sorted(claims, key=lambda claim: claim.claim_id)
    ]
    ordered_citation_excerpts = [
        citation.quoted_excerpt
        for citation in sorted(citations, key=lambda citation: citation.citation_id)
    ]
    raw_blob = " ".join((*ordered_claim_texts, *ordered_citation_excerpts))
    return _normalize_whitespace(unicodedata.normalize("NFC", raw_blob))


def candidate_matches_vocabulary(candidate: str, vocabulary_blob: str) -> bool:
    """``True`` iff ``candidate``'s normalized form appears as a contiguous
    substring of ``vocabulary_blob``'s normalized form."""
    return normalize_candidate(candidate) in normalize_candidate(vocabulary_blob)
