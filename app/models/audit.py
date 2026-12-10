from datetime import datetime
from enum import StrEnum

from sqlalchemy import DDL, JSON, Enum, String, event
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AuditAction(StrEnum):
    LOGIN = "auth.login"
    LOGIN_FAILED = "auth.login_failed"
    LOGOUT = "auth.logout"
    REGISTERED = "auth.registered"
    PASSWORD_RESET = "auth.password_reset"
    PROFILE_UPDATED = "user.profile_updated"
    ROLE_CHANGED = "user.role_changed"
    USER_DEACTIVATED = "user.deactivated"
    USER_REACTIVATED = "user.reactivated"
    INVITATION_CREATED = "invitation.created"
    INVITATION_ACCEPTED = "invitation.accepted"
    ORGANIZATION_CREATED = "organization.created"
    ORGANIZATION_DEACTIVATED = "organization.deactivated"
    TICKET_CREATED = "ticket.created"
    TICKET_UPDATED = "ticket.updated"
    TICKET_STATUS_CHANGED = "ticket.status_changed"
    TICKET_ASSIGNED = "ticket.assigned"
    TICKET_DELETED = "ticket.deleted"
    TICKETS_EXPORTED = "export.tickets"
    REPORT_EXPORTED = "export.report"


class AuditEntry(Base):
    """Append-only. Identifiers are not foreign keys: entries outlive what they describe."""

    __tablename__ = "audit_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(index=True)
    actor_id: Mapped[int | None] = mapped_column(index=True)
    organization_id: Mapped[int | None] = mapped_column(index=True)
    action: Mapped[AuditAction] = mapped_column(
        Enum(AuditAction, native_enum=False, length=40)
    )
    target_type: Mapped[str] = mapped_column(String(30))
    target_id: Mapped[int | None]
    changes: Mapped[dict] = mapped_column(JSON)


# The database itself refuses to rewrite history.
for _operation in ("UPDATE", "DELETE"):
    event.listen(
        AuditEntry.__table__,
        "after_create",
        DDL(
            f"CREATE TRIGGER audit_no_{_operation.lower()} BEFORE {_operation} "
            "ON audit_entries BEGIN "
            "SELECT RAISE(ABORT, 'audit entries are append-only'); END"
        ),
    )
