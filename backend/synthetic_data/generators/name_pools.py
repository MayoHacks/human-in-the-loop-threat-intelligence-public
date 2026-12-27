"""Fictional name pools for the synthetic-data generator.

Every entry here is invented. None is intended to resemble, and none
should be edited to resemble, any real country, government, military
unit, organization, installation, or system. This file -- along with
`text_templates.py` -- is the primary control against real-entity
leakage in generated scenarios (the SafeText validator only catches
PII-shaped patterns like emails and phone numbers, not "this name
matches a real place"). Review changes here for real-world resemblance
before merging.
"""

from app.schemas.enums import EntityType

PERSON_DESIGNATORS: tuple[str, ...] = (
    "Duty Officer Designate Echo-7",
    "Contracted Logistics Coordinator Vale-12",
    "Site Security Lead Rennick-3",
    "Unidentified Local Contact Solari-9",
    "Facility Liaison Threnody-4",
    "Watch Officer Kestrel-2",
)

ORGANIZATION_NAMES: tuple[str, ...] = (
    "Meridian Logistics Corp",
    "Aegis Freight Cooperative",
    "Northgate Maritime Consortium",
    "Valdoria Civil Transit Authority",
    "Kestrel Hollow Trading Company",
    "Solari Regional Utilities Board",
)

MILITARY_STYLE_UNIT_NAMES: tuple[str, ...] = (
    "Task Force Amber Wolf",
    "3rd Meridian Response Wing",
    "Kestrel Forward Element",
    "Opposition Grouping Vex",
    "Unaffiliated Irregular Cadre Rook",
    "Northern Arvenne Reserve Company",
)

TASK_FORCE_NAMES: tuple[str, ...] = (
    "Joint Task Force Solari",
    "Combined Element Threnody",
    "Task Force Northgate Shield",
    "Task Force Valdoria Watch",
)

INSTALLATION_NAMES: tuple[str, ...] = (
    "Solari Forward Operating Base",
    "Northgate Logistics Depot",
    "Port Vantage Communications Relay Station",
    "Kestrel Hollow Supply Depot",
    "Threnody Regional Coordination Center",
    "Rennick Border Checkpoint Station",
)

LOGISTICS_NODE_NAMES: tuple[str, ...] = (
    "Convoy Route 7 Waypoint",
    "Rail Junction Kestrel-East",
    "Solari Freight Marshalling Yard",
    "Northgate Transfer Terminal",
)

INFRASTRUCTURE_ASSET_NAMES: tuple[str, ...] = (
    "Valdoria Power Distribution Node",
    "Solari Water Treatment Facility",
    "Northgate Bridge Crossing Point Delta",
    "Kestrel Hollow Fuel Storage Site",
)

DIGITAL_ASSET_NAMES: tuple[str, ...] = (
    "Meridian Tactical Communications Network",
    "Fictional SCADA Node Delta-9",
    "Solari Regional Data Exchange",
    "Northgate Sensor Fusion Grid",
)

OPERATIONAL_AREA_NAMES: tuple[str, ...] = (
    "Valdoria Corridor",
    "The Kestrel Strait",
    "Northern Arvenne Basin",
    "Threnody Border Zone",
    "Solari Coastal Approach",
    "Rennick Highland Sector",
)

NAME_POOLS: dict[EntityType, tuple[str, ...]] = {
    EntityType.PERSON: PERSON_DESIGNATORS,
    EntityType.ORGANIZATION: ORGANIZATION_NAMES,
    EntityType.MILITARY_STYLE_UNIT: MILITARY_STYLE_UNIT_NAMES,
    EntityType.INSTALLATION: INSTALLATION_NAMES,
    EntityType.TASK_FORCE: TASK_FORCE_NAMES,
    EntityType.INFRASTRUCTURE_ASSET: INFRASTRUCTURE_ASSET_NAMES,
    EntityType.DIGITAL_ASSET: DIGITAL_ASSET_NAMES,
    EntityType.LOGISTICS_NODE: LOGISTICS_NODE_NAMES,
    EntityType.OPERATIONAL_AREA: OPERATIONAL_AREA_NAMES,
}
