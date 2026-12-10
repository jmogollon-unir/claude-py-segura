from datetime import timedelta

from sqlalchemy.orm import Session

from app.clock import Clock
from app.config import Settings
from app.models import AuditAction, Invitation, NotificationKind, Role, User
from app.repositories.auth import RecoveryCodeRepository, SessionTokenRepository
from app.repositories.invitations import InvitationRepository
from app.repositories.users import OrganizationRepository, UserRepository
from app.security import tokens
from app.security.password_policy import password_problems
from app.security.passwords import PasswordService
from app.security.rate_limit import RateLimiter
from app.services.access import accessible_organization, current_actor, transaction
from app.services.audit import AuditRecorder
from app.services.email import EmailMessage
from app.services.errors import (
    Conflict,
    Forbidden,
    InvalidInvitation,
    TooManyAttempts,
    WeakPassword,
)
from app.services.notifications import Notifier
from app.services.users import ASSIGNABLE_ROLES

ACCEPT_PATH = "/app/invitations/accept"


class InvitationService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        passwords: PasswordService,
        limiter: RateLimiter,
        clock: Clock,
    ) -> None:
        self._session = session
        self._settings = settings
        self._passwords = passwords
        self._limiter = limiter
        self._clock = clock
        self._users = UserRepository(session)
        self._organizations = OrganizationRepository(session)
        self._invitations = InvitationRepository(session)
        self._audit = AuditRecorder(session, clock)
        self._notifier = Notifier(session, clock)

    def invite(
        self, actor_id: int, organization_id: int, email: str, role: Role
    ) -> tuple[Invitation, EmailMessage]:
        """Creates an invitation and returns the message to deliver.

        An address that belongs to another organization gets the same result for the
        inviter, so membership elsewhere is not disclosed; its owner receives a notice
        without a link.
        """
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            organization = accessible_organization(
                self._session, actor, organization_id, Role.ORG_ADMIN
            )
            if role not in ASSIGNABLE_ROLES:
                raise Forbidden
            if not organization.is_active:
                raise Conflict("La organización está desactivada.")
            existing = self._users.get_by_email(email)
            if existing is not None and existing.organization_id == organization.id:
                raise Conflict("Ese correo ya pertenece a la organización.")
            self._throttle(("invite", str(actor.id)), self._settings.invitations_max_per_user)

            now = self._clock()
            value = tokens.new_invitation_token()
            self._invitations.revoke_for_email(organization.id, email, now)
            invitation = Invitation(
                organization_id=organization.id,
                email=email,
                role=role,
                token_hash=tokens.hash_invitation_token(value),
                invited_by_id=actor.id,
                created_at=now,
                expires_at=now + timedelta(hours=self._settings.invitation_ttl_hours),
            )
            self._invitations.add(invitation)
            self._session.flush()
            self._audit.record(
                AuditAction.INVITATION_CREATED,
                actor_id=actor.id,
                organization_id=organization.id,
                target_type="invitation",
                target_id=invitation.id,
                changes={"email": email, "role": role},
            )
            if existing is not None:
                # Its e-mail is the one built below; here it only appears in the list.
                self._notifier.record(
                    existing.id,
                    NotificationKind.INVITATION,
                    "Has recibido una invitación a una organización. Revisa tu correo.",
                )
            message = self._message(email, organization.name, value, self._can_join(existing))
        return invitation, message

    def accept(self, value: str, name: str, password: str, ip: str) -> User:
        """Creates the account, or moves a self-registered one into the organization.

        Either way name and password are replaced by the ones sent with the token:
        whoever registered the address beforehand does not keep access to it.
        """
        self._throttle(("invitation-accept", ip), self._settings.login_max_attempts_per_ip)
        token_hash = tokens.hash_invitation_token(value)

        with transaction(self._session):
            email = self._pending(token_hash)[0].email
        problems = password_problems(
            password,
            min_length=self._settings.password_min_length,
            email=email,
            name=name,
        )
        if problems:
            raise WeakPassword(problems)
        password_hash = self._passwords.hash(password)

        with transaction(self._session):
            invitation, user = self._pending(token_hash)
            now = self._clock()
            if not self._invitations.consume(invitation.id, now):
                raise InvalidInvitation
            if user is None:
                user = User(email=invitation.email, created_at=now)
            else:
                SessionTokenRepository(self._session).revoke_all_for_user(user.id, now)
                RecoveryCodeRepository(self._session).invalidate_all(user.id, now)
            user.name = name
            user.password_hash = password_hash
            user.role = invitation.role
            user.organization_id = invitation.organization_id
            self._users.add(user)
            self._audit.record(
                AuditAction.INVITATION_ACCEPTED,
                actor_id=user.id,
                organization_id=user.organization_id,
                target_type="invitation",
                target_id=invitation.id,
                changes={"user_id": user.id, "role": user.role},
            )
        self._limiter.reset_prefix(("login-pair", user.email))
        self._limiter.reset_prefix(("login-email", user.email))
        return user

    def _pending(self, token_hash: str) -> tuple[Invitation, User | None]:
        invitation = self._invitations.get_by_hash(token_hash)
        if (
            invitation is None
            or invitation.used_at is not None
            or invitation.revoked_at is not None
            or invitation.expires_at <= self._clock()
            or not self._organizations.get(invitation.organization_id).is_active
        ):
            raise InvalidInvitation
        user = self._users.get_by_email(invitation.email)
        if not self._can_join(user):
            raise InvalidInvitation
        return invitation, user

    @staticmethod
    def _can_join(user: User | None) -> bool:
        return user is None or (
            user.is_active
            and user.organization_id is None
            and user.role is not Role.GLOBAL_ADMIN
        )

    def _message(
        self, email: str, organization: str, value: str, can_join: bool
    ) -> EmailMessage:
        subject = f"Invitación a {organization} en TicketFlow"
        if not can_join:
            return EmailMessage(
                to=email,
                subject=subject,
                body=(
                    f"{organization} ha intentado invitarte, pero tu cuenta no puede "
                    "unirse a otra organización."
                ),
            )
        # The token travels in the fragment, which browsers never send to servers,
        # so it stays out of access logs and Referer headers.
        link = f"{self._settings.public_base_url.rstrip('/')}{ACCEPT_PATH}#token={value}"
        hours = self._settings.invitation_ttl_hours
        return EmailMessage(
            to=email,
            subject=subject,
            body=f"Acepta tu invitación en {link} (caduca en {hours} horas).",
            link=link,
        )

    def _throttle(self, key: tuple[str, str], limit: int) -> None:
        retry_after = self._limiter.acquire([(key, limit)])
        if retry_after is not None:
            raise TooManyAttempts(retry_after)
