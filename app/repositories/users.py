from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Organization, Role, User


class UserRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, user_id: int) -> User | None:
        return self._session.get(User, user_id)

    def get_fresh(self, user_id: int) -> User | None:
        """Reloads the user and their organization, ignoring what the session cached."""
        return self._session.scalar(
            select(User).where(User.id == user_id).execution_options(populate_existing=True)
        )

    def get_in_organization(self, user_id: int, organization_id: int) -> User | None:
        return self._session.scalar(
            select(User).where(User.id == user_id, User.organization_id == organization_id)
        )

    def list_by_organization(self, organization_id: int) -> list[User]:
        return list(
            self._session.scalars(
                select(User)
                .where(User.organization_id == organization_id)
                .order_by(User.name, User.id)
            )
        )

    def list_agents(self, organization_id: int | None = None) -> list[User]:
        """Active agents of active organizations: one of them or all."""
        statement = (
            select(User)
            .join(User.organization)
            .where(User.role == Role.AGENT, User.is_active, Organization.is_active)
        )
        if organization_id is not None:
            statement = statement.where(User.organization_id == organization_id)
        return list(self._session.scalars(statement.order_by(User.name, User.id)))

    def names_by_id(self, user_ids: set[int]) -> dict[int, str]:
        rows = self._session.execute(select(User.id, User.name).where(User.id.in_(user_ids)))
        return {user_id: name for user_id, name in rows}

    def get_by_email(self, email: str) -> User | None:
        return self._session.scalar(select(User).where(User.email == email))

    def add(self, user: User) -> None:
        self._session.add(user)
        self._session.flush()


class OrganizationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, organization: Organization) -> None:
        self._session.add(organization)
        self._session.flush()

    def get(self, organization_id: int) -> Organization | None:
        return self._session.get(Organization, organization_id)

    def get_by_slug(self, slug: str) -> Organization | None:
        return self._session.scalar(select(Organization).where(Organization.slug == slug))

    def list_all(self) -> list[Organization]:
        return list(
            self._session.scalars(select(Organization).order_by(Organization.name))
        )

    def user_ids(self, organization_id: int) -> list[int]:
        return list(
            self._session.scalars(
                select(User.id).where(User.organization_id == organization_id)
            )
        )
