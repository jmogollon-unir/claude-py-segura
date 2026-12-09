from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from app.models import Role
from app.schemas.auth import Email, Name, Password, RequestModel, UserResponse

Slug = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=50,
        pattern=r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$",
    ),
]
AssignableRole = Literal[Role.ORG_ADMIN, Role.AGENT, Role.CLIENT]
UtcDatetime = Annotated[datetime, AfterValidator(lambda value: value.replace(tzinfo=UTC))]


class OrganizationCreate(RequestModel):
    slug: Slug
    name: Name


class OrganizationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
    is_active: bool


class MemberResponse(UserResponse):
    is_active: bool


class InvitationCreate(RequestModel):
    email: Email
    role: AssignableRole


class InvitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    email: str
    role: Role
    expires_at: UtcDatetime


class InvitationAccept(RequestModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    name: Name
    password: Password


class RoleUpdate(RequestModel):
    role: AssignableRole
