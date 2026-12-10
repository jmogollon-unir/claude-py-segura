import unicodedata

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool


def _casefold(value: str | None) -> str | None:
    """SQLite only ignores case for ASCII; this also matches "Á" with "á"."""
    return None if value is None else unicodedata.normalize("NFC", value).casefold()


def create_db_engine() -> Engine:
    """In-memory SQLite backed by exactly one connection.

    The database lives as long as that connection. A pool of size one hands it to a
    single transaction at a time, so concurrent requests cannot commit or roll back
    each other's work.
    """
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        hide_parameters=True,
    )

    @event.listens_for(engine, "connect")
    def _configure(dbapi_connection, _record) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
        dbapi_connection.create_function("casefold", 1, _casefold, deterministic=True)

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
