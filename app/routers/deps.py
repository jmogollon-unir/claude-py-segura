from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.models import TokenKind
from app.services.auth import AuthContext, AuthService
from app.services.errors import NotAuthenticated

bearer_scheme = HTTPBearer(auto_error=False)


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def get_auth_service(
    request: Request, session: Annotated[Session, Depends(get_session)]
) -> AuthService:
    state = request.app.state
    return AuthService(session, state.settings, state.passwords, state.limiter, state.clock)


def get_client_ip(request: Request) -> str:
    """Peer address. X-Forwarded-For is not trusted here; see the README for proxies."""
    return request.client.host if request.client else "unknown"


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
ClientIp = Annotated[str, Depends(get_client_ip)]


def get_api_auth(
    service: AuthServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> AuthContext:
    """The API accepts bearer tokens only, never cookies, so it is not exposed to CSRF."""
    if credentials is None:
        raise NotAuthenticated
    return service.authenticate(credentials.credentials, TokenKind.API)


ApiAuth = Annotated[AuthContext, Depends(get_api_auth)]
