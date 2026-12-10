from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.clock import Clock, utc_now
from app.config import Settings
from app.database import create_db_engine, create_session_factory
from app.models import Base
from app.routers.api import auth as api_auth
from app.routers.api import exports as api_exports
from app.routers.api import organizations as api_organizations
from app.routers.api import tickets as api_tickets
from app.routers.web import auth as web_auth
from app.routers.web import exports as web_exports
from app.routers.web import tickets as web_tickets
from app.routers.web import users as web_users
from app.security.passwords import PasswordService
from app.security.rate_limit import RateLimiter
from app.seed import load_fixtures
from app.services.email import EmailSender, InMemoryEmailSender
from app.services.errors import (
    Conflict,
    ExportTooLarge,
    Forbidden,
    InvalidCredentials,
    InvalidData,
    InvalidInvitation,
    InvalidRecoveryCode,
    NotAuthenticated,
    NotFound,
    ServiceError,
    TooManyAttempts,
    WeakPassword,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
API_ERROR_STATUS = {
    InvalidCredentials: status.HTTP_401_UNAUTHORIZED,
    NotAuthenticated: status.HTTP_401_UNAUTHORIZED,
    InvalidRecoveryCode: status.HTTP_400_BAD_REQUEST,
    InvalidInvitation: status.HTTP_400_BAD_REQUEST,
    InvalidData: status.HTTP_422_UNPROCESSABLE_CONTENT,
    ExportTooLarge: status.HTTP_422_UNPROCESSABLE_CONTENT,
    Forbidden: status.HTTP_403_FORBIDDEN,
    NotFound: status.HTTP_404_NOT_FOUND,
    Conflict: status.HTTP_409_CONFLICT,
    TooManyAttempts: status.HTTP_429_TOO_MANY_REQUESTS,
    WeakPassword: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


async def _service_error(_request: Request, error: ServiceError) -> JSONResponse:
    content: dict = {"detail": error.message}
    headers: dict[str, str] = {}
    if isinstance(error, WeakPassword):
        content["problems"] = error.problems
    if isinstance(error, TooManyAttempts):
        headers["Retry-After"] = str(error.retry_after)
    if isinstance(error, NotAuthenticated):
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(content, status_code=API_ERROR_STATUS[type(error)], headers=headers)


async def _validation_error(_request: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's default response echoes the received values, passwords included."""
    detail = [
        {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
        for item in error.errors()
    ]
    return JSONResponse({"detail": detail}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)


def create_app(
    settings: Settings | None = None,
    email_sender: EmailSender | None = None,
    clock: Clock = utc_now,
) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_db_engine()
        try:
            Base.metadata.create_all(engine)
            app.state.session_factory = create_session_factory(engine)
            with app.state.session_factory() as session:
                load_fixtures(session, settings, app.state.passwords, clock)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="TicketFlow", lifespan=lifespan)
    app.state.settings = settings
    app.state.clock = clock
    app.state.email_sender = email_sender or InMemoryEmailSender()
    app.state.passwords = PasswordService()
    app.state.limiter = RateLimiter(
        clock, timedelta(minutes=settings.rate_limit_window_minutes)
    )

    app.add_exception_handler(ServiceError, _service_error)
    app.add_exception_handler(RequestValidationError, _validation_error)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if path.startswith("/api/") or (
            path.startswith("/app") and not path.startswith("/app/static")
        ):
            response.headers["Cache-Control"] = "no-store"
        if path.startswith("/app"):
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; frame-ancestors 'none'; form-action 'self'; "
                "base-uri 'none'"
            )
        return response

    app.mount("/app/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(api_auth.router)
    app.include_router(api_organizations.router)
    app.include_router(api_tickets.router)
    app.include_router(api_exports.router)
    app.include_router(web_auth.router)
    app.include_router(web_users.router)
    app.include_router(web_tickets.router)
    app.include_router(web_exports.router)
    return app
