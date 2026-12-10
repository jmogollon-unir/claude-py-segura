from sqlalchemy.orm import Session

from app.clock import Clock
from app.models import Notification, NotificationKind, User
from app.repositories.audit import NotificationRepository
from app.services.access import current_actor, transaction
from app.services.email import EmailMessage, EmailSender


class Notifier:
    """Stores notifications in the caller's transaction and mails them after it commits.

    Texts carry identifiers and states only: never titles, descriptions or names.
    """

    def __init__(self, session: Session, clock: Clock, sender: EmailSender | None = None):
        self._repository = NotificationRepository(session)
        self._clock = clock
        self._sender = sender
        self._outbox: list[EmailMessage] = []

    def record(
        self,
        user_id: int,
        kind: NotificationKind,
        message: str,
        ticket_id: int | None = None,
    ) -> None:
        self._repository.add(
            Notification(
                user_id=user_id,
                kind=kind,
                message=message,
                ticket_id=ticket_id,
                created_at=self._clock(),
            )
        )

    def notify(
        self,
        user: User,
        kind: NotificationKind,
        subject: str,
        message: str,
        ticket_id: int | None = None,
    ) -> None:
        self.record(user.id, kind, message, ticket_id)
        self._outbox.append(
            EmailMessage(
                to=user.email,
                subject=subject,
                body=f"{message} Inicia sesión en TicketFlow para ver los detalles.",
            )
        )

    def deliver(self) -> None:
        messages, self._outbox = self._outbox, []
        for message in messages:
            self._sender.send(message)


class NotificationService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._notifications = NotificationRepository(session)

    def mine(self, actor_id: int, page: int, page_size: int) -> tuple[list[Notification], int]:
        with transaction(self._session):
            actor = current_actor(self._session, actor_id)
            return self._notifications.page_for_user(actor.id, page, page_size)
