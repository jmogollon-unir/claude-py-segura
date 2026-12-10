from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.routers.deps import ApiAuth, ExportServiceDep
from app.routers.downloads import download
from app.schemas.exports import (
    MonthlyExportQuery,
    MonthlyReport,
    MonthlyReportQuery,
    TicketExportQuery,
)

router = APIRouter(prefix="/api/v1", tags=["reports"])
FILE_RESPONSE = {
    200: {"content": {"text/csv": {}, "application/pdf": {}, "application/zip": {}}}
}


@router.get("/exports/tickets", response_class=Response, responses=FILE_RESPONSE)
def export_tickets(
    query: Annotated[TicketExportQuery, Query()], auth: ApiAuth, service: ExportServiceDep
):
    return download(service.export_tickets(auth.user.id, query))


@router.get("/reports/monthly", response_model=MonthlyReport)
def monthly_report(
    query: Annotated[MonthlyReportQuery, Query()], auth: ApiAuth, service: ExportServiceDep
):
    return service.monthly_report(auth.user.id, query)


@router.get("/reports/monthly/export", response_class=Response, responses=FILE_RESPONSE)
def export_monthly_report(
    query: Annotated[MonthlyExportQuery, Query()], auth: ApiAuth, service: ExportServiceDep
):
    return download(service.export_monthly_report(auth.user.id, query))
