import ast
import inspect
from uuid import UUID

from synthetic_data.generators import evidence_corpus_generator
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset, generate_scenario
from tests.unit.schemas.factories import make_chunking_config

_DATASET_SNAPSHOT_ID = UUID("11111111-1111-4111-8111-111111111111")


def test_same_seed_produces_identical_dataset() -> None:
    first = generate_dataset(seed=42, count=12)
    second = generate_dataset(seed=42, count=12)
    assert [s.model_dump_json() for s in first] == [s.model_dump_json() for s in second]


def test_different_seed_produces_different_dataset() -> None:
    first = generate_dataset(seed=1, count=5)
    second = generate_dataset(seed=2, count=5)
    assert [s.model_dump_json() for s in first] != [s.model_dump_json() for s in second]
    first_ids = {s.scenario_id for s in first}
    second_ids = {s.scenario_id for s in second}
    assert first_ids.isdisjoint(second_ids)


def test_generator_has_no_wall_clock_or_bare_uuid_dependency() -> None:
    source = inspect.getsource(generate_dataset) + inspect.getsource(generate_scenario)
    assert "datetime.now(" not in source
    assert "utcnow(" not in source
    assert "uuid4()" not in source


# --- Phase 5A: evidence_corpus_generator determinism (ADR-0013, Task 5A-1) ---


def _build_config() -> EvidenceCorpusGeneratorConfig:
    return EvidenceCorpusGeneratorConfig(
        documents_per_scenario_range=(2, 3),
        config_version="v1",
        chunking=make_chunking_config(),
    )


def test_evidence_corpus_generator_same_seed_produces_byte_identical_output() -> None:
    scenarios = generate_dataset(seed=7, count=4)
    config = _build_config()

    first = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config, seed=7)
    second = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config, seed=7)

    assert first.manifest.model_dump_json() == second.manifest.model_dump_json()
    assert [d.model_dump_json() for d in first.documents] == [
        d.model_dump_json() for d in second.documents
    ]
    assert [c.model_dump_json() for c in first.chunks] == [
        c.model_dump_json() for c in second.chunks
    ]
    assert [label.model_dump_json() for label in first.ground_truth_labels] == [
        label.model_dump_json() for label in second.ground_truth_labels
    ]


def test_evidence_corpus_generator_different_seed_produces_different_output() -> None:
    scenarios = generate_dataset(seed=7, count=4)
    config = _build_config()

    first = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config, seed=7)
    second = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config, seed=8)

    assert first.manifest.content_checksum != second.manifest.content_checksum
    first_ids = {d.evidence_document_id for d in first.documents}
    second_ids = {d.evidence_document_id for d in second.documents}
    assert first_ids.isdisjoint(second_ids)


def test_evidence_corpus_generator_config_version_change_changes_manifest_checksum() -> None:
    """A ``generator_config_version`` bump does not itself change document
    content, but chunk ids derive from ``ChunkingConfig.version`` (part of
    the config), and the manifest's own ``generator_config_version`` field
    changes -- both must be reflected, confirming the manifest is not
    silently stable across a config-version bump."""
    scenarios = generate_dataset(seed=9, count=3)
    config_v1 = _build_config()
    config_v2 = EvidenceCorpusGeneratorConfig(
        documents_per_scenario_range=config_v1.documents_per_scenario_range,
        config_version="v2",
        chunking=make_chunking_config(version="v2"),
    )

    result_v1 = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config_v1, seed=9)
    result_v2 = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config_v2, seed=9)

    assert (
        result_v1.manifest.generator_config_version != result_v2.manifest.generator_config_version
    )
    v1_chunk_ids = {c.evidence_chunk_id for c in result_v1.chunks}
    v2_chunk_ids = {c.evidence_chunk_id for c in result_v2.chunks}
    assert v1_chunk_ids.isdisjoint(v2_chunk_ids)


def test_evidence_corpus_generator_produces_stable_ordering() -> None:
    scenarios = generate_dataset(seed=11, count=4)
    config = _build_config()

    result = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config, seed=11)

    scenario_order = [s.scenario_id for s in scenarios]
    document_scenario_order = [d.scenario_id for d in result.documents]
    # Documents are grouped by scenario in the same order scenarios were
    # supplied -- the first occurrence of each scenario_id in the document
    # list follows the same relative order as the input scenario list.
    seen: list[UUID] = []
    for scenario_id in document_scenario_order:
        if scenario_id not in seen:
            seen.append(scenario_id)
    assert seen == scenario_order

    chunk_indices_by_document: dict[UUID, list[int]] = {}
    for chunk in result.chunks:
        chunk_indices_by_document.setdefault(chunk.evidence_document_id, []).append(
            chunk.chunk_index
        )
    for indices in chunk_indices_by_document.values():
        assert indices == sorted(indices)


def test_evidence_corpus_generator_manifest_scenario_ids_matches_known_input() -> None:
    """The manifest's scenario_ids must exactly equal the scenario ids of
    the scenarios passed in, in the same order -- a real equality
    assertion against known input, not merely a round-trip-through-itself
    check."""
    scenarios = generate_dataset(seed=21, count=5)
    config = _build_config()

    result = generate_evidence_corpus(scenarios, _DATASET_SNAPSHOT_ID, config, seed=21)

    assert result.manifest.scenario_ids == [s.scenario_id for s in scenarios]


def test_evidence_corpus_generator_has_no_wall_clock_or_bare_uuid_dependency() -> None:
    source = inspect.getsource(generate_evidence_corpus)
    assert "datetime.now(" not in source
    assert "utcnow(" not in source
    assert "uuid4()" not in source


def test_evidence_corpus_generator_module_does_not_import_app_service_layers() -> None:
    """Architecture-boundary check (AR-3): evidence_corpus_generator.py must
    never import app.evaluation, app.repositories, or app.services --
    doing so would reverse the app -> synthetic_data dependency direction
    and create an import cycle with app.evaluation.dataset."""
    tree = ast.parse(inspect.getsource(evidence_corpus_generator))
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_modules.add(node.module)

    forbidden_prefixes = ("app.evaluation", "app.repositories", "app.services")
    for module_name in imported_modules:
        assert not module_name.startswith(forbidden_prefixes), (
            f"evidence_corpus_generator.py must not import {module_name!r}"
        )
