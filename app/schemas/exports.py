from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.auth import RequestModel
from app.schemas.tickets import MAX_ID, TicketFilters

# Letters, digits, hyphen and underscore only: no dots, separators or paths.
FILENAME_PATTERN = r"^[A-Za-z0-9_-]+$"
MAX_FILENAME_LENGTH = 64

Filename = Annotated[
    str, StringConstraints(pattern=FILENAME_PATTERN, max_length=MAX_FILENAME_LENGTH)
]
Month = Annotated[str, StringConstraints(pattern=r"^2[0-9]{3}-(0[1-9]|1[0-2])$")]


class ExportFormat(StrEnum):
    CSV = "csv"
    PDF = "pdf"
    ZIP = "zip"


class TicketExportQuery(TicketFilters):
    format: ExportFormat = ExportFormat.CSV
    filename: Filename | None = None


class MonthlyReportQuery(RequestModel):
    month: Month
    organization_id: Annotated[int, Field(ge=1, le=MAX_ID)] | None = None


class MonthlyExportQuery(MonthlyReportQuery):
    format: ExportFormat = ExportFormat.CSV
    filename: Filename | None = None


class AgentSummary(BaseModel):
    agent_id: int | None
    agent: str
    organization_id: int
    organization: str
    opened: int
    closed: int


class MonthlyReport(BaseModel):
    month: str
    rows: list[AgentSummary]
    total_opened: int
    total_closed: int
