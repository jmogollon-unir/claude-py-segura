from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import RecoveryCode, SessionToken, TokenKind


class SessionTokenRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, token: SessionToken) -> None:
        self._session.add(token)

    def get(self, token_id: int) -> SessionToken | None:
        return self._session.get(SessionToken, token_id)

    def get_by_hash(self, token_hash: str, kind: TokenKind) -> SessionToken | None:
        return self._session.scalar(
            select(SessionToken).where(
                SessionToken.token_hash == token_hash, SessionToken.kind == kind
            )
        )

    def revoke(self, token_id: int, now: datetime) -> None:
        self._session.execute(
            update(SessionToken)
            .where(SessionToken.id == token_id, SessionToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    def revoke_all_for_user(self, user_id: int, now: datetime) -> None:
        self._session.execute(
            update(SessionToken)
            .where(SessionToken.user_id == user_id, SessionToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

    def delete_expired(self, now: datetime) -> None:
        self._session.execute(delete(SessionToken).where(SessionToken.expires_at <= now))


class RecoveryCodeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, code: RecoveryCode) -> None:
        self._session.add(code)

    def latest_unused(self, user_id: int) -> RecoveryCode | None:
        return self._session.scalar(
            select(RecoveryCode)
            .where(RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None))
            .order_by(RecoveryCode.id.desc())
            .limit(1)
        )

    def invalidate_all(self, user_id: int, now: datetime) -> None:
        self._session.execute(
            update(RecoveryCode)
            .where(RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None))
            .values(used_at=now)
        )

    def register_failure(self, code_id: int) -> None:
        self._session.execute(
            update(RecoveryCode)
            .where(RecoveryCode.id == code_id)
            .values(failed_attempts=RecoveryCode.failed_attempts + 1)
        )

    def consume(self, code_id: int, now: datetime, max_attempts: int) -> bool:
        """Marks the code as used only if it still is unused. True when this call won."""
        result = self._session.execute(
            update(RecoveryCode)
            .where(
                RecoveryCode.id == code_id,
                RecoveryCode.used_at.is_(None),
                RecoveryCode.expires_at > now,
                RecoveryCode.failed_attempts < max_attempts,
            )
            .values(used_at=now)
        )
        return result.rowcount == 1
