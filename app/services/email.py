import logging
import threading
from dataclasses import dataclass, field
from typing import Protocol

from app.logs import log_event


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    body: str = field(repr=False)
    code: str | None = field(default=None, repr=False)
    link: str | None = field(default=None, repr=False)


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class SafeEmailSender:
    """A failed delivery is logged and never breaks the operation that caused it."""

    def __init__(self, inner: EmailSender) -> None:
        self._inner = inner

    def send(self, message: EmailMessage) -> None:
        try:
            self._inner.send(message)
        except Exception as error:
            log_event("email_failed", logging.ERROR, recipient=message.to, error=error)
        else:
            log_event("email_sent", recipient=message.to)


class InMemoryEmailSender:
    """Keeps sent messages in memory so tests can read them."""

    def __init__(self) -> None:
        self._messages: list[EmailMessage] = []
        self._lock = threading.Lock()

    def send(self, message: EmailMessage) -> None:
        with self._lock:
            self._messages.append(message)

    def messages_to(self, address: str) -> list[EmailMessage]:
        with self._lock:
            return [message for message in self._messages if message.to == address]
