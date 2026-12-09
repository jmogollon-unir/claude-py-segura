"""Server-side authorization rules shared by every organization use case."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.models import Organization, Role, User
from app.repositories.users import OrganizationRepository, UserRepository
from app.services.errors import Forbidden, NotAuthenticated, NotFound


@contextmanager
def transaction(session: Session) -> Iterator[None]:
    """Commits on success and rolls back on any error, releasing the connection."""
    try:
        yield
        session.commit()
    except BaseException:
        session.rollback()
        raise


def current_actor(session: Session, actor_id: int) -> User:
    """Reads the actor again inside the transaction that will act on their behalf,
    so a role change or deactivation made meanwhile is honoured."""
    actor = UserRepository(session).get_fresh(actor_id)
    if actor is None or not actor.can_sign_in:
        raise NotAuthenticated
    return actor


def require_global_admin(actor: User) -> None:
    if actor.role is not Role.GLOBAL_ADMIN:
        raise Forbidden


def accessible_organization(
    session: Session, actor: User, organization_id: int, *roles: Role
) -> Organization:
    """Returns the organization if the actor may act on it with one of these roles.

    The tenant check comes first: another organization is indistinguishable from a
    missing one (404). Global administrators pass both checks.
    """
    is_global = actor.role is Role.GLOBAL_ADMIN
    if not is_global and actor.organization_id != organization_id:
        raise NotFound
    organization = OrganizationRepository(session).get(organization_id)
    if organization is None:
        raise NotFound
    if not is_global and actor.role not in roles:
        raise Forbidden
    return organization
