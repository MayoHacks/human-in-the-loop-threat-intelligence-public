from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import AffiliationStance, EntityType
from app.schemas.provenance import Provenance
from app.schemas.validators import SafeText


class SyntheticEntity(BaseModel):
    """A fictional actor, organization, installation, or asset referenced
    by observed events and evidence. Never represents a real person,
    organization, or military unit."""

    model_config = ConfigDict(frozen=True)

    entity_id: UUID = Field(default_factory=uuid4)
    entity_type: EntityType
    affiliation: AffiliationStance
    display_name: SafeText
    description: SafeText | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    is_synthetic: Literal[True] = True
    provenance: Provenance
