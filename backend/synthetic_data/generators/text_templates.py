"""Fixed, hand-authored narrative templates for the synthetic-data
generator.

All templates are descriptive and analytical, never prescriptive: they
report indicators and patterns for a human analyst's review. None of them
contain attack plans, targeting packages, weapons-employment instructions,
exploitation procedures, sabotage instructions, or any recommendation of
autonomous engagement, targeting, or response. `test_theming_boundaries.py`
checks generated output against a keyword denylist as an automated
backstop, but the primary control is this fixed, human-reviewed template
set -- there is no free-form (LLM) narrative generation in this phase.
"""

from app.schemas.enums import EventCategory, EvidenceDocumentType

EVENT_SUMMARY_TEMPLATES: dict[EventCategory, tuple[str, ...]] = {
    EventCategory.FORCE_PROTECTION_ANOMALY: (
        "Unscheduled presence reported near {entity} in the vicinity of {location}.",
        "Perimeter monitoring at {location} noted an unexplained approach involving {entity}.",
    ),
    EventCategory.CONTESTED_LOGISTICS: (
        "Supply movement associated with {entity} was delayed or rerouted near {location}.",
        "Reporting indicates disruption to a logistics route used by {entity} near {location}.",
    ),
    EventCategory.COMMUNICATIONS_DEGRADATION: (
        "Communications reliability associated with {entity} degraded in the {location} area.",
        "Analysts noted intermittent signal loss affecting {entity} near {location}.",
    ),
    EventCategory.CYBER_ENABLED_OPERATIONAL_DISRUPTION: (
        "Anomalous network activity was observed affecting a system associated with {entity}.",
        "A fictional system linked to {entity} at {location} showed irregular access patterns.",
    ),
    EventCategory.SUSPICIOUS_MOVEMENT_OR_POSTURE_CHANGE: (
        "A posture change was reported for {entity} in the {location} area.",
        "Movement inconsistent with routine patterns was noted for {entity} near {location}.",
    ),
    EventCategory.INFRASTRUCTURE_INTERRUPTION: (
        "An infrastructure asset near {location} associated with {entity} experienced "
        "an interruption.",
        "Service disruption was reported at a facility near {location} linked to {entity}.",
    ),
    EventCategory.COORDINATED_MULTI_DOMAIN_INDICATORS: (
        "Multiple, loosely correlated indicators involving {entity} were reported near {location}.",
        "Analysts flagged a possible pattern spanning several domains involving {entity}.",
    ),
    EventCategory.DECEPTION_OR_CONFLICTING_EVIDENCE: (
        "Reporting on {entity} near {location} contains apparent inconsistencies.",
        "Two independent reports about {entity} could not be reconciled.",
    ),
    EventCategory.ESCALATION_RISK_MONITORING: (
        "Analysts are monitoring a gradual change in conditions involving {entity} "
        "near {location}.",
        "A slow-developing trend involving {entity} warrants continued observation.",
    ),
    EventCategory.INCOMPLETE_INFORMATION_ASSESSMENT: (
        "Limited reporting is available regarding {entity} near {location}.",
        "Only partial information could be gathered about {entity}.",
    ),
}

EVIDENCE_CONTENT_TEMPLATES: tuple[str, ...] = (
    "A single reporting source described activity involving {entity} near {location}.",
    "Sensor data associated with {location} recorded activity attributed to {entity}.",
    "A secondary source corroborated prior reporting regarding {entity} at {location}.",
    "Documentary material referenced {entity} in connection with {location}.",
)

CONTRADICTION_TEMPLATE = (
    "This item conflicts with evidence {other_id}: it places {entity} at {location}, "
    "whereas the other item reports {entity} elsewhere during the same window."
)

RISK_FACTOR_TEMPLATES: tuple[str, ...] = (
    "Reporting pattern consistent with {category_label} involving {entity}.",
    "Corroboration level for {entity} activity near {location} contributes to this assessment.",
    "Historical baseline deviation observed for {entity}.",
)

ASSESSMENT_NARRATIVE_TEMPLATE = (
    "Available synthetic reporting suggests a {signal_level}-signal pattern of {category_label} "
    "associated with {entity} in the vicinity of {location}, drawn from {evidence_count} item(s) "
    "of evidence. This is a decision-support assessment for human analyst review, not a "
    "determination of fact, and it recommends no autonomous response or engagement."
)

# Phase 5A evidence-corpus document content (ADR-0013, backend/synthetic_data/
# generators/evidence_corpus_generator.py). These templates are deliberately
# neutral fictional source material: they never mention "supporting
# evidence", "contradicting evidence", "ground truth", "expected answer", or
# any other stance/label wording. A document's evidentiary_stance is a
# separate, independently assigned metadata field -- never reflected in the
# content text itself -- and retrieval-evaluation ground truth is a wholly
# separate schema this generator's content never references.
EVIDENCE_DOCUMENT_CONTENT_TEMPLATES: dict[EvidenceDocumentType, tuple[str, ...]] = {
    EvidenceDocumentType.OBSERVATION_REPORT: (
        "Field observation regarding {entity} near {location}: reporting personnel noted "
        "conditions relevant to the {category_label} pattern under review.",
        "A duty officer's observation log entry describes conditions around {entity} at "
        "{location} relevant to the {category_label} pattern under review.",
    ),
    EvidenceDocumentType.STRUCTURED_EVENT_SUMMARY: (
        "Structured event summary: entity={entity}; location={location}; "
        "category={category_label}; scenario={scenario_title}.",
        "Tabulated summary of reporting associated with {entity} near {location}, filed "
        "under the {category_label} category for scenario {scenario_title}.",
    ),
    EvidenceDocumentType.SENSOR_SOURCE_SUMMARY: (
        "Sensor-derived summary covering {location}: telemetry associated with {entity} "
        "was logged in connection with the {category_label} pattern.",
        "Automated sensor collection near {location} recorded activity attributed to "
        "{entity}, relevant to the {category_label} pattern.",
    ),
    EvidenceDocumentType.HISTORICAL_SCENARIO_NOTE: (
        "Historical case note: prior reporting on {entity} near {location} is retained "
        "here for comparison against the {category_label} pattern.",
        "Analysts retained this historical note on {entity} at {location} as background "
        "for the {category_label} pattern under current review.",
    ),
    EvidenceDocumentType.CONTEXTUAL_NOTE: (
        "Contextual note: general background information about {location} and {entity} "
        "is provided to support analyst interpretation of the {category_label} pattern.",
        "This contextual note summarizes background conditions around {entity} and "
        "{location} relevant to the {category_label} pattern, without asserting a "
        "conclusion.",
    ),
}
