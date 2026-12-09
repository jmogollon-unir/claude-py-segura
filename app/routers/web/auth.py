from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Form, Request, status
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from app.models import TokenKind
from app.routers.deps import AuthServiceDep, ClientIp
from app.schemas.auth import (
    LoginRequest,
    RecoveryConfirmRequest,
    RecoveryRequest,
    RegisterRequest,
)
from app.security import csrf
from app.services.auth import AuthContext, AuthService
from app.services.errors import (
    InvalidCredentials,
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
}
FIELD_ERRORS = {
    "email": "Introduce un correo válido.",
    "name": "Introduce un nombre de entre 1 y 100 caracteres.",
    "password": "Introduce una contraseña de 128 caracteres como máximo.",
    "new_password": "Introduce una contraseña de 128 caracteres como máximo.",
    "code": "Introduce el código recibido.",
}
ERROR_STATUS = {
    InvalidCredentials: status.HTTP_401_UNAUTHORIZED,
    InvalidRecoveryCode: status.HTTP_400_BAD_REQUEST,
    TooManyAttempts: status.HTTP_429_TOO_MANY_REQUESTS,
    WeakPassword: status.HTTP_422_UNPROCESSABLE_CONTENT,
}

router = APIRouter(prefix="/app", include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[2] / "templates")

FormField = Annotated[str, Form()]


def _secret(request: Request) -> str:
    return request.app.state.settings.secret_key.get_secret_value()


def _set_cookie(response, name: str, value: str, same_site: str, max_age: int | None = None):
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=True,
        samesite=same_site,
    )


def _render_form(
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
    if not csrf.is_signed_anonymous_token(_secret(request), token):
        token = csrf.new_anonymous_token(_secret(request))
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
    _set_cookie(response, CSRF_COOKIE, token, "strict")
    return response


def _render_service_error(request: Request, template: str, error: ServiceError, values):
    errors = [error.message]
    if isinstance(error, WeakPassword):
        errors += error.problems
    response = _render_form(
        request,
        template,
        status_code=ERROR_STATUS[type(error)],
        errors=errors,
        values=values,
    )
    if isinstance(error, TooManyAttempts):
        response.headers["Retry-After"] = str(error.retry_after)
    return response


def _render_invalid(request: Request, template: str, error: ValidationError, values):
    fields = dict.fromkeys(str(item["loc"][0]) for item in error.errors())
    return _render_form(
        request,
        template,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        errors=[FIELD_ERRORS[name] for name in fields],
        values=values,
    )


def _csrf_rejected(request: Request, template: str):
    return _render_form(
        request,
        template,
        status_code=status.HTTP_403_FORBIDDEN,
        errors=["El formulario ha caducado. Vuelve a enviarlo."],
    )


def _csrf_ok(request: Request, submitted: str) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    return csrf.anonymous_token_matches(_secret(request), cookie, submitted)


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)


def _current_session(request: Request, service: AuthService) -> AuthContext | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    try:
        return service.authenticate(token, TokenKind.WEB)
    except NotAuthenticated:
        return None


@router.get("")
def home(request: Request, service: AuthServiceDep):
    auth = _current_session(request, service)
    if auth is None:
        return _redirect("/app/login")
    token = csrf.session_csrf_token(_secret(request), request.cookies[SESSION_COOKIE])
    return templates.TemplateResponse(
        request, "home.html", {"user": auth.user, "csrf_token": token}
    )


@router.get("/register")
def register_page(request: Request):
    return _render_form(request, "register.html")


@router.post("/register")
def register_submit(
    request: Request,
    background: BackgroundTasks,
    service: AuthServiceDep,
    ip: ClientIp,
    csrf_token: FormField = "",
    email: FormField = "",
    name: FormField = "",
    password: FormField = "",
):
    if not _csrf_ok(request, csrf_token):
        return _csrf_rejected(request, "register.html")
    values = {"email": email, "name": name}
    try:
        form = RegisterRequest(email=email, name=name, password=password)
        message = service.register(
            form.email, form.name, form.password.get_secret_value(), ip
        )
    except ValidationError as error:
        return _render_invalid(request, "register.html", error, values)
    except ServiceError as error:
        return _render_service_error(request, "register.html", error, values)
    background.add_task(request.app.state.email_sender.send, message)
    return _redirect("/app/login?notice=registered")


@router.get("/login")
def login_page(request: Request, notice: str = ""):
    return _render_form(request, "login.html", notice=notice)


@router.post("/login")
def login_submit(
    request: Request,
    service: AuthServiceDep,
    ip: ClientIp,
    csrf_token: FormField = "",
    email: FormField = "",
    password: FormField = "",
):
    if not _csrf_ok(request, csrf_token):
        return _csrf_rejected(request, "login.html")
    values = {"email": email}
    try:
        form = LoginRequest(email=email, password=password)
        token = service.login(
            form.email, form.password.get_secret_value(), ip, TokenKind.WEB
        )
    except ValidationError as error:
        return _render_invalid(request, "login.html", error, values)
    except ServiceError as error:
        return _render_service_error(request, "login.html", error, values)

    previous = _current_session(request, service)
    if previous is not None:
        service.logout(previous.token_id)
    response = _redirect("/app")
    max_age = request.app.state.settings.access_token_ttl_minutes * 60
    _set_cookie(response, SESSION_COOKIE, token.value, "lax", max_age)
    return response


@router.post("/logout")
def logout_submit(request: Request, service: AuthServiceDep, csrf_token: FormField = ""):
    auth = _current_session(request, service)
    if auth is None:
        return _redirect("/app/login")
    if not csrf.session_token_matches(
        _secret(request), request.cookies[SESSION_COOKIE], csrf_token
    ):
        return _csrf_rejected(request, "login.html")
    service.logout(auth.token_id)
    response = _redirect("/app/login?notice=signed-out")
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.get("/recover")
def recover_page(request: Request):
    return _render_form(request, "recover.html")


@router.post("/recover")
def recover_submit(
    request: Request,
    background: BackgroundTasks,
    service: AuthServiceDep,
    ip: ClientIp,
    csrf_token: FormField = "",
    email: FormField = "",
):
    if not _csrf_ok(request, csrf_token):
        return _csrf_rejected(request, "recover.html")
    values = {"email": email}
    try:
        form = RecoveryRequest(email=email)
        message = service.request_password_reset(form.email, ip)
    except ValidationError as error:
        return _render_invalid(request, "recover.html", error, values)
    except ServiceError as error:
        return _render_service_error(request, "recover.html", error, values)
    if message is not None:
        background.add_task(request.app.state.email_sender.send, message)
    return _redirect("/app/recover/confirm?notice=recovery-sent")


@router.get("/recover/confirm")
def confirm_page(request: Request, notice: str = ""):
    return _render_form(request, "reset.html", notice=notice)


@router.post("/recover/confirm")
def confirm_submit(
    request: Request,
    service: AuthServiceDep,
    ip: ClientIp,
    csrf_token: FormField = "",
    email: FormField = "",
    code: FormField = "",
    new_password: FormField = "",
):
    if not _csrf_ok(request, csrf_token):
        return _csrf_rejected(request, "reset.html")
    values = {"email": email}
    try:
        form = RecoveryConfirmRequest(email=email, code=code, new_password=new_password)
        service.reset_password(
            form.email, form.code, form.new_password.get_secret_value(), ip
        )
    except ValidationError as error:
        return _render_invalid(request, "reset.html", error, values)
    except ServiceError as error:
        return _render_service_error(request, "reset.html", error, values)
    return _redirect("/app/login?notice=password-updated")
