from sqlalchemy.orm import Session

from app.clock import Clock
from app.models import Organization, User
from app.repositories.auth import SessionTokenRepository
from app.repositories.invitations import InvitationRepository
from app.repositories.users import OrganizationRepository
from app.services.access import (
    accessible_organization,
    current_actor,
    require_global_admin,
    transaction,
)
from app.services.errors import Conflict


class OrganizationService:
    """Organization management, reserved to global administrators."""

    def __init__(self, session: Session, clock: Clock) -> None:
        self._session = session
        self._clock = clock
        self._organizations = OrganizationRepository(session)

    def create(self, actor_id: int, slug: str, name: str) -> Organization:
        with transaction(self._session):
            require_global_admin(current_actor(self._session, actor_id))
            if self._organizations.get_by_slug(slug) is not None:
                raise Conflict("Ya existe una organización con ese identificador.")
            organization = Organization(slug=slug, name=name)
            self._organizations.add(organization)
        return organization

    def list_all(self, actor_id: int) -> list[Organization]:
        with transaction(self._session):
            require_global_admin(current_actor(self._session, actor_id))
            return self._organizations.list_all()

    def get(self, actor_id: int, organization_id: int) -> Organization:
        with transaction(self._session):
            return self._global_only(current_actor(self._session, actor_id), organization_id)

    def deactivate(self, actor_id: int, organization_id: int) -> Organization:
        """Blocks every member and cancels their sessions and pending invitations."""
        with transaction(self._session):
            organization = self._global_only(
                current_actor(self._session, actor_id), organization_id
            )
            now = self._clock()
            organization.is_active = False
            tokens = SessionTokenRepository(self._session)
            for user_id in self._organizations.user_ids(organization.id):
                tokens.revoke_all_for_user(user_id, now)
            InvitationRepository(self._session).revoke_for_organization(organization.id, now)
        return organization

    def _global_only(self, actor: User, organization_id: int) -> Organization:
        # Passing no roles leaves the organization reachable by global administrators
        # only: members get 403 for their own organization and 404 for any other.
        return accessible_organization(self._session, actor, organization_id)
