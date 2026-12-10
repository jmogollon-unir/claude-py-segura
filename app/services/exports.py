import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.clock import Clock
from app.config import Settings
from app.exports.render import render_csv, render_pdf, render_zip
from app.labels import PRIORITY_LABELS, STATUS_LABELS
from app.models import AuditAction, Role, Ticket
from app.repositories.tickets import TicketRepository
from app.repositories.users import OrganizationRepository, UserRepository
from app.schemas.exports import (
    FILENAME_PATTERN,
    MAX_FILENAME_LENGTH,
    AgentSummary,
    ExportFormat,
    MonthlyExportQuery,
    MonthlyReport,
    MonthlyReportQuery,
    TicketExportQuery,
)
from app.services.access import current_actor, transaction
from app.services.audit import AuditRecorder
from app.services.errors import ExportTooLarge, InvalidData

CONTENT_TYPES = {
    ExportFormat.CSV: "text/csv; charset=utf-8",
    ExportFormat.PDF: "application/pdf",
    ExportFormat.ZIP: "application/zip",
}
UNASSIGNED = "Sin asignar"


@dataclass(frozen=True)
class ExportFile:
    filename: str
    content_type: str
    content: bytes


@dataclass(frozen=True)
class _Table:
    title: str
    headers: Sequence[str]
    rows: list[list[object]]


def _timestamp(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _base_name(requested: str | None, default: str) -> str:
    """The server decides the final name; the request only supplies a checked stem."""
    if requested is None:
        return default
    if len(requested) > MAX_FILENAME_LENGTH or not re.fullmatch(FILENAME_PATTERN, requested):
        raise InvalidData("El nombre de archivo solo admite letras, números, - y _.")
    return requested


class ExportService:
    """Reports and downloads. All reads go through the same row visibility as the list."""

    def __init__(self, session: Session, settings: Settings, clock: Clock) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock
        self._tickets = TicketRepository(session)
        self._users = UserRepository(session)
        self._organizations = OrganizationRepository(session)
        self._audit = AuditRecorder(session, clock)

    def export_tickets(self, actor_id: int, query: TicketExportQuery) -> ExportFile:
        limit = self._settings.export_max_rows
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            self._check_rows(self._tickets.count_matching(actor, query))
            tickets = self._tickets.select_matching(actor, query, limit)
            ids = {t.creator_id for t in tickets} | {t.assignee_id for t in tickets}
            names = self._users.names_by_id(ids - {None})
            organizations = {o.id: o.name for o in self._organizations.list_all()}

        # Files are built after releasing the database connection.
        base = _base_name(query.filename, f"tickets-{self._clock():%Y%m%d}")
        file = self._package(
            query.format,
            base,
            csv_table=self._detail_table(tickets, names, organizations),
            pdf_table=self._summary_table(tickets),
            widths=(14, 150, 35, 30, 42),
        )
        self._record_export(AuditAction.TICKETS_EXPORTED, actor_id, query, file, len(tickets))
        return file

    def monthly_report(self, actor_id: int, query: MonthlyReportQuery) -> MonthlyReport:
        year, month = (int(part) for part in query.month.split("-"))
        start = datetime(year, month, 1)
        end = datetime(year + month // 12, month % 12 + 1, 1)
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            period = (start, end, query.organization_id)
            opened = self._tickets.count_per_assignee(actor, Ticket.created_at, *period)
            closed = self._tickets.count_per_assignee(actor, Ticket.closed_at, *period)
            keys = set(opened) | set(closed)

            # Staff also see their agents without activity. Clients only learn about
            # the agents working on their own tickets.
            if actor.role is not Role.CLIENT:
                scope = (
                    query.organization_id
                    if actor.role is Role.GLOBAL_ADMIN
                    else actor.organization_id
                )
                if actor.role is Role.GLOBAL_ADMIN or query.organization_id in (None, scope):
                    keys |= {
                        (agent.organization_id, agent.id)
                        for agent in self._users.list_agents(scope)
                    }
            names = self._users.names_by_id({agent for _, agent in keys} - {None})
            organizations = {o.id: o.name for o in self._organizations.list_all()}

        rows = [
            AgentSummary(
                agent_id=agent,
                agent=names.get(agent, UNASSIGNED),
                organization_id=organization,
                organization=organizations[organization],
                opened=opened.get((organization, agent), 0),
                closed=closed.get((organization, agent), 0),
            )
            for organization, agent in keys
        ]
        rows.sort(key=lambda r: (r.organization, r.agent_id is None, r.agent, r.agent_id or 0))
        self._check_rows(len(rows))
        return MonthlyReport(
            month=query.month,
            rows=rows,
            total_opened=sum(row.opened for row in rows),
            total_closed=sum(row.closed for row in rows),
        )

    def export_monthly_report(self, actor_id: int, query: MonthlyExportQuery) -> ExportFile:
        report = self.monthly_report(actor_id, query)
        table = _Table(
            title=f"Informe mensual {report.month}",
            headers=("Organización", "Agente", "Abiertos", "Cerrados"),
            rows=[[r.organization, r.agent, r.opened, r.closed] for r in report.rows],
        )
        base = _base_name(query.filename, f"informe-{report.month}")
        file = self._package(
            query.format, base, csv_table=table, pdf_table=table, widths=(90, 110, 30, 30)
        )
        self._record_export(
            AuditAction.REPORT_EXPORTED, actor_id, query, file, len(report.rows)
        )
        return file

    def _record_export(
        self, action: AuditAction, actor_id: int, query, file: ExportFile, rows: int
    ) -> None:
        """Only files that were actually produced are recorded."""
        filters = query.model_dump(
            mode="json", exclude_defaults=True, exclude={"format", "filename"}
        )
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            self._audit.record(
                action,
                actor_id=actor.id,
                organization_id=actor.organization_id,
                target_type="export",
                changes={"filename": file.filename, "rows": rows, "filters": filters},
            )

    def _check_rows(self, total: int) -> None:
        if total > self._settings.export_max_rows:
            raise ExportTooLarge(
                f"La exportación supera las {self._settings.export_max_rows} filas. "
                "Acota los filtros."
            )

    def _package(
        self,
        export_format: ExportFormat,
        base: str,
        *,
        csv_table: _Table,
        pdf_table: _Table,
        widths: Sequence[int],
    ) -> ExportFile:
        max_bytes = self._settings.export_max_bytes

        def as_csv() -> bytes:
            return render_csv(csv_table.headers, csv_table.rows, max_bytes)

        def as_pdf() -> bytes:
            return render_pdf(
                pdf_table.title,
                f"Generado el {self._clock():%d/%m/%Y %H:%M} UTC. "
                f"Filas: {len(pdf_table.rows)}.",
                pdf_table.headers,
                pdf_table.rows,
                widths,
                max_bytes,
            )

        if export_format is ExportFormat.CSV:
            content = as_csv()
        elif export_format is ExportFormat.PDF:
            content = as_pdf()
        else:
            content = render_zip(
                {f"{base}.csv": as_csv(), f"{base}.pdf": as_pdf()}, max_bytes
            )
        return ExportFile(
            filename=f"{base}.{export_format.value}",
            content_type=CONTENT_TYPES[export_format],
            content=content,
        )

    @staticmethod
    def _detail_table(
        tickets: list[Ticket], names: dict[int, str], organizations: dict[int, str]
    ) -> _Table:
        return _Table(
            title="Tickets",
            headers=(
                "N.º", "Organización", "Título", "Descripción", "Estado", "Prioridad",
                "Categoría", "Etiquetas", "Creador", "Agente", "Creado (UTC)",
                "Actualizado (UTC)", "Cerrado (UTC)",
            ),
            rows=[
                [
                    t.id,
                    organizations[t.organization_id],
                    t.title,
                    t.description,
                    STATUS_LABELS[t.status],
                    PRIORITY_LABELS[t.priority],
                    t.category,
                    ", ".join(t.tag_names),
                    names[t.creator_id],
                    names.get(t.assignee_id, UNASSIGNED),
                    _timestamp(t.created_at),
                    _timestamp(t.updated_at),
                    _timestamp(t.closed_at),
                ]
                for t in tickets
            ],
        )

    @staticmethod
    def _summary_table(tickets: list[Ticket]) -> _Table:
        return _Table(
            title="Resumen de tickets",
            headers=("N.º", "Título", "Estado", "Prioridad", "Fecha"),
            rows=[
                [
                    t.id,
                    t.title,
                    STATUS_LABELS[t.status],
                    PRIORITY_LABELS[t.priority],
                    f"{t.created_at:%d/%m/%Y}",
                ]
                for t in tickets
            ],
        )
