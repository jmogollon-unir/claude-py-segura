from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.clock import Clock
from app.labels import STATUS_LABELS
from app.models import (
    AuditAction,
    NotificationKind,
    Organization,
    Role,
    Ticket,
    TicketStatus,
    User,
)
from app.repositories.tickets import TicketRepository
from app.repositories.users import OrganizationRepository, UserRepository
from app.schemas.tickets import TicketCreate, TicketQuery
from app.services.access import current_actor, transaction
from app.services.audit import AuditRecorder
from app.services.email import EmailSender
from app.services.errors import Conflict, Forbidden, InvalidData, NotFound
from app.services.notifications import Notifier

# Roles allowed to run each operation on a ticket they can see. Global administrators
# are always allowed. Reading and editing content only require seeing the ticket.
CHANGE_STATUS = (Role.ORG_ADMIN, Role.AGENT)
ASSIGN = (Role.ORG_ADMIN, Role.AGENT)
DELETE = (Role.ORG_ADMIN,)

# The only attributes a content update may touch, besides the tags.
EDITABLE_FIELDS = ("title", "description", "priority", "category")


def _content(ticket: Ticket) -> dict:
    values = {field: getattr(ticket, field) for field in EDITABLE_FIELDS}
    return {**values, "tags": ticket.tag_names}


@dataclass(frozen=True)
class SearchContext:
    """What the panel needs to render the ticket forms for one actor."""

    actor: User
    agents: list[User]
    organizations: list[Organization]


class TicketService:
    def __init__(self, session: Session, clock: Clock, sender: EmailSender) -> None:
        self._session = session
        self._clock = clock
        self._tickets = TicketRepository(session)
        self._users = UserRepository(session)
        self._organizations = OrganizationRepository(session)
        self._audit = AuditRecorder(session, clock)
        self._notifier = Notifier(session, clock, sender)

    def create(self, actor_id: int, data: TicketCreate) -> Ticket:
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            organization = self._target_organization(actor, data.organization_id)
            now = self._clock()
            ticket = Ticket(
                organization_id=organization.id,
                creator_id=actor.id,
                status=TicketStatus.OPEN,
                created_at=now,
                updated_at=now,
                **{field: getattr(data, field) for field in EDITABLE_FIELDS},
            )
            ticket.replace_tags(data.tags)
            self._tickets.add(ticket)
            self._record(AuditAction.TICKET_CREATED, actor_id, ticket, _content(ticket))
        return ticket

    def get(self, actor_id: int, ticket_id: int) -> Ticket:
        with transaction(self._session):
            return self._ticket_for(actor_id, ticket_id)

    def search(self, actor_id: int, query: TicketQuery) -> tuple[list[Ticket], int]:
        with transaction(self._session):
            return self._tickets.search(current_actor(self._session, actor_id), query)

    def count_by_status(self, actor_id: int) -> dict[TicketStatus, int]:
        with transaction(self._session):
            return self._tickets.count_by_status(current_actor(self._session, actor_id))

    def update(self, actor_id: int, ticket_id: int, changes: dict) -> Ticket:
        with transaction(self._session):
            ticket = self._ticket_for(actor_id, ticket_id)
            before = _content(ticket)
            for field in EDITABLE_FIELDS:
                if field in changes:
                    setattr(ticket, field, changes[field])
            if "tags" in changes:
                ticket.replace_tags(changes["tags"])
            ticket.updated_at = self._clock()
            diff = {
                field: [before[field], value]
                for field, value in _content(ticket).items()
                if value != before[field]
            }
            if diff:
                self._record(AuditAction.TICKET_UPDATED, actor_id, ticket, diff)
        return ticket

    def change_status(self, actor_id: int, ticket_id: int, status: TicketStatus) -> Ticket:
        with transaction(self._session):
            ticket = self._ticket_for(actor_id, ticket_id, CHANGE_STATUS)
            previous = ticket.status
            now = self._clock()
            ticket.move_to(status, now)
            ticket.updated_at = now
            if status is not previous:
                self._record(
                    AuditAction.TICKET_STATUS_CHANGED,
                    actor_id,
                    ticket,
                    {"status": [previous, status]},
                )
                for user in self._recipients(actor_id, ticket.creator_id, ticket.assignee_id):
                    self._notifier.notify(
                        user,
                        NotificationKind.TICKET_STATUS_CHANGED,
                        f"Cambio de estado del ticket n.º {ticket.id}",
                        f"El ticket n.º {ticket.id} ha pasado a «{STATUS_LABELS[status]}».",
                        ticket.id,
                    )
        self._notifier.deliver()
        return ticket

    def assign(self, actor_id: int, ticket_id: int, assignee_id: int | None) -> Ticket:
        with transaction(self._session):
            ticket = self._ticket_for(actor_id, ticket_id, ASSIGN)
            if assignee_id is not None:
                agent = self._users.get_in_organization(assignee_id, ticket.organization_id)
                # One answer for every reason, so other accounts cannot be probed.
                if agent is None or agent.role is not Role.AGENT or not agent.can_sign_in:
                    raise InvalidData("El agente indicado no es válido.")
            previous = ticket.assignee_id
            ticket.assignee_id = assignee_id
            ticket.updated_at = self._clock()
            if assignee_id != previous:
                self._record(
                    AuditAction.TICKET_ASSIGNED,
                    actor_id,
                    ticket,
                    {"assignee_id": [previous, assignee_id]},
                )
                for user in self._recipients(actor_id, assignee_id):
                    self._notifier.notify(
                        user,
                        NotificationKind.TICKET_ASSIGNED,
                        f"Se te ha asignado el ticket n.º {ticket.id}",
                        f"Se te ha asignado el ticket n.º {ticket.id}.",
                        ticket.id,
                    )
        self._notifier.deliver()
        return ticket

    def delete(self, actor_id: int, ticket_id: int) -> None:
        with transaction(self._session):
            ticket = self._ticket_for(actor_id, ticket_id, DELETE)
            self._record(AuditAction.TICKET_DELETED, actor_id, ticket, _content(ticket))
            self._tickets.delete(ticket)

    def form_context(self, actor_id: int) -> SearchContext:
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            agents: list[User] = []
            organizations: list[Organization] = []
            if actor.role is Role.GLOBAL_ADMIN:
                agents = self._users.list_agents()
                organizations = [o for o in self._organizations.list_all() if o.is_active]
            elif actor.role in (Role.ORG_ADMIN, Role.AGENT):
                agents = self._users.list_agents(actor.organization_id)
            return SearchContext(actor, agents, organizations)

    def people_names(self, tickets: list[Ticket]) -> dict[int, str]:
        """Names of creators and assignees of tickets already authorized for the caller."""
        ids = {t.creator_id for t in tickets} | {t.assignee_id for t in tickets}
        with transaction(self._session):
            return self._users.names_by_id(ids - {None})

    def _record(
        self, action: AuditAction, actor_id: int, ticket: Ticket, changes: dict
    ) -> None:
        self._audit.record(
            action,
            actor_id=actor_id,
            organization_id=ticket.organization_id,
            target_type="ticket",
            target_id=ticket.id,
            changes=changes,
        )

    def _recipients(self, actor_id: int, *user_ids: int | None) -> list[User]:
        """Active people to tell, once each. Nobody is told about their own action."""
        wanted = dict.fromkeys(i for i in user_ids if i not in (None, actor_id))
        users = (self._users.get_by_id(user_id) for user_id in wanted)
        return [user for user in users if user.can_sign_in]

    def _ticket_for(
        self, actor_id: int, ticket_id: int, roles: tuple[Role, ...] | None = None
    ) -> Ticket:
        """Every by-id operation goes through here.

        A ticket outside the actor's scope and an operation their role does not allow
        are both reported as not found.
        """
        actor = current_actor(self._session, actor_id)
        ticket = self._tickets.get_visible(ticket_id, actor)
        if ticket is None:
            raise NotFound
        if roles is not None and actor.role not in (Role.GLOBAL_ADMIN, *roles):
            raise NotFound
        return ticket

    def _target_organization(self, actor: User, requested: int | None) -> Organization:
        if actor.role is Role.GLOBAL_ADMIN:
            if requested is None:
                raise InvalidData("Indica la organización del ticket.")
            organization_id = requested
        else:
            if requested not in (None, actor.organization_id):
                raise NotFound
            if actor.organization_id is None:
                raise Forbidden
            organization_id = actor.organization_id
        organization = self._organizations.get(organization_id)
        if organization is None:
            raise NotFound
        if not organization.is_active:
            raise Conflict("La organización está desactivada.")
        return organization
