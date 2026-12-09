from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Invitation


class InvitationRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, invitation: Invitation) -> None:
        self._session.add(invitation)

    def get_by_hash(self, token_hash: str) -> Invitation | None:
        return self._session.scalar(
            select(Invitation).where(Invitation.token_hash == token_hash)
        )

    def consume(self, invitation_id: int, now: datetime) -> bool:
        """Marks the invitation as used only if it still is pending. True when this call won."""
        result = self._session.execute(
            update(Invitation)
            .where(
                Invitation.id == invitation_id,
                Invitation.used_at.is_(None),
                Invitation.revoked_at.is_(None),
                Invitation.expires_at > now,
            )
            .values(used_at=now)
        )
        return result.rowcount == 1

    def revoke_for_email(self, organization_id: int, email: str, now: datetime) -> None:
        self._revoke(
            now, Invitation.organization_id == organization_id, Invitation.email == email
        )

    def revoke_by_inviter(self, user_id: int, now: datetime) -> None:
        self._revoke(now, Invitation.invited_by_id == user_id)

    def revoke_for_organization(self, organization_id: int, now: datetime) -> None:
        self._revoke(now, Invitation.organization_id == organization_id)

    def _revoke(self, now: datetime, *conditions) -> None:
        self._session.execute(
            update(Invitation)
            .where(*conditions, Invitation.used_at.is_(None), Invitation.revoked_at.is_(None))
            .values(revoked_at=now)
        )
