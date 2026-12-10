from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.models import TicketPriority, TicketStatus
from app.schemas.auth import RequestModel
from app.schemas.organizations import UtcDatetime

MAX_PAGE_SIZE = 100
MAX_TAGS = 10
MAX_ID = 2**63 - 1


def _unix_newlines(value):
    return value.replace("\r\n", "\n") if isinstance(value, str) else value


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
Description = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=10_000,
        # Line breaks and tabs are the only control characters allowed.
        pattern=r"^[^\x00-\x08\x0b-\x1f\x7f]+$",
    ),
    BeforeValidator(_unix_newlines),
]
Category = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=1,
        max_length=50,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
Tag = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=30, pattern=r"^[\w-]+$"
    ),
]
Tags = Annotated[list[Tag], Field(max_length=MAX_TAGS), AfterValidator(_unique)]
# Strict: JSON bodies must send a number, not "5" or true.
BodyId = Annotated[int, Field(strict=True, ge=1, le=MAX_ID)]


class TicketContent(RequestModel):
    title: Title
    description: Description
    priority: TicketPriority = TicketPriority.MEDIUM
    category: Category
    tags: Tags = []


class TicketCreate(TicketContent):
    # Only global administrators need it; everyone else creates in their organization.
    organization_id: BodyId | None = None


class TicketUpdate(RequestModel):
    """Whitelist of editable attributes. Status and assignee have their own endpoints."""

    title: Title | None = None
    description: Description | None = None
    priority: TicketPriority | None = None
    category: Category | None = None
    tags: Tags | None = None

    @model_validator(mode="after")
    def _has_values(self) -> "TicketUpdate":
        if not self.model_fields_set:
            raise ValueError("send at least one field")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("fields cannot be null")
        return self


class StatusUpdate(RequestModel):
    status: TicketStatus


class AssigneeUpdate(RequestModel):
    assignee_id: BodyId | None  # required; null removes the assignment


class SortField(StrEnum):
    """Whitelist of columns the client may sort by."""

    ID = "id"
    ORGANIZATION_ID = "organization_id"
    TITLE = "title"
    DESCRIPTION = "description"
    PRIORITY = "priority"
    STATUS = "status"
    CATEGORY = "category"
    CREATOR_ID = "creator_id"
    ASSIGNEE_ID = "assignee_id"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"


class TicketFilters(RequestModel):
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    status: TicketStatus | None = None
    priority: TicketPriority | None = None
    category: Category | None = None
    tag: Tag | None = None
    assignee_id: Annotated[int, Field(ge=1, le=MAX_ID)] | None = None
    organization_id: Annotated[int, Field(ge=1, le=MAX_ID)] | None = None
    created_from: date | None = None
    created_to: date | None = None
    sort: SortField = SortField.CREATED_AT
    dir: Literal["asc", "desc"] = "desc"

    @model_validator(mode="after")
    def _dates_in_order(self) -> "TicketFilters":
        if self.created_from and self.created_to and self.created_from > self.created_to:
            raise ValueError("created_from cannot be after created_to")
        return self


class TicketQuery(TicketFilters):
    page: Annotated[int, Field(ge=1, le=1_000_000)] = 1
    page_size: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = 20


class TicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    title: str
    description: str
    priority: TicketPriority
    status: TicketStatus
    category: str
    tags: list[str] = Field(validation_alias="tag_names")
    creator_id: int
    assignee_id: int | None
    created_at: UtcDatetime
    updated_at: UtcDatetime


class TicketPage(BaseModel):
    items: list[TicketResponse]
    total: int
    page: int
    page_size: int
    pages: int


class StatusCounts(BaseModel):
    counts: dict[TicketStatus, int]
    total: int
