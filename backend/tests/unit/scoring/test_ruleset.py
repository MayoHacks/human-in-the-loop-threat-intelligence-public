import pytest
from pydantic import ValidationError

from app.schemas.enums import EventCategory
from app.scoring.ruleset import DEFAULT_RULESET, RiskRuleset


def test_default_ruleset_covers_all_categories() -> None:
    assert set(DEFAULT_RULESET.category_base_severity) == set(EventCategory)


def test_ruleset_rejects_incomplete_category_coverage() -> None:
    incomplete: dict[EventCategory, float] = {
        category: 0.2 for category in EventCategory if category != EventCategory.CONTESTED_LOGISTICS
    }
    with pytest.raises(ValidationError):
        RiskRuleset(version="test-ruleset", category_base_severity=incomplete)


def test_ruleset_rejects_unordered_uncertainty_bands() -> None:
    with pytest.raises(ValidationError):
        RiskRuleset(
            version="test-ruleset",
            category_base_severity=dict(DEFAULT_RULESET.category_base_severity),
            uncertainty_level_low_max=0.8,
            uncertainty_level_moderate_max=0.5,
        )


def test_ruleset_round_trips_through_json() -> None:
    restored = RiskRuleset.model_validate_json(DEFAULT_RULESET.model_dump_json())
    assert restored == DEFAULT_RULESET
