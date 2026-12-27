"""Prompt-template registry (Phase 6 Task 6B, ADR-0014 D9).

Mirrors ``app.features.registry.resolve_feature_set``'s flat, explicit
dict-lookup pattern: every registered ``(prompt_id, prompt_version)`` pair is
hand-entered here, never dynamically discovered. Templates are checked-in,
hand-authored, never generated, and must live under the allowlisted
``backend/app/analyst/prompts/`` directory (``app.config
.get_analyst_prompt_template_path``'s existing path-confinement logic).

Belt-and-suspenders content verification (ADR-0014 D9): in addition to path
confinement, every registry entry records the loaded file's expected SHA-256
content checksum (mirroring ``app.adapters.postgres.retrieval_mappers``'s
existing checksum convention -- ``hashlib.sha256(...).hexdigest()`` over the
UTF-8-encoded content). A checksum mismatch means an on-disk edit occurred
without a corresponding registry update, so it is treated identically to an
unregistered version: ``UnsupportedPromptVersionError`` (the plan's preferred
resolution -- no new error type is introduced for this case, since the
existing error already fits: an unverifiable template is, from the caller's
point of view, not a resolvable registered version).

This module resolves the checked-in default template's path via
``app.config.get_analyst_prompt_template_path()`` (which honors
``ANALYST_PROMPT_TEMPLATE_PATH`` overrides, still confined to the prompts
directory) only for the one registry entry currently configured as that
default. Any other registered template file is confined inline against the
identical allowlisted directory, so no registry entry can ever load a file
outside ``backend/app/analyst/prompts/``.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from app.analyst.errors import UnsupportedPromptVersionError

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


@dataclass(frozen=True)
class AnalystPromptTemplate:
    """A resolved, content-verified prompt template ready for
    placeholder substitution."""

    prompt_id: str
    prompt_version: str
    template_text: str
    required_placeholders: tuple[str, ...]


@dataclass(frozen=True)
class _PromptRegistryEntry:
    filename: str
    required_placeholders: tuple[str, ...]
    content_checksum: str
    is_configured_default: bool = False


# The context builder (app.analyst.context_builder) fills exactly these
# named placeholders -- kept in sync with analyst_v1.txt's own placeholder
# set by the sanity test in test_prompts.py.
_ANALYST_V1_REQUIRED_PLACEHOLDERS: tuple[str, ...] = (
    "core_assessment",
    "abstention_uncertainty",
    "packet_identity",
    "claims_section",
    "citations_section",
    "limitation_note",
    "disclosure",
)

# SHA-256 hex digest of the checked-in backend/app/analyst/prompts/analyst_v1.txt
# content, recorded by hand at registration time -- recomputed and compared on
# every resolution (see resolve_prompt_template below).
_ANALYST_V1_CONTENT_CHECKSUM = (
    "c30f17a2a029df658ab336defc712b2bf45c0157c80902e82299aec3b6f35557"
)

_PROMPT_REGISTRY: dict[tuple[str, str], _PromptRegistryEntry] = {
    ("analyst_v1", "1.0"): _PromptRegistryEntry(
        filename="analyst_v1.txt",
        required_placeholders=_ANALYST_V1_REQUIRED_PLACEHOLDERS,
        content_checksum=_ANALYST_V1_CONTENT_CHECKSUM,
        is_configured_default=True,
    ),
}


def _sha256_hex(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _load_registered_template_content(entry: _PromptRegistryEntry) -> str:
    if entry.is_configured_default:
        # Reuses app.config's existing path-confinement/existence checks --
        # never reimplemented here. Imported lazily (function-local) so this
        # module's own import graph stays a pure leaf for every non-default
        # registry entry, mirroring the narrow-import discipline the rest of
        # app.analyst follows.
        from app.config import get_analyst_prompt_template_path

        path = get_analyst_prompt_template_path()
    else:
        # Identical confinement check, applied inline for any future
        # non-default registered template file living in the same
        # allowlisted directory.
        candidate = (_PROMPTS_DIR / entry.filename).resolve()
        confined_root = _PROMPTS_DIR.resolve()
        try:
            candidate.relative_to(confined_root)
        except ValueError:
            raise UnsupportedPromptVersionError(
                f"registered prompt template file {entry.filename!r} resolves outside "
                "the allowlisted backend/app/analyst/prompts/ directory."
            ) from None
        if not candidate.is_file():
            raise UnsupportedPromptVersionError(
                f"registered prompt template file {entry.filename!r} does not exist "
                "on disk."
            )
        path = candidate
    return path.read_text(encoding="utf-8")


def resolve_prompt_template(prompt_id: str, prompt_version: str) -> AnalystPromptTemplate:
    """Resolves a registered ``(prompt_id, prompt_version)`` pair to its
    checked-in template content.

    Raises ``UnsupportedPromptVersionError`` for an unregistered pair, or
    for a registered pair whose on-disk content no longer matches the
    registry's recorded checksum (an unreviewed on-disk edit must never
    silently masquerade as the reviewed version).
    """
    entry = _PROMPT_REGISTRY.get((prompt_id, prompt_version))
    if entry is None:
        raise UnsupportedPromptVersionError(
            f"no registered prompt template for prompt_id={prompt_id!r}, "
            f"prompt_version={prompt_version!r}."
        )
    content = _load_registered_template_content(entry)
    if _sha256_hex(content) != entry.content_checksum:
        raise UnsupportedPromptVersionError(
            f"prompt template file {entry.filename!r} content checksum does not match "
            f"the registered checksum for prompt_id={prompt_id!r}, "
            f"prompt_version={prompt_version!r} -- an unreviewed on-disk edit cannot "
            "masquerade as an already-reviewed template version."
        )
    return AnalystPromptTemplate(
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        template_text=content,
        required_placeholders=entry.required_placeholders,
    )


def is_registered_prompt_version(prompt_id: str, prompt_version: str) -> bool:
    """Pure, I/O-free membership check: ``True`` iff ``(prompt_id,
    prompt_version)`` is a registered pair in ``_PROMPT_REGISTRY``.

    Never reads the template file from disk and never verifies its content
    checksum -- unlike ``resolve_prompt_template`` above, which remains the
    sole path that performs filesystem I/O (belt-and-suspenders artifact
    integrity verification at load/generation time, owned by this module on
    Task 6B's behalf). This accessor exists for ``GroundingVerifier``'s
    ``PROMPT_VERSION_LINKAGE`` check (ADR-0014 D8, Task 6C): that check
    verifies only that an already-hydrated ``AnalystOutput``'s
    ``prompt_id``/``prompt_version`` names a version this system has ever
    approved -- not that the currently-loaded on-disk artifact still matches
    expectations, which ``resolve_prompt_template`` already guarantees
    *before* any such ``AnalystOutput`` could exist (generation would have
    failed with ``UnsupportedPromptVersionError`` otherwise). Re-verifying
    the checksum a second time inside verification would be a redundant
    re-proof of something already guaranteed upstream, mirroring
    ``SCHEMA_VERSION_SUPPORTED``'s identical "never re-prove what an earlier
    layer already guarantees" rationale.
    """
    return (prompt_id, prompt_version) in _PROMPT_REGISTRY
