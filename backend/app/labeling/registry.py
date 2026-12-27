"""Lookup of known ``LabelDefinition`` versions.

Mirrors ``app.features.registry``'s flat, explicit dict-lookup pattern:
every known label-definition version is registered here by hand.
"""

from app.labeling.label_set import DEFAULT_LABEL_DEFINITION, LabelDefinition

_KNOWN_LABEL_DEFINITIONS: dict[str, LabelDefinition] = {
    DEFAULT_LABEL_DEFINITION.version: DEFAULT_LABEL_DEFINITION,
}


class UnknownLabelDefinitionVersionError(Exception):
    """Raised when a requested label-definition version has no registered definition."""


def resolve_label_definition(version: str) -> LabelDefinition:
    try:
        return _KNOWN_LABEL_DEFINITIONS[version]
    except KeyError:
        raise UnknownLabelDefinitionVersionError(version) from None
