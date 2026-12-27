"""Test-only builders for training unit tests.

Assembles a full labeled, split, feature-extracted population from the
real synthetic generator -- built the same way
``tests.unit.evaluation.factories.make_scenario`` is, never hand-assembled,
so ``Scenario``'s referential-integrity validator is always satisfied.
"""

from dataclasses import dataclass, field
from uuid import UUID

from app.evaluation.splitting import SplitConfig, SplitName, split_dataset
from app.features.extraction import FeatureVector, extract_features
from app.features.feature_set import DEFAULT_FEATURE_SET, FeatureSetDefinition
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION, LabelDefinition
from app.labeling.labels import LabelResult, compute_label
from app.schemas.scenario import Scenario
from app.training.contract import ScoredExample, ValidationSubsplitConfig
from app.training.validation_subsplit import SubsplitName, split_validation_subsets
from synthetic_data.generators.scenario_generator import generate_dataset


@dataclass
class TrainingPopulation:
    scenarios: list[Scenario]
    labels_by_id: dict[UUID, LabelResult]
    features_by_id: dict[UUID, FeatureVector]
    split_assignments: dict[UUID, SplitName]
    subsplit_assignments: dict[UUID, SubsplitName] = field(default_factory=dict)

    def scenarios_in(self, split: SplitName) -> list[Scenario]:
        return [s for s in self.scenarios if self.split_assignments[s.scenario_id] == split]

    def features_in(self, split: SplitName) -> list[FeatureVector]:
        return [self.features_by_id[s.scenario_id] for s in self.scenarios_in(split)]

    def scenarios_in_subsplit(self, subsplit: SubsplitName) -> list[Scenario]:
        validation = self.scenarios_in(SplitName.VALIDATION)
        return [s for s in validation if self.subsplit_assignments[s.scenario_id] == subsplit]

    def features_in_subsplit(self, subsplit: SubsplitName) -> list[FeatureVector]:
        return [self.features_by_id[s.scenario_id] for s in self.scenarios_in_subsplit(subsplit)]


def build_population(
    *,
    seed: int = 1,
    scenario_count: int = 400,
    feature_set: FeatureSetDefinition = DEFAULT_FEATURE_SET,
    label_definition: LabelDefinition = DEFAULT_LABEL_DEFINITION,
    split_config: SplitConfig | None = None,
    subsplit_config: ValidationSubsplitConfig | None = None,
) -> TrainingPopulation:
    scenarios = generate_dataset(seed, scenario_count)
    labels_by_id = {s.scenario_id: compute_label(s, label_definition) for s in scenarios}
    features_by_id = {s.scenario_id: extract_features(s, feature_set) for s in scenarios}
    split_assignments, _warnings = split_dataset(
        scenarios, label_definition, split_config or SplitConfig()
    )

    population = TrainingPopulation(
        scenarios=scenarios,
        labels_by_id=labels_by_id,
        features_by_id=features_by_id,
        split_assignments=split_assignments,
    )

    validation_scenarios = population.scenarios_in(SplitName.VALIDATION)
    if validation_scenarios:
        subsplit_assignments, _sub_warnings = split_validation_subsets(
            validation_scenarios, label_definition, subsplit_config or ValidationSubsplitConfig()
        )
        population.subsplit_assignments = subsplit_assignments

    return population


def to_scored_examples(
    scenarios: list[Scenario],
    labels_by_id: dict[UUID, LabelResult],
    scores_by_id: dict[UUID, float],
) -> list[ScoredExample]:
    return [
        ScoredExample(
            scenario_id=scenario.scenario_id,
            score=scores_by_id[scenario.scenario_id],
            is_positive=labels_by_id[scenario.scenario_id].is_positive,
        )
        for scenario in scenarios
    ]
