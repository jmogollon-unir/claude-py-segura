from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import AuditAction, NotificationKind
from app.schemas.auth import RequestModel
from app.schemas.organizations import UtcDatetime
from app.schemas.tickets import MAX_ID, MAX_PAGE_SIZE

Identifier = Annotated[int, Field(ge=1, le=MAX_ID)]


class PageQuery(RequestModel):
    page: Annotated[int, Field(ge=1, le=1_000_000)] = 1
    page_size: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = 20


class AuditQuery(PageQuery):
    action: AuditAction | None = None
    actor_id: Identifier | None = None
    organization_id: Identifier | None = None
    target_type: Literal["user", "ticket", "invitation", "organization", "export"] | None = None
    target_id: Identifier | None = None
    created_from: date | None = None
    created_to: date | None = None

    @model_validator(mode="after")
    def _dates_in_order(self) -> "AuditQuery":
        if self.created_from and self.created_to and self.created_from > self.created_to:
            raise ValueError("created_from cannot be after created_to")
        return self


class AuditEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UtcDatetime
    actor_id: int | None
    organization_id: int | None
    action: AuditAction
    target_type: str
    target_id: int | None
    changes: dict


class AuditPage(BaseModel):
    items: list[AuditEntryResponse]
    total: int
    page: int
    page_size: int
    pages: int


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: NotificationKind
    message: str
    ticket_id: int | None
    created_at: UtcDatetime


class NotificationPage(BaseModel):
    items: list[NotificationResponse]
    total: int
    page: int
    page_size: int
    pages: int
