from math import ceil
from typing import Annotated

from fastapi import APIRouter, Query

from app.routers.deps import ApiAuth, AuditServiceDep, NotificationServiceDep
from app.schemas.audit import (
    AuditEntryResponse,
    AuditPage,
    AuditQuery,
    NotificationPage,
    NotificationResponse,
    PageQuery,
)

router = APIRouter(prefix="/api/v1")


# Read-only on purpose: no route creates, changes or removes audit entries.
@router.get("/audit", response_model=AuditPage, tags=["audit"])
def list_audit(
    query: Annotated[AuditQuery, Query()], auth: ApiAuth, service: AuditServiceDep
):
    entries, total, _ = service.search(auth.user.id, query)
    return AuditPage(
        items=[AuditEntryResponse.model_validate(entry) for entry in entries],
        total=total,
        page=query.page,
        page_size=query.page_size,
        pages=ceil(total / query.page_size),
    )


@router.get("/notifications", response_model=NotificationPage, tags=["notifications"])
def list_notifications(
    query: Annotated[PageQuery, Query()], auth: ApiAuth, service: NotificationServiceDep
):
    items, total = service.mine(auth.user.id, query.page, query.page_size)
    return NotificationPage(
        items=[NotificationResponse.model_validate(item) for item in items],
        total=total,
        page=query.page,
        page_size=query.page_size,
        pages=ceil(total / query.page_size),
    )
