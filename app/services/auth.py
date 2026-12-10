import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clock import Clock
from app.config import Settings
from app.models import AuditAction, RecoveryCode, Role, SessionToken, TokenKind, User
from app.repositories.auth import RecoveryCodeRepository, SessionTokenRepository
from app.repositories.users import UserRepository
from app.security import tokens
from app.security.password_policy import password_problems
from app.security.passwords import PasswordService
from app.security.rate_limit import RateLimiter
from app.services.audit import AuditRecorder
from app.services.email import EmailMessage
from app.services.errors import (
    InvalidCredentials,
    InvalidRecoveryCode,
    NotAuthenticated,
    TooManyAttempts,
    WeakPassword,
)


@dataclass(frozen=True)
class IssuedToken:
    value: str
    expires_at: datetime


@dataclass(frozen=True)
class AuthContext:
    user: User
    token_id: int


class AuthService:
    """Authentication use cases.

    Every method ends its transaction before returning or hashing, so the single
    database connection is never held while waiting for something else.
    Emails and addresses received here are already normalized.
    """

    def __init__(
        self,
        session: Session,
        settings: Settings,
        passwords: PasswordService,
        limiter: RateLimiter,
        clock: Clock,
    ) -> None:
        self._session = session
        self._settings = settings
        self._passwords = passwords
        self._limiter = limiter
        self._clock = clock
        self._users = UserRepository(session)
        self._tokens = SessionTokenRepository(session)
        self._codes = RecoveryCodeRepository(session)
        self._audit = AuditRecorder(session, clock)

    def register(self, email: str, name: str, password: str, ip: str) -> EmailMessage:
        """Creates a client account.

        The outcome is not reported to the caller: the returned email tells the owner
        of the address whether the account was created or already existed.
        """
        self._throttle([(("register-ip", ip), self._settings.registration_max_per_ip)])
        self._check_password(password, email, name)
        password_hash = self._passwords.hash(password)

        if self._users.get_by_email(email) is None:
            try:
                user = User(
                    email=email,
                    name=name,
                    password_hash=password_hash,
                    role=Role.CLIENT,
                    created_at=self._clock(),
                )
                self._users.add(user)
                self._record(AuditAction.REGISTERED, user)
                self._session.commit()
                return EmailMessage(
                    to=email,
                    subject="Bienvenido a TicketFlow",
                    body="Tu cuenta se ha creado. Ya puedes iniciar sesión.",
                )
            except IntegrityError:
                pass
        self._session.rollback()
        return EmailMessage(
            to=email,
            subject="Intento de registro en TicketFlow",
            body=(
                "Alguien ha intentado registrar este correo, que ya tiene una cuenta. "
                "Si has olvidado tu contraseña, usa la recuperación de contraseña."
            ),
        )

    def login(self, email: str, password: str, ip: str, kind: TokenKind) -> IssuedToken:
        pair_key = ("login-pair", email, ip)
        email_key = ("login-email", email)
        ip_key = ("login-ip", ip)
        self._throttle(
            [
                (pair_key, self._settings.login_max_attempts),
                (email_key, self._settings.login_max_attempts_per_email),
                (ip_key, self._settings.login_max_attempts_per_ip),
            ]
        )

        user = self._users.get_by_email(email)
        stored_hash = user.password_hash if user and user.can_sign_in else None
        self._session.commit()
        if not self._passwords.verify(stored_hash, password):
            # Written for unknown addresses too, so both cases cost the same.
            self._audit.record(
                AuditAction.LOGIN_FAILED,
                actor_id=None,
                organization_id=user.organization_id if user else None,
                target_type="user",
                target_id=user.id if user else None,
            )
            self._session.commit()
            raise InvalidCredentials

        user = self._users.get_fresh(user.id)
        if user.password_hash != stored_hash or not user.can_sign_in:
            self._session.rollback()
            raise InvalidCredentials

        now = self._clock()
        value = tokens.new_access_token()
        expires_at = now + timedelta(minutes=self._settings.access_token_ttl_minutes)
        self._tokens.delete_expired(now)
        self._tokens.add(
            SessionToken(
                user_id=user.id,
                token_hash=tokens.hash_access_token(value),
                kind=kind,
                created_at=now,
                expires_at=expires_at,
            )
        )
        self._record(AuditAction.LOGIN, user, {"channel": kind})
        self._session.commit()

        self._limiter.reset_prefix(pair_key)
        self._limiter.release(email_key)
        self._limiter.release(ip_key)
        return IssuedToken(value=value, expires_at=expires_at.replace(tzinfo=UTC))

    def authenticate(self, value: str, kind: TokenKind) -> AuthContext:
        record = self._tokens.get_by_hash(tokens.hash_access_token(value), kind)
        user = None
        if record and record.revoked_at is None and record.expires_at > self._clock():
            user = self._users.get_by_id(record.user_id)
        self._session.commit()
        if user is None or not user.can_sign_in:
            raise NotAuthenticated
        return AuthContext(user=user, token_id=record.id)

    def logout(self, token_id: int) -> None:
        token = self._tokens.get(token_id)
        if token is not None and token.revoked_at is None:
            self._tokens.revoke(token_id, self._clock())
            user = self._users.get_by_id(token.user_id)
            self._record(AuditAction.LOGOUT, user, {"channel": token.kind})
        self._session.commit()

    def request_password_reset(self, email: str, ip: str) -> EmailMessage | None:
        """Returns the message to deliver, or None when there is no active account."""
        self._throttle(
            [
                (("reset-request-email", email), self._settings.recovery_max_requests),
                (("reset-request-ip", ip), self._settings.recovery_max_requests_per_ip),
            ]
        )
        code = tokens.new_recovery_code()
        user = self._users.get_by_email(email)
        user_id = user.id if user else 0
        code_hash = tokens.hash_recovery_code(self._secret_key, user_id, code)
        if user is None or not user.can_sign_in:
            self._session.commit()
            return None

        now = self._clock()
        ttl = self._settings.recovery_code_ttl_minutes
        self._codes.invalidate_all(user.id, now)
        self._codes.add(
            RecoveryCode(
                user_id=user.id,
                code_hash=code_hash,
                created_at=now,
                expires_at=now + timedelta(minutes=ttl),
            )
        )
        self._session.commit()
        return EmailMessage(
            to=email,
            subject="Código de recuperación de TicketFlow",
            body=f"Tu código de recuperación es {code}. Caduca en {ttl} minutos.",
            code=code,
        )

    def reset_password(self, email: str, code: str, new_password: str, ip: str) -> None:
        self._throttle(
            [
                (("reset-confirm-email", email), self._settings.login_max_attempts_per_email),
                (("reset-confirm-ip", ip), self._settings.login_max_attempts_per_ip),
            ]
        )
        # Checks that need no account data come first, so they reveal nothing.
        self._check_password(new_password, email)
        new_hash = self._passwords.hash(new_password)

        now = self._clock()
        max_attempts = self._settings.recovery_code_max_attempts
        user = self._users.get_by_email(email)
        record = self._codes.latest_unused(user.id) if user else None
        submitted = tokens.hash_recovery_code(self._secret_key, user.id if user else 0, code)
        expected = record.code_hash if record else "0" * len(submitted)
        matches = hmac.compare_digest(expected, submitted)

        if (
            record is None
            or not user.can_sign_in
            or record.expires_at <= now
            or record.failed_attempts >= max_attempts
            or not matches
        ):
            if record is not None:
                self._codes.register_failure(record.id)
            self._session.commit()
            raise InvalidRecoveryCode

        # The name is only checked once the caller has proved control of the mailbox.
        # A rejected password leaves the code usable.
        try:
            self._check_password(new_password, email, user.name)
        except WeakPassword:
            self._session.rollback()
            raise

        if not self._codes.consume(record.id, now, max_attempts):
            self._session.rollback()
            raise InvalidRecoveryCode
        user.password_hash = new_hash
        self._tokens.revoke_all_for_user(user.id, now)
        self._record(AuditAction.PASSWORD_RESET, user)
        self._session.commit()
        self._limiter.reset_prefix(("login-pair", email))
        self._limiter.reset_prefix(("login-email", email))

    def _record(self, action: AuditAction, user: User, changes: dict | None = None) -> None:
        self._audit.record(
            action,
            actor_id=user.id,
            organization_id=user.organization_id,
            target_type="user",
            target_id=user.id,
            changes=changes,
        )

    @property
    def _secret_key(self) -> str:
        return self._settings.secret_key.get_secret_value()

    def _throttle(self, rules) -> None:
        retry_after = self._limiter.acquire(rules)
        if retry_after is not None:
            raise TooManyAttempts(retry_after)

    def _check_password(self, password: str, email: str, name: str = "") -> None:
        problems = password_problems(
            password, min_length=self._settings.password_min_length, email=email, name=name
        )
        if problems:
            raise WeakPassword(problems)
