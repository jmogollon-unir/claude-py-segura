from datetime import datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
)

from app.models import Role
from app.security.password_policy import MAX_PASSWORD_LENGTH

Email = Annotated[EmailStr, AfterValidator(str.lower)]
LoginEmail = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=254)
]
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
Password = Annotated[SecretStr, Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class RegisterRequest(RequestModel):
    email: Email
    name: Name
    password: Password


class LoginRequest(RequestModel):
    email: LoginEmail
    password: Password


class RecoveryRequest(RequestModel):
    email: Email


class RecoveryConfirmRequest(RequestModel):
    email: Email
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    new_password: Password


class ProfileUpdate(RequestModel):
    """Whitelist of editable profile attributes; anything else is rejected."""

    name: Name


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: Role
    organization_id: int | None


class MessageResponse(BaseModel):
    detail: str
