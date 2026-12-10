from datetime import UTC, datetime
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict, TypeAdapter, model_validator
from sqlalchemy.orm import Session

from app.clock import Clock
from app.config import Settings
from app.models import Organization, Role, Ticket, TicketStatus, User
from app.repositories.tickets import TicketRepository
from app.repositories.users import OrganizationRepository, UserRepository
from app.schemas.auth import Email, Name
from app.schemas.tickets import TicketContent
from app.security.password_policy import password_problems
from app.security.passwords import PasswordService


class OrganizationFixture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    name: str


class UserFixture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    name: Name
    role: Role
    organization: str | None = None

    @model_validator(mode="after")
    def _organization_matches_role(self) -> "UserFixture":
        if self.role is Role.GLOBAL_ADMIN and self.organization is not None:
            raise ValueError("a global administrator belongs to no organization")
        if self.role in (Role.ORG_ADMIN, Role.AGENT) and self.organization is None:
            raise ValueError(f"role {self.role} requires an organization")
        return self


class TicketFixture(TicketContent):
    organization: str
    creator: Email
    assignee: Email | None = None
    status: TicketStatus
    created_at: AwareDatetime
    closed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _closing_date_matches_status(self) -> "TicketFixture":
        if (self.status is TicketStatus.CLOSED) != (self.closed_at is not None):
            raise ValueError("closed tickets, and only them, need closed_at")
        return self


def _read(path: Path, item_type: type[BaseModel]):
    return TypeAdapter(list[item_type]).validate_json(path.read_bytes())


def load_fixtures(
    session: Session, settings: Settings, passwords: PasswordService, clock: Clock
) -> None:
    """Fixtures hold no passwords. Accounts can sign in with TICKETFLOW_SEED_PASSWORD;
    without it they only become usable through password recovery."""
    organizations = OrganizationRepository(session)
    users = UserRepository(session)
    ids: dict[str, int] = {}
    accounts: dict[str, User] = {}

    for item in _read(settings.fixtures_dir / "organizations.json", OrganizationFixture):
        organization = Organization(slug=item.slug, name=item.name)
        organizations.add(organization)
        ids[item.slug] = organization.id

    seed_password = (
        settings.seed_password.get_secret_value() if settings.seed_password else None
    )
    for item in _read(settings.fixtures_dir / "users.json", UserFixture):
        if seed_password is not None:
            problems = password_problems(
                seed_password,
                min_length=settings.password_min_length,
                email=item.email,
                name=item.name,
            )
            if problems:
                raise ValueError(
                    f"TICKETFLOW_SEED_PASSWORD is too weak for {item.email}: "
                    + " ".join(problems)
                )
        account = accounts[item.email] = User(
                email=item.email,
                name=item.name,
                password_hash=(
                    passwords.hash(seed_password)
                    if seed_password is not None
                    else passwords.unusable_hash()
                ),
                role=item.role,
                organization_id=ids[item.organization] if item.organization else None,
                created_at=clock(),
            )
        users.add(account)

    _load_tickets(session, settings.fixtures_dir / "tickets.json", ids, accounts)
    session.commit()


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


def _load_tickets(
    session: Session, path: Path, organizations: dict[str, int], accounts: dict[str, User]
) -> None:
    tickets = TicketRepository(session)
    for item in _read(path, TicketFixture):
        organization_id = organizations[item.organization]
        creator = accounts[item.creator]
        assignee = accounts[item.assignee] if item.assignee else None
        if creator.organization_id != organization_id:
            raise ValueError(f"ticket {item.title!r}: creator from another organization")
        if assignee and (
            assignee.organization_id != organization_id or assignee.role is not Role.AGENT
        ):
            raise ValueError(f"ticket {item.title!r}: assignee is not one of its agents")
        created_at = _naive_utc(item.created_at)
        closed_at = _naive_utc(item.closed_at) if item.closed_at else None
        ticket = Ticket(
            organization_id=organization_id,
            title=item.title,
            description=item.description,
            priority=item.priority,
            status=item.status,
            category=item.category,
            creator_id=creator.id,
            assignee_id=assignee.id if assignee else None,
            created_at=created_at,
            updated_at=closed_at or created_at,
            closed_at=closed_at,
        )
        ticket.replace_tags(item.tags)
        tickets.add(ticket)
