"""Ticket queries. Every value reaches SQL as a bound parameter through the ORM."""

from datetime import datetime, time

from sqlalchemy import ColumnElement, case, false, func, or_, select, update
from sqlalchemy.orm import Session

from app.models import Role, Ticket, TicketPriority, TicketStatus, TicketTag, User
from app.schemas.tickets import SortField, TicketFilters, TicketQuery


def _ranked(column, enum_type) -> ColumnElement:
    """Orders enumerations by meaning (low < urgent) instead of alphabetically."""
    return case(*[(column == member, rank) for rank, member in enumerate(enum_type)])


_SORT_COLUMNS: dict[SortField, ColumnElement] = {
    SortField.ID: Ticket.id,
    SortField.ORGANIZATION_ID: Ticket.organization_id,
    SortField.TITLE: func.casefold(Ticket.title),
    SortField.DESCRIPTION: func.casefold(Ticket.description),
    SortField.PRIORITY: _ranked(Ticket.priority, TicketPriority),
    SortField.STATUS: _ranked(Ticket.status, TicketStatus),
    SortField.CATEGORY: Ticket.category,
    SortField.CREATOR_ID: Ticket.creator_id,
    SortField.ASSIGNEE_ID: Ticket.assignee_id,
    SortField.CREATED_AT: Ticket.created_at,
    SortField.UPDATED_AT: Ticket.updated_at,
}


def _visible_to(actor: User) -> list[ColumnElement[bool]]:
    """Row-level scope applied to every read. Unknown roles get the narrowest one."""
    if actor.role is Role.GLOBAL_ADMIN:
        return []
    if actor.organization_id is None:
        return [false()]
    conditions = [Ticket.organization_id == actor.organization_id]
    if actor.role not in (Role.ORG_ADMIN, Role.AGENT):
        conditions.append(Ticket.creator_id == actor.id)
    return conditions


def _matching(query: TicketFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if query.q:
        term = query.q.casefold()
        conditions.append(
            or_(
                func.casefold(Ticket.title).contains(term, autoescape=True),
                func.casefold(Ticket.description).contains(term, autoescape=True),
            )
        )
    for column, value in (
        (Ticket.status, query.status),
        (Ticket.priority, query.priority),
        (Ticket.category, query.category),
        (Ticket.assignee_id, query.assignee_id),
        (Ticket.organization_id, query.organization_id),
    ):
        if value is not None:
            conditions.append(column == value)
    if query.tag:
        conditions.append(Ticket.tags.any(TicketTag.name == query.tag))
    if query.created_from:
        conditions.append(Ticket.created_at >= datetime.combine(query.created_from, time.min))
    if query.created_to:
        conditions.append(Ticket.created_at <= datetime.combine(query.created_to, time.max))
    return conditions


def _ordering(query: TicketFilters) -> tuple[ColumnElement, ColumnElement]:
    column = _SORT_COLUMNS[query.sort]
    if query.dir == "asc":
        return column.asc(), Ticket.id.asc()
    return column.desc(), Ticket.id.desc()


class TicketRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, ticket: Ticket) -> None:
        self._session.add(ticket)
        self._session.flush()

    def delete(self, ticket: Ticket) -> None:
        self._session.delete(ticket)

    def get_visible(self, ticket_id: int, actor: User) -> Ticket | None:
        return self._session.scalar(
            select(Ticket).where(Ticket.id == ticket_id, *_visible_to(actor))
        )

    def search(self, actor: User, query: TicketQuery) -> tuple[list[Ticket], int]:
        total = self.count_matching(actor, query)
        offset = (query.page - 1) * query.page_size
        return self.select_matching(actor, query, query.page_size, offset), total

    def count_matching(self, actor: User, query: TicketFilters) -> int:
        return self._session.scalar(
            select(func.count())
            .select_from(Ticket)
            .where(*_visible_to(actor), *_matching(query))
        )

    def select_matching(
        self, actor: User, query: TicketFilters, limit: int, offset: int = 0
    ) -> list[Ticket]:
        statement = (
            select(Ticket)
            .where(*_visible_to(actor), *_matching(query))
            .order_by(*_ordering(query))
            .offset(offset)
            .limit(limit)
        )
        return list(self._session.scalars(statement))

    def count_per_assignee(
        self,
        actor: User,
        date_column,
        start: datetime,
        end: datetime,
        organization_id: int | None,
    ) -> dict[tuple[int, int | None], int]:
        """Visible tickets whose date falls in [start, end), per organization and agent."""
        conditions = [*_visible_to(actor), date_column >= start, date_column < end]
        if organization_id is not None:
            conditions.append(Ticket.organization_id == organization_id)
        rows = self._session.execute(
            select(Ticket.organization_id, Ticket.assignee_id, func.count())
            .where(*conditions)
            .group_by(Ticket.organization_id, Ticket.assignee_id)
        )
        return {(organization, assignee): total for organization, assignee, total in rows}

    def count_by_status(self, actor: User) -> dict[TicketStatus, int]:
        rows = self._session.execute(
            select(Ticket.status, func.count())
            .where(*_visible_to(actor))
            .group_by(Ticket.status)
        )
        counts = dict.fromkeys(TicketStatus, 0)
        counts.update({status: number for status, number in rows})
        return counts

    def unassign_pending(self, user_id: int, now: datetime) -> list[tuple[int, int]]:
        """Releases the unfinished tickets of someone who can no longer work on them.

        Returns the (ticket, organization) identifiers affected.
        """
        pending = (
            Ticket.assignee_id == user_id,
            Ticket.status.not_in([TicketStatus.RESOLVED, TicketStatus.CLOSED]),
        )
        released = [
            (ticket_id, organization_id)
            for ticket_id, organization_id in self._session.execute(
                select(Ticket.id, Ticket.organization_id).where(*pending)
            )
        ]
        self._session.execute(
            update(Ticket).where(*pending).values(assignee_id=None, updated_at=now)
        )
        return released
