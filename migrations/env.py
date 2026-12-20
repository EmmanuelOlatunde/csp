"""Alembic environment.

The database URL is resolved in this order:

1. ``config.attributes["sqlalchemy_url"]`` - set programmatically by
   ``scripts/init_db.py`` and by the migration test.
2. ``timetabling.config.get_settings()`` - environment variables, then the
   default development path.

Nothing here reads a URL from alembic.ini, so the application configuration
stays the single source of truth.

``render_as_batch=True`` matters on SQLite: it cannot ALTER a constraint in
place, so future migrations will copy-and-swap the table instead. This is why
every constraint in ``models.py`` has a deterministic name.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine

from timetabling import models  # noqa: F401  (importing registers all tables)
from timetabling.config import get_settings
from timetabling.db import Base, ensure_database_directory

config = context.config
target_metadata = Base.metadata


def resolve_database_url() -> str:
    override = config.attributes.get("sqlalchemy_url")
    if override:
        return override
    return get_settings().database_url


def run_migrations_offline() -> None:
    """Generate SQL without connecting (``alembic upgrade head --sql``)."""
    context.configure(
        url=resolve_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect and apply the migrations."""
    database_url = resolve_database_url()
    ensure_database_directory(database_url)

    # SQLite batch migrations rebuild referenced tables by dropping the old
    # table and renaming a copy into its place. With foreign-key enforcement
    # ON, dropping that parent table would cascade-delete child rows (for
    # example, all registrations). SQLite defaults foreign keys OFF, so the
    # migration engine intentionally does not turn them on; the application
    # engine still enforces them, and tests run PRAGMA foreign_key_check after
    # upgrading.
    engine = create_engine(database_url, future=True)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
