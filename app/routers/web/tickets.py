from math import ceil
from urllib.parse import urlencode

from fastapi import APIRouter, Request, status
from pydantic import ValidationError

from app.models import Role, TicketPriority, TicketStatus
from app.routers.deps import AuthServiceDep, ObjectId, TicketServiceDep
from app.routers.web.common import (
    NOTICES,
    FormField,
    current_session,
    error_messages,
    redirect,
    session_csrf,
    session_csrf_ok,
    templates,
)
from app.schemas.tickets import SortField, TicketCreate, TicketQuery, TicketUpdate
from app.services.errors import Conflict, Forbidden, InvalidData, NotFound, ServiceError
from app.services.tickets import TicketService

router = APIRouter(prefix="/app/tickets", include_in_schema=False)

PRIORITY_LABELS = {
    TicketPriority.LOW: "Baja",
    TicketPriority.MEDIUM: "Media",
    TicketPriority.HIGH: "Alta",
    TicketPriority.URGENT: "Urgente",
}
STATUS_LABELS = {
    TicketStatus.OPEN: "Abierto",
    TicketStatus.IN_PROGRESS: "En progreso",
    TicketStatus.ON_HOLD: "En espera",
    TicketStatus.RESOLVED: "Resuelto",
    TicketStatus.CLOSED: "Cerrado",
}
SORT_LABELS = {
    SortField.CREATED_AT: "Fecha de creación",
    SortField.UPDATED_AT: "Última actualización",
    SortField.ID: "Número",
    SortField.TITLE: "Título",
    SortField.DESCRIPTION: "Descripción",
    SortField.PRIORITY: "Prioridad",
    SortField.STATUS: "Estado",
    SortField.CATEGORY: "Categoría",
    SortField.CREATOR_ID: "Creador",
    SortField.ASSIGNEE_ID: "Agente",
    SortField.ORGANIZATION_ID: "Organización",
}
FIELD_ERRORS = {
    "title": "El título es obligatorio y admite hasta 200 caracteres.",
    "description": "La descripción es obligatoria y admite hasta 10 000 caracteres.",
    "priority": "Selecciona una prioridad válida.",
    "category": "La categoría es obligatoria y admite hasta 50 caracteres.",
    "tags": "Hasta 10 etiquetas de 30 caracteres (letras, números, guion y guion bajo).",
    "organization_id": "Selecciona una organización.",
}
ERROR_STATUS = {
    Conflict: status.HTTP_409_CONFLICT,
    Forbidden: status.HTTP_403_FORBIDDEN,
    InvalidData: status.HTTP_422_UNPROCESSABLE_CONTENT,
    NotFound: status.HTTP_404_NOT_FOUND,
}
templates.env.globals.update(priority_labels=PRIORITY_LABELS, status_labels=STATUS_LABELS)


def _error_page(request: Request, error: ServiceError):
    return templates.TemplateResponse(
        request,
        "error.html",
        {"errors": error_messages(error)},
        status_code=ERROR_STATUS[type(error)],
    )


def _form_values(ticket) -> dict[str, str]:
    return {
        "title": ticket.title,
        "description": ticket.description,
        "priority": ticket.priority.value,
        "category": ticket.category,
        "tags": ", ".join(ticket.tag_names),
    }


def _split_tags(text: str) -> list[str]:
    return [tag for tag in (part.strip() for part in text.split(",")) if tag]


def _field_errors(error: ValidationError) -> list[str]:
    fields = dict.fromkeys(str(item["loc"][0]) for item in error.errors())
    return [FIELD_ERRORS[name] for name in fields]


def _ticket_form(
    request: Request,
    service: TicketService,
    actor_id: int,
    *,
    values: dict[str, str],
    ticket=None,
    errors: list[str] | None = None,
    notice: str = "",
    status_code: int = status.HTTP_200_OK,
):
    context = service.form_context(actor_id)
    return templates.TemplateResponse(
        request,
        "ticket_form.html",
        {
            "ticket": ticket,
            "values": values,
            "organizations": context.organizations,
            "names": service.people_names([ticket]) if ticket else {},
            "csrf_token": session_csrf(request),
            "errors": errors or [],
            "notice": NOTICES.get(notice, ""),
        },
        status_code=status_code,
    )


@router.get("")
def ticket_list(request: Request, auth_service: AuthServiceDep, service: TicketServiceDep):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    actor_id = auth.user.id
    # An untouched form control arrives as an empty string: it means "no filter".
    params = {key: value for key, value in request.query_params.items() if value != ""}
    context = service.form_context(actor_id)
    view = {
        "values": params,
        "agents": context.agents,
        "organizations": context.organizations,
        "is_client": context.actor.role is Role.CLIENT,
        "can_create": context.actor.role is Role.GLOBAL_ADMIN
        or context.actor.organization_id is not None,
        "sort_labels": SORT_LABELS,
        "tickets": [],
        "names": {},
        "total": 0,
        "errors": [],
    }
    try:
        query = TicketQuery.model_validate(params)
    except ValidationError:
        view["errors"] = ["Revisa los filtros: hay valores no válidos."]
        return templates.TemplateResponse(
            request,
            "tickets.html",
            view,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    tickets, total = service.search(actor_id, query)
    pages = ceil(total / query.page_size)

    def page_url(number: int) -> str:
        return "/app/tickets?" + urlencode({**params, "page": number})

    view.update(
        tickets=tickets,
        names=service.people_names(tickets),
        total=total,
        page=query.page,
        pages=pages,
        previous_url=page_url(min(query.page - 1, pages)) if query.page > 1 else None,
        next_url=page_url(query.page + 1) if query.page < pages else None,
    )
    return templates.TemplateResponse(request, "tickets.html", view)


@router.get("/new")
def new_page(request: Request, auth_service: AuthServiceDep, service: TicketServiceDep):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    return _ticket_form(request, service, auth.user.id, values={"priority": "medium"})


@router.post("/new")
def create_submit(
    request: Request,
    auth_service: AuthServiceDep,
    service: TicketServiceDep,
    csrf_token: FormField = "",
    organization_id: FormField = "",
    title: FormField = "",
    description: FormField = "",
    priority: FormField = "",
    category: FormField = "",
    tags: FormField = "",
):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    if not session_csrf_ok(request, csrf_token):
        return _error_page(request, Forbidden())
    actor_id = auth.user.id
    values = {
        "organization_id": organization_id,
        "title": title,
        "description": description,
        "priority": priority,
        "category": category,
        "tags": tags,
    }
    is_number = organization_id.isascii() and organization_id.isdigit()
    try:
        data = TicketCreate(
            organization_id=int(organization_id) if is_number else organization_id or None,
            title=title,
            description=description,
            priority=priority,
            category=category,
            tags=_split_tags(tags),
        )
        ticket = service.create(actor_id, data)
    except ValidationError as error:
        return _ticket_form(
            request,
            service,
            actor_id,
            values=values,
            errors=_field_errors(error),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    except (Conflict, InvalidData) as error:
        return _ticket_form(
            request,
            service,
            actor_id,
            values=values,
            errors=error_messages(error),
            status_code=ERROR_STATUS[type(error)],
        )
    except (Forbidden, NotFound) as error:
        return _error_page(request, error)
    return redirect(f"/app/tickets/{ticket.id}/edit?notice=ticket-created")


@router.get("/{ticket_id}/edit")
def edit_page(
    request: Request,
    ticket_id: ObjectId,
    auth_service: AuthServiceDep,
    service: TicketServiceDep,
    notice: str = "",
):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    actor_id = auth.user.id
    try:
        ticket = service.get(actor_id, ticket_id)
    except NotFound as error:
        return _error_page(request, error)
    return _ticket_form(
        request, service, actor_id, ticket=ticket, values=_form_values(ticket), notice=notice
    )


@router.post("/{ticket_id}/edit")
def edit_submit(
    request: Request,
    ticket_id: ObjectId,
    auth_service: AuthServiceDep,
    service: TicketServiceDep,
    csrf_token: FormField = "",
    title: FormField = "",
    description: FormField = "",
    priority: FormField = "",
    category: FormField = "",
    tags: FormField = "",
):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    if not session_csrf_ok(request, csrf_token):
        return _error_page(request, Forbidden())
    actor_id = auth.user.id
    try:
        # Authorize before validating, so a foreign ticket is always "not found".
        ticket = service.get(actor_id, ticket_id)
        changes = TicketUpdate(
            title=title,
            description=description,
            priority=priority,
            category=category,
            tags=_split_tags(tags),
        )
        service.update(actor_id, ticket_id, changes.model_dump(exclude_unset=True))
    except ValidationError as error:
        values = {
            "title": title,
            "description": description,
            "priority": priority,
            "category": category,
            "tags": tags,
        }
        return _ticket_form(
            request,
            service,
            actor_id,
            ticket=ticket,
            values=values,
            errors=_field_errors(error),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    except NotFound as error:
        return _error_page(request, error)
    return redirect(f"/app/tickets/{ticket_id}/edit?notice=ticket-saved")
