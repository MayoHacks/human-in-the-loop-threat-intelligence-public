"""Enforced metadata-visibility classification for the Phase 5A evidence
corpus (ADR-0013, plan section Z).

This module is deliberately separate from ``evidence_corpus.py`` (which it
is *not* imported by) so that classifying a field never requires knowing
about retrieval-evaluation truth: ``EVALUATION_ONLY_FIELD_NAMES`` is a
fixed, hand-maintained set of field names, not derived by importing
``RetrievalGroundTruthLabel`` itself.
"""

from app.schemas.enums import MetadataVisibility

# Registry mapping each EvidenceDocument/EvidenceChunk/EvidenceCorpusManifest
# field name to the visibility classification(s) it carries. A field may
# carry more than one classification (e.g. `source_category` is both
# retrievable content and a filter predicate).
EVIDENCE_CORPUS_FIELD_VISIBILITY: dict[str, tuple[MetadataVisibility, ...]] = {
    # Retrievable
    "content": (MetadataVisibility.RETRIEVABLE,),
    "provenance": (MetadataVisibility.RETRIEVABLE,),
    "is_synthetic": (MetadataVisibility.RETRIEVABLE,),
    "evidentiary_stance": (MetadataVisibility.RETRIEVABLE,),
    "document_type": (MetadataVisibility.RETRIEVABLE,),
    "reliability": (MetadataVisibility.RETRIEVABLE,),
    # Retrievable and filterable
    "source_category": (MetadataVisibility.RETRIEVABLE, MetadataVisibility.FILTERABLE),
    "document_timestamp": (MetadataVisibility.RETRIEVABLE, MetadataVisibility.FILTERABLE),
    # Filterable only
    "dataset_snapshot_id": (MetadataVisibility.FILTERABLE,),
    "scenario_id": (MetadataVisibility.FILTERABLE,),
    # Administrative -- governance/lineage/audit metadata, never mixed into
    # retrievable content
    "generator_id": (MetadataVisibility.ADMINISTRATIVE,),
    "generator_version": (MetadataVisibility.ADMINISTRATIVE,),
    "generator_config_version": (MetadataVisibility.ADMINISTRATIVE,),
    "seed": (MetadataVisibility.ADMINISTRATIVE,),
    "schema_version": (MetadataVisibility.ADMINISTRATIVE,),
    "content_checksum": (MetadataVisibility.ADMINISTRATIVE,),
}

# Embedded within provenance.transformation_chain as a "chunked:v<...>"
# entry rather than a literal top-level field -- recorded here for
# documentation completeness, not as an EVIDENCE_CORPUS_FIELD_VISIBILITY key.
CHUNKING_CONFIG_VERSION_VISIBILITY = MetadataVisibility.ADMINISTRATIVE

# The evaluation-only fields RetrievalGroundTruthLabel carries that are
# semantically retrieval-evaluation-truth content (plan section Z's
# "Evaluation-only" row: relevance_label/rationale) plus the label's own
# identifier. These must never appear as a field name on EvidenceDocument,
# EvidenceChunk, or EvidenceCorpusManifest. Deliberately excludes fields
# RetrievalGroundTruthLabel shares by project-wide convention with nearly
# every other schema (scenario_id, is_synthetic, provenance) and its
# evidence_chunk_id foreign key, which is expected -- by design -- to match
# the chunk it references.
EVALUATION_ONLY_FIELD_NAMES: frozenset[str] = frozenset(
    {"label_id", "relevance_label", "rationale"}
)


def assert_no_evaluation_only_fields(model_fields: set[str]) -> None:
    """Raise ``AssertionError`` if any evaluation-only field name is
    present in ``model_fields``.

    Used by tests to structurally confirm that EvidenceDocument,
    EvidenceChunk, and EvidenceCorpusManifest never carry a
    retrieval-evaluation-truth field.
    """
    leaked = model_fields & EVALUATION_ONLY_FIELD_NAMES
    assert not leaked, f"evaluation-only field name(s) leaked onto a retrievable schema: {leaked}"
