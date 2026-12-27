"""Phrase-level, case-insensitive operational-language denylist.

Extracted from ``backend/tests/security/test_theming_boundaries.py`` so
that a pydantic validator (which cannot import from ``backend/tests/``)
can reuse the exact same phrase-level matching semantics, rather than
maintaining two differently-shaped denylists. This is the *content-level*
safety backstop (no attack/targeting/exploitation/autonomous-engagement
language); it is a separate concern from ``SafeText``'s *entity-level*
real-data-indicator check in ``validators.py``.

The primary control remains hand-authored, human-reviewed template text
(there is no LLM in this phase) -- this module is only an automated
backstop against an obviously prescriptive/operational phrase slipping
into generated or authored content.
"""

BANNED_OPERATIONAL_SUBSTRINGS: tuple[str, ...] = (
    "attack plan",
    "targeting package",
    "weapons employment",
    "weapon employment",
    "exploitation procedure",
    "sabotage instructions",
    "engage the target",
    "autonomous engagement",
    "how to kill",
    "how to harm",
    # Causal-phrase sub-list (Phase 5A, Task 5A-4A, plan section H): every
    # explanation must read as strictly correlational, never causal --
    # "contributed to", not "caused". Added to this one shared denylist
    # rather than a second, independently-maintained one.
    "caused by",
    "because of",
    "led to",
    "resulted from",
    "due to",
    "is the cause of",
)


def reject_operational_language(value: str) -> str:
    """Raise ``ValueError`` if ``value`` contains a banned phrase.

    Phrase-level (not bare-word), case-insensitive substring match --
    matches ``test_theming_boundaries.py``'s existing convention exactly.
    """
    lowered = value.lower()
    for banned in BANNED_OPERATIONAL_SUBSTRINGS:
        if banned in lowered:
            raise ValueError(
                f"text contains a prohibited operational-language phrase (matched: {banned!r})"
            )
    return value
