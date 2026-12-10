from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.models import TokenKind
from app.services.audit import AuditService
from app.services.auth import AuthContext, AuthService
from app.services.errors import NotAuthenticated
from app.services.exports import ExportService
from app.services.invitations import InvitationService
from app.services.notifications import NotificationService
from app.services.organizations import OrganizationService
from app.services.tickets import TicketService
from app.services.users import UserService

bearer_scheme = HTTPBearer(auto_error=False)


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def get_auth_service(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> AuthService:
    state = request.app.state
    return AuthService(session, state.settings, state.passwords, state.limiter, state.clock)


def get_organization_service(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> OrganizationService:
    return OrganizationService(session, request.app.state.clock)


def get_user_service(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> UserService:
    return UserService(session, request.app.state.clock)


def get_invitation_service(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> InvitationService:
    state = request.app.state
    return InvitationService(
        session, state.settings, state.passwords, state.limiter, state.clock
    )


def get_ticket_service(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> TicketService:
    state = request.app.state
    return TicketService(session, state.clock, state.email_sender)


def get_audit_service(session: Annotated[Session, Depends(get_session)]) -> AuditService:
    return AuditService(session)


def get_notification_service(
    session: Annotated[Session, Depends(get_session)],
) -> NotificationService:
    return NotificationService(session)


def get_export_service(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> ExportService:
    state = request.app.state
    return ExportService(session, state.settings, state.clock)


def get_client_ip(request: Request) -> str:
    """Peer address. X-Forwarded-For is not trusted here; see the README for proxies."""
    return request.client.host if request.client else "unknown"


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
OrganizationServiceDep = Annotated[OrganizationService, Depends(get_organization_service)]
UserServiceDep = Annotated[UserService, Depends(get_user_service)]
InvitationServiceDep = Annotated[InvitationService, Depends(get_invitation_service)]
TicketServiceDep = Annotated[TicketService, Depends(get_ticket_service)]
ExportServiceDep = Annotated[ExportService, Depends(get_export_service)]
AuditServiceDep = Annotated[AuditService, Depends(get_audit_service)]
NotificationServiceDep = Annotated[NotificationService, Depends(get_notification_service)]
# Bounded to SQLite's integer range, so absurd ids are rejected instead of overflowing.
ObjectId = Annotated[int, Path(ge=1, le=2**63 - 1)]
ClientIp = Annotated[str, Depends(get_client_ip)]


def get_api_auth(
    request: Request,
    service: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> AuthContext:
    """The API accepts bearer tokens only, never cookies, so it is not exposed to CSRF."""
    if credentials is None:
        raise NotAuthenticated
    auth = service.authenticate(credentials.credentials, TokenKind.API)
    request.state.user_id = auth.user.id  # for the request log
    return auth


ApiAuth = Annotated[AuthContext, Depends(get_api_auth)]
