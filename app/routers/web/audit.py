import json
from math import ceil
from urllib.parse import urlencode

from fastapi import APIRouter, Request, status
from pydantic import ValidationError

from app.models import AuditAction
from app.routers.deps import AuditServiceDep, AuthServiceDep
from app.routers.web.common import current_session, error_messages, redirect, templates
from app.schemas.audit import AuditQuery
from app.services.errors import Forbidden

router = APIRouter(prefix="/app/audit", include_in_schema=False)


@router.get("")
def audit_page(request: Request, auth_service: AuthServiceDep, service: AuditServiceDep):
    auth = current_session(request, auth_service)
    if auth is None:
        return redirect("/app/login")
    params = {key: value for key, value in request.query_params.items() if value != ""}
    view = {"values": params, "actions": list(AuditAction), "errors": [], "rows": []}
    status_code = status.HTTP_200_OK
    try:
        query = AuditQuery.model_validate(params)
    except ValidationError:
        # Still check the role before saying anything about the filters.
        query, status_code = AuditQuery(), status.HTTP_422_UNPROCESSABLE_CONTENT
        view["errors"] = ["Revisa los filtros: hay valores no válidos."]
    try:
        entries, total, names = service.search(auth.user.id, query)
    except Forbidden as error:
        return templates.TemplateResponse(
            request,
            "error.html",
            {"errors": error_messages(error)},
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if status_code == status.HTTP_200_OK:
        pages = ceil(total / query.page_size)

        def page_url(number: int) -> str:
            return "/app/audit?" + urlencode({**params, "page": number})

        view.update(
            rows=[
                (entry, names.get(entry.actor_id), json.dumps(entry.changes, ensure_ascii=False))
                for entry in entries
            ],
            total=total,
            page=query.page,
            pages=pages,
            previous_url=page_url(min(query.page - 1, pages)) if query.page > 1 else None,
            next_url=page_url(query.page + 1) if query.page < pages else None,
        )
    return templates.TemplateResponse(request, "audit.html", view, status_code=status_code)
