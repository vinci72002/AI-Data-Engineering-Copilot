from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


class Status(str, Enum):
    draft = "DRAFT"
    active = "ACTIVE"
    archived = "ARCHIVED"


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Description = Annotated[str, StringConstraints(max_length=10000)]


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    description: Description = ""
    status: Status = Status.draft


class ProjectCreateRequest(ProjectCreate):
    ai_budget: Decimal | None = Field(default=None, ge=0)


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: Description | None = None
    status: Status | None = None

    @model_validator(mode="after")
    def require_values(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Provide at least one field with a non-null value")
        return self


def utc_timestamp(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    # SQLite stores timestamps without a timezone.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class ProjectRead(ProjectCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None

    _normalize_timestamps = field_validator("created_at", "updated_at", "deleted_at")(utc_timestamp)


class RevisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    operation: str
    snapshot: ProjectRead
    created_at: datetime

    _normalize_timestamp = field_validator("created_at")(utc_timestamp)
