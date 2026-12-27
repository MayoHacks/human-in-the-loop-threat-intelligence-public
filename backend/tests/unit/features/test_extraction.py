import inspect

import pytest

from app.features.extraction import extract_features
from app.features.feature_set import DEFAULT_FEATURE_SET
from app.features.registry import UnknownFeatureSetVersionError, resolve_feature_set
from tests.unit.features.factories import make_scenario

_LEAKAGE_DENYLIST = ("risk_score", "risk_tier", "review_status", "human_approved")


def test_extract_features_is_deterministic_for_identical_input() -> None:
    scenario = make_scenario(seed=11, index=0)
    first = extract_features(scenario, DEFAULT_FEATURE_SET)
    second = extract_features(scenario, DEFAULT_FEATURE_SET)
    assert first.model_dump_json() == second.model_dump_json()


def test_extract_features_source_has_no_leakage_denylist_terms() -> None:
    source = inspect.getsource(extract_features)
    for term in _LEAKAGE_DENYLIST:
        assert term not in source


def test_feature_set_declared_names_exclude_leakage_denylist() -> None:
    for term in _LEAKAGE_DENYLIST:
        assert term not in DEFAULT_FEATURE_SET.feature_names


def test_feature_vector_keys_match_declared_feature_names_across_variants() -> None:
    # seed=1, index 0..11 walks every (signal_level, contradictory, incomplete)
    # combination the generator cycles through (COMBINATIONS has 12 entries).
    for index in range(12):
        scenario = make_scenario(seed=1, index=index)
        vector = extract_features(scenario, DEFAULT_FEATURE_SET)
        assert set(vector.values.keys()) == set(DEFAULT_FEATURE_SET.feature_names)
        assert set(vector.missingness.keys()) == set(DEFAULT_FEATURE_SET.feature_names)


def test_extract_features_computes_evidence_and_confidence_correctly() -> None:
    scenario = make_scenario(seed=5, index=2)
    vector = extract_features(scenario, DEFAULT_FEATURE_SET)

    assert vector.values["evidence_count"] == float(len(scenario.evidence_items))
    assert vector.values["confidence_score"] == scenario.assessment.confidence.score
    assert vector.scenario_id == scenario.scenario_id
    assert vector.source_assessment_id == scenario.assessment.assessment_id
    assert vector.source_model_version == scenario.assessment.model_version


def test_resolve_unknown_feature_set_version_raises() -> None:
    with pytest.raises(UnknownFeatureSetVersionError):
        resolve_feature_set("not-a-real-version")
