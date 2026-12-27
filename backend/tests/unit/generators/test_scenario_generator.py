import inspect

from app.schemas import ReviewStatus
from synthetic_data.generators.scenario_generator import generate_dataset, generate_scenario


def test_generator_functions_never_reference_human_review() -> None:
    source = inspect.getsource(generate_dataset) + inspect.getsource(generate_scenario)
    assert "HumanReview" not in source


def test_every_generated_assessment_is_pending_and_not_human_approved() -> None:
    for scenario in generate_dataset(seed=5, count=12):
        assert scenario.assessment.review_status == ReviewStatus.PENDING
        assert scenario.assessment.human_approved is False


def test_every_scenario_has_exactly_one_generated_audit_event() -> None:
    for scenario in generate_dataset(seed=5, count=6):
        assert len(scenario.audit_trail) == 1
        assert scenario.audit_trail[0].action.value == "generated"
