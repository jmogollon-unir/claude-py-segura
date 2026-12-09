from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import ValidationError

from app.models import TokenKind
from app.routers.deps import AuthServiceDep, ClientIp
from app.routers.web.common import (
    SESSION_COOKIE,
    FormField,
    anonymous_csrf_ok,
    csrf_rejected,
    current_session,
    redirect,
    render_form,
    render_invalid,
    render_service_error,
    session_csrf,
    session_csrf_ok,
    set_cookie,
    templates,
)
from app.schemas.auth import (
    LoginRequest,
    RecoveryConfirmRequest,
    RecoveryRequest,
    RegisterRequest,
)
from app.services.errors import ServiceError

router = APIRouter(prefix="/app", include_in_schema=False)


@router.get("")
def home(request: Request, service: AuthServiceDep):
    auth = current_session(request, service)
    if auth is None:
        return redirect("/app/login")
    return templates.TemplateResponse(
        request, "home.html", {"user": auth.user, "csrf_token": session_csrf(request)}
    )


@router.get("/register")
def register_page(request: Request):
    return render_form(request, "register.html")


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
    if not anonymous_csrf_ok(request, csrf_token):
        return csrf_rejected(request, "register.html")
    values = {"email": email, "name": name}
    try:
        form = RegisterRequest(email=email, name=name, password=password)
        message = service.register(
            form.email, form.name, form.password.get_secret_value(), ip
        )
    except ValidationError as error:
        return render_invalid(request, "register.html", error, values)
    except ServiceError as error:
        return render_service_error(request, "register.html", error, values)
    background.add_task(request.app.state.email_sender.send, message)
    return redirect("/app/login?notice=registered")


@router.get("/login")
def login_page(request: Request, notice: str = ""):
    return render_form(request, "login.html", notice=notice)


@router.post("/login")
def login_submit(
    request: Request,
    service: AuthServiceDep,
    ip: ClientIp,
    csrf_token: FormField = "",
    email: FormField = "",
    password: FormField = "",
):
    if not anonymous_csrf_ok(request, csrf_token):
        return csrf_rejected(request, "login.html")
    values = {"email": email}
    try:
        form = LoginRequest(email=email, password=password)
        token = service.login(
            form.email, form.password.get_secret_value(), ip, TokenKind.WEB
        )
    except ValidationError as error:
        return render_invalid(request, "login.html", error, values)
    except ServiceError as error:
        return render_service_error(request, "login.html", error, values)

    previous = current_session(request, service)
    if previous is not None:
        service.logout(previous.token_id)
    response = redirect("/app")
    max_age = request.app.state.settings.access_token_ttl_minutes * 60
    set_cookie(response, SESSION_COOKIE, token.value, "lax", max_age)
    return response


@router.post("/logout")
def logout_submit(request: Request, service: AuthServiceDep, csrf_token: FormField = ""):
    auth = current_session(request, service)
    if auth is None:
        return redirect("/app/login")
    if not session_csrf_ok(request, csrf_token):
        return csrf_rejected(request, "login.html")
    service.logout(auth.token_id)
    response = redirect("/app/login?notice=signed-out")
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.get("/recover")
def recover_page(request: Request):
    return render_form(request, "recover.html")


@router.post("/recover")
def recover_submit(
    request: Request,
    background: BackgroundTasks,
    service: AuthServiceDep,
    ip: ClientIp,
    csrf_token: FormField = "",
    email: FormField = "",
):
    if not anonymous_csrf_ok(request, csrf_token):
        return csrf_rejected(request, "recover.html")
    values = {"email": email}
    try:
        form = RecoveryRequest(email=email)
        message = service.request_password_reset(form.email, ip)
    except ValidationError as error:
        return render_invalid(request, "recover.html", error, values)
    except ServiceError as error:
        return render_service_error(request, "recover.html", error, values)
    if message is not None:
        background.add_task(request.app.state.email_sender.send, message)
    return redirect("/app/recover/confirm?notice=recovery-sent")


@router.get("/recover/confirm")
def confirm_page(request: Request, notice: str = ""):
    return render_form(request, "reset.html", notice=notice)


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
    if not anonymous_csrf_ok(request, csrf_token):
        return csrf_rejected(request, "reset.html")
    values = {"email": email}
    try:
        form = RecoveryConfirmRequest(email=email, code=code, new_password=new_password)
        service.reset_password(
            form.email, form.code, form.new_password.get_secret_value(), ip
        )
    except ValidationError as error:
        return render_invalid(request, "reset.html", error, values)
    except ServiceError as error:
        return render_service_error(request, "reset.html", error, values)
    return redirect("/app/login?notice=password-updated")
