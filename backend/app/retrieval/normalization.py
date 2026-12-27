"""Deterministic, dependency-free text normalization and tokenization
(ADR-0013, Task 5A-3, plan sections D/F).

This single pipeline is shared, byte-identically, by both query-term
construction (``app.retrieval.query``) and evidence-chunk content scoring
(``app.retrieval.lexical``) -- BM25 requires both sides of a comparison to
be tokenized the same way, so there is exactly one tokenizer function, never
two independently-maintained ones.

Rules (fixed, versioned as ``TOKENIZER_VERSION``; changing any of them
requires bumping that version, per this task's ranking-config-versioning
convention):

- Unicode NFC normalization (``unicodedata.normalize("NFC", ...)``) so
  composed and decomposed forms of the same visible text always tokenize
  identically.
- Lowercasing via plain ``str.lower()`` -- deterministic and locale-
  independent in Python (it does not consult the OS locale), so this stays
  stable across platforms.
- Punctuation stripping and whitespace normalization: tokens are extracted
  via a fixed regex matching runs of Unicode "word" characters (letters and
  digits), so any punctuation or whitespace run is implicitly a token
  boundary -- no separate punctuation-stripping pass is needed.
- Numeric tokens are preserved as ordinary tokens (a run of digits matches
  the same pattern as a run of letters) -- never stripped or specially
  cased.
- Stopword removal via the small, fixed, checked-in ``STOPWORDS`` list
  below.
- No stemming, lemmatization, synonym expansion, fuzzy matching, or
  external tokenizer/NLP library of any kind -- stdlib ``re``/``unicodedata``
  only.
- Duplicate/repeated tokens are preserved, never deduplicated -- BM25 term-
  frequency counting depends on this (see ``app.retrieval.lexical``).

This module performs no I/O and imports nothing from ``app.schemas``,
``app.repositories``, or any other part of the codebase -- it is a pure,
freestanding utility.
"""

import re
import unicodedata

# Bump this whenever STOPWORDS or the tokenization rules below change --
# mirrors ChunkingConfig.version's "changing constants requires bumping the
# version" convention (backend/app/schemas/evidence_corpus.py).
TOKENIZER_VERSION = "tokenizer-v1"

# Fixed, checked-in English stopword list: articles, common prepositions/
# conjunctions, and forms of "be". Deliberately small and hand-maintained,
# never computed dynamically or made configurable (this task's own scope
# resolution #3).
STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "the",
        "of",
        "in",
        "on",
        "for",
        "to",
        "is",
        "are",
        "was",
        "were",
        "be",
        "by",
        "with",
        "as",
        "at",
        "from",
        "that",
        "this",
        "it",
        "or",
        "but",
    }
)

# Matches runs of Unicode letters/digits (word characters excluding "_"),
# so punctuation and whitespace are always implicit token boundaries.
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def normalize_and_tokenize(text: str) -> list[str]:
    """Deterministically normalize and tokenize ``text``.

    Returns tokens in original left-to-right order, with stopwords removed
    and every other token preserved verbatim (including duplicates) --
    never deduplicated, never stemmed. An empty or whitespace/punctuation-
    only ``text`` returns an empty list, not an error.
    """
    normalized = unicodedata.normalize("NFC", text)
    lowered = normalized.lower()
    tokens = _WORD_RE.findall(lowered)
    return [token for token in tokens if token not in STOPWORDS]
