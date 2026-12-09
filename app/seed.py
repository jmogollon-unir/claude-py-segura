from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter, model_validator
from sqlalchemy.orm import Session

from app.clock import Clock
from app.config import Settings
from app.models import Organization, Role, User
from app.repositories.users import OrganizationRepository, UserRepository
from app.schemas.auth import Email, Name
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
        users.add(
            User(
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
        )
    session.commit()
