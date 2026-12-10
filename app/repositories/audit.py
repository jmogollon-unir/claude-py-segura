"""Audit and notification queries. The audit log only offers insert and read."""

from datetime import datetime, time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditEntry, Notification
from app.schemas.audit import AuditQuery


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, entry: AuditEntry) -> None:
        self._session.add(entry)

    def search(
        self, query: AuditQuery, only_organization: int | None
    ) -> tuple[list[AuditEntry], int]:
        conditions = []
        if only_organization is not None:
            conditions.append(AuditEntry.organization_id == only_organization)
        for column, value in (
            (AuditEntry.action, query.action),
            (AuditEntry.actor_id, query.actor_id),
            (AuditEntry.organization_id, query.organization_id),
            (AuditEntry.target_type, query.target_type),
            (AuditEntry.target_id, query.target_id),
        ):
            if value is not None:
                conditions.append(column == value)
        if query.created_from:
            start = datetime.combine(query.created_from, time.min)
            conditions.append(AuditEntry.created_at >= start)
        if query.created_to:
            end = datetime.combine(query.created_to, time.max)
            conditions.append(AuditEntry.created_at <= end)

        total = self._session.scalar(
            select(func.count()).select_from(AuditEntry).where(*conditions)
        )
        entries = self._session.scalars(
            select(AuditEntry)
            .where(*conditions)
            .order_by(AuditEntry.id.desc())
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        )
        return list(entries), total


class NotificationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, notification: Notification) -> None:
        self._session.add(notification)

    def page_for_user(
        self, user_id: int, page: int, page_size: int
    ) -> tuple[list[Notification], int]:
        mine = Notification.user_id == user_id
        total = self._session.scalar(
            select(func.count()).select_from(Notification).where(mine)
        )
        items = self._session.scalars(
            select(Notification)
            .where(mine)
            .order_by(Notification.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(items), total
