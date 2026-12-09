from collections.abc import Callable
from datetime import UTC, datetime

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """Naive UTC timestamp, the representation stored in SQLite."""
    return datetime.now(UTC).replace(tzinfo=None)
