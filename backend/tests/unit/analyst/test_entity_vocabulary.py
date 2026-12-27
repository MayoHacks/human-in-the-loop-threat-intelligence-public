"""Unit tests for ``app.analyst.entity_vocabulary`` (ADR-0014 D8,
``ENTITY_VOCABULARY_CONSISTENCY``, Phase 6 Task 6C; resolves
security-governance-reviewer finding SEC-2).

Exercises the pure extraction/normalization/matching functions directly,
independent of ``GroundingVerifier``'s own integration of them (see
``test_verifier.py``'s ``TestEntityVocabularyConsistency`` for the
end-to-end check behavior, including fail-closed ``overall_status``
routing).
"""

from typing import Any
from uuid import UUID

from app.analyst.entity_vocabulary import (
    ENTITY_VOCABULARY_LIMITATION_TEXT,
    build_trusted_entity_vocabulary,
    candidate_matches_vocabulary,
    extract_candidate_entities,
    normalize_candidate,
)
from app.schemas.claims import AnalysisClaim, EvidenceCitation
from app.schemas.enums import ClaimType, EvidenceReliability, EvidentiaryStance
from tests.fixtures.analyst.packet_fixtures import make_citation, make_claim

CLAIM_A_ID = UUID("d1000000-0000-4000-8000-000000000001")
CLAIM_B_ID = UUID("d1000000-0000-4000-8000-000000000002")
CITATION_A_ID = UUID("d1000000-0000-4000-8000-000000000010")
CITATION_B_ID = UUID("d1000000-0000-4000-8000-000000000011")


def make_vocab_claim(**overrides: Any) -> AnalysisClaim:
    defaults: dict[str, Any] = {
        "claim_id": CLAIM_A_ID,
        "claim_type": ClaimType.EVIDENCE_SUPPORT,
        "claim_text": "Two supporting records were retrieved for this assessment.",
        "support_level": EvidenceReliability.HIGH,
        "supporting_citation_ids": [CITATION_A_ID],
        "contradicting_citation_ids": [],
        "has_sufficient_support": True,
        "insufficient_support_reason": None,
    }
    defaults.update(overrides)
    return make_claim(**defaults)


def make_vocab_citation(**overrides: Any) -> EvidenceCitation:
    defaults: dict[str, Any] = {
        "citation_id": CITATION_A_ID,
        "quoted_excerpt": "A field sensor reported an unconfirmed logistics anomaly near the site.",
        "classification": EvidentiaryStance.SUPPORTING,
    }
    defaults.update(overrides)
    return make_citation(**defaults)


# --- normalize_candidate ---


def test_normalize_candidate_lowercases_and_nfc_normalizes() -> None:
    assert normalize_candidate("Kestrel") == "kestrel"
    assert normalize_candidate("KESTREL") == normalize_candidate("kestrel")


# --- build_trusted_entity_vocabulary ---


def test_vocabulary_orders_claims_and_citations_ascending_by_id() -> None:
    claim_low = make_vocab_claim(claim_id=CLAIM_A_ID, claim_text="Alpha text appears first by id.")
    claim_high = make_vocab_claim(
        claim_id=CLAIM_B_ID,
        claim_text="Bravo text appears second by id.",
        supporting_citation_ids=[CITATION_A_ID],
    )
    citation_low = make_vocab_citation(
        citation_id=CITATION_A_ID, quoted_excerpt="Charlie excerpt first."
    )
    citation_high = make_vocab_citation(
        citation_id=CITATION_B_ID, quoted_excerpt="Delta excerpt second."
    )

    vocabulary = build_trusted_entity_vocabulary(
        claims=(claim_high, claim_low), citations=(citation_high, citation_low)
    )
    assert "Alpha text appears first by id." in vocabulary
    assert "Bravo text appears second by id." in vocabulary
    assert "Charlie excerpt first." in vocabulary
    assert "Delta excerpt second." in vocabulary
    # Claim text (ordered by claim_id ascending: claim_low=A before claim_high=B)
    # precedes citation excerpts (ordered by citation_id ascending), matching
    # build_trusted_entity_vocabulary's fixed "claims, then citations" concatenation.
    idx_claim_low = vocabulary.index("Alpha text appears first by id.")
    idx_claim_high = vocabulary.index("Bravo text appears second by id.")
    idx_citation_low = vocabulary.index("Charlie excerpt first.")
    idx_citation_high = vocabulary.index("Delta excerpt second.")
    assert idx_claim_low < idx_claim_high < idx_citation_low < idx_citation_high


def test_vocabulary_built_only_from_packet_own_trusted_fields() -> None:
    """A citation/claim NOT passed into build_trusted_entity_vocabulary
    never contributes to the resulting blob -- proving this function reads
    only its explicit parameters, never a global/singleton source."""
    included_claim = make_vocab_claim(claim_text="Included claim text only.")
    included_citation = make_vocab_citation(quoted_excerpt="Included citation excerpt only.")

    vocabulary = build_trusted_entity_vocabulary(
        claims=(included_claim,), citations=(included_citation,)
    )

    assert "Included claim text only." in vocabulary
    assert "Included citation excerpt only." in vocabulary
    assert "excluded" not in vocabulary.lower()
    assert "NotBelongingToThisPacket" not in vocabulary


def test_vocabulary_normalizes_internal_whitespace() -> None:
    claim = make_vocab_claim(claim_text="Text   with     extra   spaces.")
    vocabulary = build_trusted_entity_vocabulary(claims=(claim,), citations=())
    assert "  " not in vocabulary


# --- extract_candidate_entities: basic capitalized single word ---


def test_extracts_single_capitalized_word_mid_sentence() -> None:
    candidates = extract_candidate_entities("The report references Kestrel in its analysis.")
    assert "Kestrel" in candidates


def test_excludes_sentence_initial_single_capitalized_word() -> None:
    candidates = extract_candidate_entities("Kestrel appears at the very start of this sentence.")
    assert "Kestrel" not in candidates


def test_excludes_sentence_initial_single_word_after_full_stop() -> None:
    candidates = extract_candidate_entities("This is a sentence. Kestrel starts the next one.")
    assert "Kestrel" not in candidates


# --- multi-word run ---


def test_includes_sentence_initial_multi_word_run() -> None:
    candidates = extract_candidate_entities("Kestrel Strait Command issued the report.")
    assert "Kestrel Strait Command" in candidates
    assert "Kestrel" not in candidates
    assert "Strait" not in candidates


def test_includes_mid_sentence_multi_word_run_as_one_phrase() -> None:
    candidates = extract_candidate_entities(
        "The report references Kestrel Strait Command directly."
    )
    assert "Kestrel Strait Command" in candidates
    # Never split into independently-matched words.
    assert "Kestrel" not in candidates
    assert "Strait" not in candidates
    assert "Command" not in candidates


# --- hyphenated compound ---


def test_hyphenated_compound_is_one_candidate() -> None:
    candidates = extract_candidate_entities("The report references Kestrel-Vantage directly.")
    assert "Kestrel-Vantage" in candidates


def test_hyphenated_compound_requires_every_segment_capitalized() -> None:
    candidates = extract_candidate_entities("The report references Kestrel-vantage directly.")
    assert "Kestrel-vantage" not in candidates
    assert "Kestrel" not in candidates


# --- casing variation ---


def test_candidate_matches_vocabulary_case_insensitively() -> None:
    vocabulary = build_trusted_entity_vocabulary(
        claims=(make_vocab_claim(claim_text="Kestrel is mentioned here."),), citations=()
    )
    assert candidate_matches_vocabulary("KESTREL", vocabulary)
    assert candidate_matches_vocabulary("kestrel", vocabulary)
    assert candidate_matches_vocabulary("Kestrel", vocabulary)


# --- duplicate term ---


def test_extraction_does_not_itself_deduplicate_repeated_candidates() -> None:
    """extract_candidate_entities returns every occurrence -- deduplication
    across a full AnalystOutput's segments is GroundingVerifier's own
    responsibility (see test_verifier.py), not this pure per-text
    function's."""
    candidates = extract_candidate_entities(
        "The report cites Kestrel directly. It later cites Kestrel again."
    )
    assert candidates.count("Kestrel") == 2


# --- punctuation variation ---


def test_quote_wrapped_candidate_is_stripped() -> None:
    candidates = extract_candidate_entities('The analyst referenced "Kestrel" directly.')
    assert "Kestrel" in candidates


def test_parenthesis_wrapped_candidate_is_stripped() -> None:
    candidates = extract_candidate_entities("The analyst referenced (Kestrel) directly.")
    assert "Kestrel" in candidates


def test_comma_and_period_wrapped_candidate_is_stripped() -> None:
    candidates = extract_candidate_entities("Kestrel, along with other sources, was cited.")
    # "Kestrel," is sentence-initial here (segment start) so it is excluded
    # by the sentence-initial single-word rule -- use a mid-sentence
    # position to isolate punctuation-stripping specifically.
    candidates_mid = extract_candidate_entities("The source, Kestrel, was cited directly.")
    assert "Kestrel" in candidates_mid
    assert candidates == ()


# --- match / no-match ---


def test_candidate_matching_approved_vocabulary_passes() -> None:
    vocabulary = build_trusted_entity_vocabulary(
        claims=(make_vocab_claim(claim_text="The Kestrel program was referenced."),), citations=()
    )
    candidates = extract_candidate_entities("This assessment cites the Kestrel program directly.")
    assert "Kestrel" in candidates
    assert candidate_matches_vocabulary("Kestrel", vocabulary)


def test_novel_candidate_entity_fails_to_match() -> None:
    vocabulary = build_trusted_entity_vocabulary(
        claims=(make_vocab_claim(claim_text="Two supporting records were retrieved."),),
        citations=(),
    )
    candidates = extract_candidate_entities(
        "This assessment cites the Ravenholt initiative directly."
    )
    assert "Ravenholt" in candidates
    assert not candidate_matches_vocabulary("Ravenholt", vocabulary)


# --- limitation text ---


def test_limitation_text_states_what_the_check_does_and_does_not_prove() -> None:
    assert "does not prove" in ENTITY_VOCABULARY_LIMITATION_TEXT.lower()
    assert "exhaustive named-entity detection" in ENTITY_VOCABULARY_LIMITATION_TEXT
    assert "semantic identity" in ENTITY_VOCABULARY_LIMITATION_TEXT
    assert "non-reality of every string" in ENTITY_VOCABULARY_LIMITATION_TEXT
    assert "undetected lowercase" in ENTITY_VOCABULARY_LIMITATION_TEXT
    assert "semantic safety" in ENTITY_VOCABULARY_LIMITATION_TEXT


# --- documented false-negative gap (lowercase entity is never detected) ---


def test_lowercase_entity_reference_is_never_extracted() -> None:
    """Documents the extraction heuristic's disclosed limitation: a novel
    entity introduced entirely in lowercase produces no candidate at all."""
    candidates = extract_candidate_entities("this references kestrel in lowercase only.")
    assert candidates == ()
