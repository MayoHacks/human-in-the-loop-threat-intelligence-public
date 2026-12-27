"""A filter for short text that an imported file supplies and the dashboard shows (ADR-0030, the
vendor and name amendment of 2026-11-26, items 1 and 4e).

Pure: it reads no file and opens no connection. A value is kept whole or left out; it is never
silently altered beyond trimming and NFC normalization.
"""

import unicodedata

_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
"""Control (which includes tab and newline), format (which includes zero-width characters, the
byte-order mark, and the bidirectional override and isolate characters), surrogate, private-use,
unassigned, and the line and paragraph separators."""

_INVISIBLE_OTHERS = frozenset(
    {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0}
    | set(range(0x180B, 0x1810))
    | set(range(0xFE00, 0xFE10))
    | set(range(0xE0100, 0xE01F0))
)
"""Characters in other categories that draw nothing or only change how a neighbour is drawn:
the combining grapheme joiner, the Hangul and Khmer fillers, the Mongolian and general variation
selectors, the blank braille cell. Together with the categories above, nothing that can hide or
reorder what is shown."""


def _is_hidden(char: str) -> bool:
    return unicodedata.category(char) in _HIDDEN_CATEGORIES or ord(char) in _INVISIBLE_OTHERS


def has_hidden_character(value: str) -> bool:
    """True when ``value`` holds a control, invisible, or text-direction character."""
    return any(_is_hidden(char) for char in value)


def visible_text_or_none(value: str | None, *, max_chars: int) -> str | None:
    """``value`` trimmed and NFC-normalized, cut to ``max_chars``; ``None`` if it is missing, empty,
    or holds a character that could hide or reorder what is shown."""
    if value is None or has_hidden_character(value):
        return None  # checked before trimming, so a tab or separator at an edge is not trimmed away
    text = unicodedata.normalize("NFC", value.strip())
    return text[:max_chars].rstrip() or None
