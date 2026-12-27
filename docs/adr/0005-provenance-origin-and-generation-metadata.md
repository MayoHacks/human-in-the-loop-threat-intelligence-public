# 0005. Extend Provenance with an origin discriminator and generation metadata

## Status

Accepted

## Context

Sprint 0 introduced a `Provenance` model (`source_system`, `source_id`,
`retrieved_or_ingested_at`, `transformation_chain`, `is_synthetic`) shaped
around ingestion-style source tracking. Phase 1's assignment calls for a
"ProvenanceRecord" concept that additionally identifies the generator name,
generator version, seed, and generation timestamp for every synthetic
record.

Two options were considered: rename `Provenance` to `ProvenanceRecord` and
extend it, or add a second, generator-specific model alongside the
existing one. The project owner chose to keep the existing model name and
extend it, rather than perform a rename solely to match the Phase 1
prompt's terminology.

## Decision

`Provenance` gains two additions:

- `origin_type: ProvenanceOrigin`, a discriminator with two values:
  `SYNTHETIC_GENERATOR` and `INGESTED_SOURCE`. It defaults to
  `INGESTED_SOURCE` so Sprint 0's existing `Provenance` construction (and
  its test) continue to validate unmodified.
- `generation_metadata: GenerationMetadata | None`, a nested model
  (`generator_name`, `generator_version`, `seed`, `generated_at`) that is
  required when `origin_type == SYNTHETIC_GENERATOR` and forbidden
  otherwise, enforced by a model validator.

Wherever the Phase 1 assignment or its design documents refer to
"ProvenanceRecord," that term refers to this same, now-extended,
`Provenance` model -- there is no second provenance class.

The synthetic-data generator (`backend/synthetic_data/generators/`) always
constructs `Provenance` with `origin_type=SYNTHETIC_GENERATOR` and a
populated `generation_metadata`. A future ingestion module (Phase 2+) would
construct `Provenance` with `origin_type=INGESTED_SOURCE` and no generation
metadata, using the pre-existing `source_system`/`source_id` fields as
originally designed.

## Consequences

- One provenance concept for the whole project; no risk of two
  provenance-shaped models drifting apart over time.
- Sprint 0's committed `Provenance` construction pattern and its test
  remain valid without modification.
- A caller that forgets to set `origin_type=SYNTHETIC_GENERATOR` when it
  should would silently get the wrong discriminator with no
  `generation_metadata` enforcement; this is mitigated because only the
  synthetic-data generator constructs generator-origin provenance in this
  phase, and its own tests assert the correct origin/metadata are always
  set.
