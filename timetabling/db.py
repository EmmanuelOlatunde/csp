"""Database configuration: engine, session factory and the declarative Base.

Three ideas are enough to understand this file:

1. ``Engine``      - the connection pool to the database file.
2. ``Session``     - a unit of work: add/change objects, then commit or roll back.
3. ``Base``        - the parent class of every ORM model (the table definitions).

SQLite specifics handled here
-----------------------------
* **Foreign keys are OFF by default in SQLite.** Without the PRAGMA below,
  ``ON DELETE CASCADE`` and ``ON DELETE RESTRICT`` would be silently ignored.
  Every new connection therefore turns enforcement on.
* **Constraint names** come from ``NAMING_CONVENTION``. SQLite cannot ALTER a
  constraint in place, so future migrations rebuild tables ("batch mode").
  Predictable names are what make that possible.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import Settings, get_settings

# Stable names for every constraint: ix_/uq_/ck_/fk_/pk_<table>_<detail>.
# Alembic and SQLite batch migrations rely on these names being deterministic.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Parent class of every model. Holds the shared table metadata."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    """Turn on foreign-key enforcement for one SQLite connection."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def build_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Create an Engine for ``database_url``.

    ``echo=True`` prints every SQL statement, which is a good way to learn
    what the ORM is actually doing.
    """
    engine = create_engine(database_url, echo=echo, future=True)

    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)

    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create the factory that produces Session objects bound to ``engine``.

    ``expire_on_commit=False`` keeps attribute values readable after a commit,
    which avoids surprising ``DetachedInstanceError`` messages in scripts.
    """
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def ensure_database_directory(database_url: str) -> None:
    """Create the folder that will hold the SQLite file, if needed.

    Alembic and the application both call this before opening a connection,
    so a fresh checkout works without a manual ``mkdir data``.
    """
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        return
    if not url.database or url.database == ":memory:":
        return
    Path(url.database).expanduser().parent.mkdir(parents=True, exist_ok=True)


def open_database(settings: Settings | None = None) -> tuple[Engine, sessionmaker[Session]]:
    """Convenience helper used by the scripts and the tests."""
    settings = settings or get_settings()
    ensure_database_directory(settings.database_url)
    engine = build_engine(settings.database_url)
    return engine, build_session_factory(engine)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Commit on success, roll back on error, always close the session.

    Service functions never commit. The caller decides when a unit of work is
    finished, which keeps transactions easy to reason about.
    """
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
