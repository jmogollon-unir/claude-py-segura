from fastapi import APIRouter, BackgroundTasks, Request, status
from pydantic import ValidationError

from app.models import Role
from app.routers.deps import (
    AuthServiceDep,
    ClientIp,
    InvitationServiceDep,
    ObjectId,
    OrganizationServiceDep,
    UserServiceDep,
)
from app.routers.web.common import (
    NOTICES,
    FormField,
    anonymous_csrf_ok,
    csrf_rejected,
    current_session,
    error_messages,
    redirect,
    render_form,
    render_invalid,
    render_service_error,
    session_csrf,
    session_csrf_ok,
    templates,
    validation_messages,
)
from app.schemas.organizations import InvitationAccept, InvitationCreate
from app.services.errors import (
    Conflict,
    Forbidden,
    NotFound,
    ServiceError,
    TooManyAttempts,
)
from app.services.users import ASSIGNABLE_ROLES, UserService

router = APIRouter(prefix="/app", include_in_schema=False)

PAGE_ERROR_STATUS = {
    Forbidden: status.HTTP_403_FORBIDDEN,
    NotFound: status.HTTP_404_NOT_FOUND,
    Conflict: status.HTTP_409_CONFLICT,
    TooManyAttempts: status.HTTP_429_TOO_MANY_REQUESTS,
}


def _error_page(request: Request, error: ServiceError):
    return templates.TemplateResponse(
        request,
        "error.html",
        {"errors": error_messages(error)},
        status_code=PAGE_ERROR_STATUS[type(error)],
    )


def _members_page(
    request: Request,
    service: UserService,
    actor_id: int,
    organization_id: int,
    *,
    status_code: int = status.HTTP_200_OK,
    errors: list[str] | None = None,
    values: dict[str, str] | None = None,
    notice: str = "",
):
    try:
        organization, members = service.organization_members(actor_id, organization_id)
    except (Forbidden, NotFound) as error:
        return _error_page(request, error)
    return templates.TemplateResponse(
        request,
        "users.html",
        {
            "organization": organization,
            "members": members,
            "roles": ASSIGNABLE_ROLES,
            "csrf_token": session_csrf(request),
            "errors": errors or [],
            "values": values or {},
            "notice": NOTICES.get(notice, ""),
        },
        status_code=status_code,
    )


@router.get("/users")
def users_entry(
    request: Request, auth_service: AuthServiceDep, organizations: OrganizationServiceDep
):
    """Sends organization members to their list; global administrators pick one first."""
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    if auth.user.role is not Role.GLOBAL_ADMIN:
        if auth.user.organization_id is None:
            return _error_page(request, NotFound())
        return redirect(f"/app/organizations/{auth.user.organization_id}/users")
    return templates.TemplateResponse(
        request,
        "organizations.html",
        {"organizations": organizations.list_all(auth.user.id)},
    )


@router.get("/organizations/{organization_id}/users")
def members_page(
    request: Request,
    organization_id: ObjectId,
    auth_service: AuthServiceDep,
    service: UserServiceDep,
    notice: str = "",
):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    return _members_page(request, service, auth.user.id, organization_id, notice=notice)


@router.post("/organizations/{organization_id}/invitations")
def invite_submit(
    request: Request,
    organization_id: ObjectId,
    background: BackgroundTasks,
    auth_service: AuthServiceDep,
    service: UserServiceDep,
    invitations: InvitationServiceDep,
    csrf_token: FormField = "",
    email: FormField = "",
    role: FormField = "",
):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    if not session_csrf_ok(request, csrf_token):
        return _error_page(request, Forbidden())
    actor_id = auth.user.id
    values = {"email": email, "role": role}
    try:
        form = InvitationCreate(email=email, role=role)
        _, message = invitations.invite(actor_id, organization_id, form.email, form.role)
    except ValidationError as error:
        return _members_page(
            request,
            service,
            actor_id,
            organization_id,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            errors=validation_messages(error),
            values=values,
        )
    except (Forbidden, NotFound) as error:
        return _error_page(request, error)
    except (Conflict, TooManyAttempts) as error:
        return _members_page(
            request,
            service,
            actor_id,
            organization_id,
            status_code=PAGE_ERROR_STATUS[type(error)],
            errors=error_messages(error),
            values=values,
        )
    background.add_task(request.app.state.email_sender.send, message)
    return redirect(f"/app/organizations/{organization_id}/users?notice=invited")


@router.get("/invitations/accept")
def accept_page(request: Request):
    return render_form(request, "accept_invitation.html")


@router.post("/invitations/accept")
def accept_submit(
    request: Request,
    service: InvitationServiceDep,
    ip: ClientIp,
    csrf_token: FormField = "",
    token: FormField = "",
    name: FormField = "",
    password: FormField = "",
):
    if not anonymous_csrf_ok(request, csrf_token):
        return csrf_rejected(request, "accept_invitation.html")
    values = {"token": token, "name": name}
    try:
        form = InvitationAccept(token=token, name=name, password=password)
        service.accept(form.token, form.name, form.password.get_secret_value(), ip)
    except ValidationError as error:
        return render_invalid(request, "accept_invitation.html", error, values)
    except ServiceError as error:
        return render_service_error(request, "accept_invitation.html", error, values)
    return redirect("/app/login?notice=invitation-accepted")
