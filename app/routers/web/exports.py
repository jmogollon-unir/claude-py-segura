from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import ValidationError

from app.models import Role
from app.routers.deps import AuthServiceDep, ExportServiceDep, TicketServiceDep
from app.routers.downloads import download
from app.routers.web.common import (
    current_session,
    error_messages,
    redirect,
    session_csrf,
    session_csrf_ok,
    templates,
)
from app.routers.web.tickets import SORT_LABELS
from app.schemas.exports import MonthlyExportQuery, TicketExportQuery
from app.services.errors import ExportTooLarge

router = APIRouter(prefix="/app/export", include_in_schema=False)

FIELD_ERRORS = {
    "filename": "El nombre de archivo solo admite letras, números, - y _ (máximo 64).",
    "month": "Elige un mes válido.",
}


async def form_data(request: Request) -> dict[str, str]:
    form = await request.form()
    return {key: value for key, value in form.items() if isinstance(value, str)}


FormData = Annotated[dict[str, str], Depends(form_data)]


def _page(
    request: Request,
    service: TicketServiceDep,
    actor_id: int,
    values: dict[str, str],
    *,
    errors: list[str] | None = None,
    status_code: int = status.HTTP_200_OK,
):
    context = service.form_context(actor_id)
    return templates.TemplateResponse(
        request,
        "export.html",
        {
            "values": values,
            "agents": context.agents,
            "organizations": context.organizations,
            "is_client": context.actor.role is Role.CLIENT,
            "sort_labels": SORT_LABELS,
            "csrf_token": session_csrf(request),
            "errors": errors or [],
        },
        status_code=status_code,
    )


@router.get("")
def export_page(request: Request, auth_service: AuthServiceDep, service: TicketServiceDep):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    # Filters chosen in the ticket list arrive in the query string.
    return _page(request, service, auth.user.id, dict(request.query_params))


def _submit(request, data, auth_service, ticket_service, schema, export):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    actor_id = auth.user.id
    if not session_csrf_ok(request, data.pop("csrf_token", "")):
        return _page(
            request,
            ticket_service,
            actor_id,
            data,
            errors=["El formulario ha caducado. Vuelve a enviarlo."],
            status_code=status.HTTP_403_FORBIDDEN,
        )
    # An untouched form control arrives as an empty string: it means "not set".
    params = {key: value for key, value in data.items() if value != ""}
    try:
        file = export(actor_id, schema.model_validate(params))
    except ValidationError as error:
        messages = dict.fromkeys(
            FIELD_ERRORS.get(
                str(item["loc"][0]) if item["loc"] else "",
                "Revisa los filtros: hay valores no válidos.",
            )
            for item in error.errors()
        )
        return _page(
            request,
            ticket_service,
            actor_id,
            data,
            errors=list(messages),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    except ExportTooLarge as error:
        return _page(
            request,
            ticket_service,
            actor_id,
            data,
            errors=error_messages(error),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return download(file)


@router.post("/tickets")
def export_tickets(
    request: Request,
    data: FormData,
    auth_service: AuthServiceDep,
    ticket_service: TicketServiceDep,
    exports: ExportServiceDep,
):
    return _submit(
        request, data, auth_service, ticket_service, TicketExportQuery, exports.export_tickets
    )


@router.post("/monthly")
def export_monthly(
    request: Request,
    data: FormData,
    auth_service: AuthServiceDep,
    ticket_service: TicketServiceDep,
    exports: ExportServiceDep,
):
    return _submit(
        request,
        data,
        auth_service,
        ticket_service,
        MonthlyExportQuery,
        exports.export_monthly_report,
    )
