from sqlalchemy.orm import Session

from app.clock import Clock
from app.models import Organization, Role, User
from app.repositories.auth import RecoveryCodeRepository, SessionTokenRepository
from app.repositories.invitations import InvitationRepository
from app.repositories.tickets import TicketRepository
from app.repositories.users import UserRepository
from app.services.access import accessible_organization, current_actor, transaction
from app.services.errors import Forbidden, NotFound

# Roles that can be held or granted inside an organization. The global administrator
# role is never assignable: it only exists through the fixtures.
ASSIGNABLE_ROLES = (Role.ORG_ADMIN, Role.AGENT, Role.CLIENT)

# The only attributes users may change on their own profile.
PROFILE_FIELDS = ("name",)


class UserService:
    def __init__(self, session: Session, clock: Clock) -> None:
        self._session = session
        self._clock = clock
        self._users = UserRepository(session)

    def organization_members(
        self, actor_id: int, organization_id: int
    ) -> tuple[Organization, list[User]]:
        with transaction(self._session):
            organization = self._administered(actor_id, organization_id)[1]
            return organization, self._users.list_by_organization(organization.id)

    def change_role(
        self, actor_id: int, organization_id: int, user_id: int, role: Role
    ) -> User:
        with transaction(self._session):
            user = self._manageable_member(actor_id, organization_id, user_id)
            if role not in ASSIGNABLE_ROLES:
                raise Forbidden
            if user.role is Role.ORG_ADMIN and role is not Role.ORG_ADMIN:
                InvitationRepository(self._session).revoke_by_inviter(user.id, self._clock())
            if user.role is Role.AGENT and role is not Role.AGENT:
                TicketRepository(self._session).unassign_pending(user.id, self._clock())
            user.role = role
        return user

    def deactivate(self, actor_id: int, organization_id: int, user_id: int) -> User:
        with transaction(self._session):
            user = self._manageable_member(actor_id, organization_id, user_id)
            now = self._clock()
            user.is_active = False
            SessionTokenRepository(self._session).revoke_all_for_user(user.id, now)
            RecoveryCodeRepository(self._session).invalidate_all(user.id, now)
            TicketRepository(self._session).unassign_pending(user.id, now)
            InvitationRepository(self._session).revoke_by_inviter(user.id, now)
        return user

    def reactivate(self, actor_id: int, organization_id: int, user_id: int) -> User:
        with transaction(self._session):
            user = self._manageable_member(actor_id, organization_id, user_id)
            user.is_active = True
        return user

    def update_profile(self, actor_id: int, changes: dict[str, str]) -> User:
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            for field in PROFILE_FIELDS:
                if field in changes:
                    setattr(actor, field, changes[field])
        return actor

    def _administered(self, actor_id: int, organization_id: int) -> tuple[User, Organization]:
        actor = current_actor(self._session, actor_id)
        organization = accessible_organization(
            self._session, actor, organization_id, Role.ORG_ADMIN
        )
        return actor, organization

    def _manageable_member(self, actor_id: int, organization_id: int, user_id: int) -> User:
        actor, organization = self._administered(actor_id, organization_id)
        user = self._users.get_in_organization(user_id, organization.id)
        if user is None:
            raise NotFound
        if user.id == actor.id:
            # Also guarantees an administrator cannot leave their organization without one.
            raise Forbidden
        return user
