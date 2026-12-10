from pydantic_core import to_jsonable_python
from sqlalchemy.orm import Session

from app.clock import Clock
from app.models import AuditAction, AuditEntry, Role
from app.repositories.audit import AuditRepository
from app.repositories.users import UserRepository
from app.schemas.audit import AuditQuery
from app.services.access import current_actor, transaction
from app.services.errors import Forbidden

_MAX_TEXT = 500


def _shorten(value):
    if isinstance(value, str):
        return value if len(value) <= _MAX_TEXT else value[:_MAX_TEXT] + "…"
    if isinstance(value, dict):
        return {key: _shorten(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_shorten(item) for item in value]
    return value


class AuditRecorder:
    """Adds entries to the caller's transaction: the change and its trace commit together."""

    def __init__(self, session: Session, clock: Clock) -> None:
        self._repository = AuditRepository(session)
        self._clock = clock

    def record(
        self,
        action: AuditAction,
        *,
        actor_id: int | None,
        organization_id: int | None,
        target_type: str,
        target_id: int | None = None,
        changes: dict | None = None,
    ) -> None:
        self._repository.add(
            AuditEntry(
                created_at=self._clock(),
                actor_id=actor_id,
                organization_id=organization_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                changes=_shorten(to_jsonable_python(changes or {})),
            )
        )


class AuditService:
    """Read access for administrators. There is no way to change or remove entries."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._entries = AuditRepository(session)
        self._users = UserRepository(session)

    def search(
        self, actor_id: int, query: AuditQuery
    ) -> tuple[list[AuditEntry], int, dict[int, str]]:
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            only_organization = None
            if actor.role is not Role.GLOBAL_ADMIN:
                if actor.role is not Role.ORG_ADMIN or actor.organization_id is None:
                    raise Forbidden
                only_organization = actor.organization_id
            entries, total = self._entries.search(query, only_organization)
            names = self._users.names_by_id({e.actor_id for e in entries} - {None})
        return entries, total, names
