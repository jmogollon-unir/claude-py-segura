"""Cookies, CSRF and rendering helpers shared by the panel routers."""

from pathlib import Path
from typing import Annotated

from fastapi import Form, Request, status
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from app.models import Role, TokenKind
from app.security import csrf
from app.services.auth import AuthContext, AuthService
from app.services.errors import (
    InvalidCredentials,
    InvalidInvitation,
    InvalidRecoveryCode,
    NotAuthenticated,
    ServiceError,
    TooManyAttempts,
    WeakPassword,
)

SESSION_COOKIE = "__Host-tf_session"
CSRF_COOKIE = "__Host-tf_csrf"

NOTICES = {
    "registered": (
        "Solicitud recibida. Si el correo no estaba registrado, la cuenta ya está "
        "disponible: inicia sesión."
    ),
    "recovery-sent": "Si existe una cuenta con ese correo, hemos enviado un código.",
    "password-updated": "Contraseña actualizada. Ya puedes iniciar sesión.",
    "signed-out": "Has cerrado la sesión.",
    "invited": "Invitación enviada.",
    "invitation-accepted": "Invitación aceptada. Ya puedes iniciar sesión.",
    "ticket-created": "Ticket creado.",
    "ticket-saved": "Cambios guardados.",
}
ROLE_LABELS = {
    Role.GLOBAL_ADMIN: "Administrador global",
    Role.ORG_ADMIN: "Administrador de organización",
    Role.AGENT: "Agente de soporte",
    Role.CLIENT: "Cliente",
}
FIELD_ERRORS = {
    "email": "Introduce un correo válido.",
    "name": "Introduce un nombre de entre 1 y 100 caracteres.",
    "password": "Introduce una contraseña de 128 caracteres como máximo.",
    "new_password": "Introduce una contraseña de 128 caracteres como máximo.",
    "code": "Introduce el código recibido.",
    "token": "Introduce el código de la invitación.",
    "role": "Selecciona un rol válido.",
}
ERROR_STATUS = {
    InvalidCredentials: status.HTTP_401_UNAUTHORIZED,
    InvalidInvitation: status.HTTP_400_BAD_REQUEST,
    InvalidRecoveryCode: status.HTTP_400_BAD_REQUEST,
    TooManyAttempts: status.HTTP_429_TOO_MANY_REQUESTS,
    WeakPassword: status.HTTP_422_UNPROCESSABLE_CONTENT,
}

templates = Jinja2Templates(directory=Path(__file__).resolve().parents[2] / "templates")
templates.env.globals["role_labels"] = ROLE_LABELS

FormField = Annotated[str, Form()]


def secret_key(request: Request) -> str:
    return request.app.state.settings.secret_key.get_secret_value()


def set_cookie(response, name: str, value: str, same_site: str, max_age: int | None = None):
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=True,
        samesite=same_site,
    )


def render_form(
    request: Request,
    template: str,
    *,
    status_code: int = status.HTTP_200_OK,
    errors: list[str] | None = None,
    values: dict[str, str] | None = None,
    notice: str = "",
):
    """Renders an anonymous form, issuing the CSRF cookie when needed."""
    token = request.cookies.get(CSRF_COOKIE, "")
    if not csrf.is_signed_anonymous_token(secret_key(request), token):
        token = csrf.new_anonymous_token(secret_key(request))
    response = templates.TemplateResponse(
        request,
        template,
        {
            "csrf_token": token,
            "errors": errors or [],
            "values": values or {},
            "notice": NOTICES.get(notice, ""),
        },
        status_code=status_code,
    )
    set_cookie(response, CSRF_COOKIE, token, "strict")
    return response


def error_messages(error: ServiceError) -> list[str]:
    problems = error.problems if isinstance(error, WeakPassword) else []
    return [error.message, *problems]


def validation_messages(error: ValidationError) -> list[str]:
    fields = dict.fromkeys(str(item["loc"][0]) for item in error.errors())
    return [FIELD_ERRORS[name] for name in fields]


def render_service_error(request: Request, template: str, error: ServiceError, values):
    response = render_form(
        request,
        template,
        status_code=ERROR_STATUS[type(error)],
        errors=error_messages(error),
        values=values,
    )
    if isinstance(error, TooManyAttempts):
        response.headers["Retry-After"] = str(error.retry_after)
    return response


def render_invalid(request: Request, template: str, error: ValidationError, values):
    return render_form(
        request,
        template,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        errors=validation_messages(error),
        values=values,
    )


def csrf_rejected(request: Request, template: str):
    return render_form(
        request,
        template,
        status_code=status.HTTP_403_FORBIDDEN,
        errors=["El formulario ha caducado. Vuelve a enviarlo."],
    )


def anonymous_csrf_ok(request: Request, submitted: str) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    return csrf.anonymous_token_matches(secret_key(request), cookie, submitted)


def session_csrf(request: Request) -> str:
    return csrf.session_csrf_token(secret_key(request), request.cookies[SESSION_COOKIE])


def session_csrf_ok(request: Request, submitted: str) -> bool:
    return csrf.session_token_matches(
        secret_key(request), request.cookies[SESSION_COOKIE], submitted
    )


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)


def current_session(request: Request, service: AuthService) -> AuthContext | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    try:
        return service.authenticate(token, TokenKind.WEB)
    except NotAuthenticated:
        return None
