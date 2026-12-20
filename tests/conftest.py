"""Shared pytest fixtures.

Database setup is done once per test session ("templates"), then every test
gets its own fresh copy of the template file in pytest's temporary directory.
Tests therefore cannot influence each other and never touch the development
database.

The schema here is created with ``Base.metadata.create_all`` for speed.
``tests/test_migrations.py`` separately proves that the Alembic migration
creates the same schema.
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest

from timetabling import models  # noqa: F401  (importing registers the tables)
from timetabling.db import Base, build_engine, build_session_factory
from timetabling.seed import seed_database

# A fixed Monday. Tests pass it explicitly so they are independent of today's date.
TEST_START_DATE = date(2026, 1, 5)


def _url(path: Path) -> str:
    return f"sqlite+pysqlite:///{path}"


@pytest.fixture(scope="session")
def empty_template(tmp_path_factory) -> Path:
    """A migrated (empty) database, built once for the whole test session."""
    path = tmp_path_factory.mktemp("templates") / "empty.db"
    engine = build_engine(_url(path))
    Base.metadata.create_all(engine)
    engine.dispose()
    return path


@pytest.fixture(scope="session")
def seeded_template(empty_template, tmp_path_factory) -> Path:
    """An empty database with the initial synthetic dataset, built once."""
    path = tmp_path_factory.mktemp("templates") / "seeded.db"
    shutil.copyfile(empty_template, path)

    engine = build_engine(_url(path))
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        seed_database(session, start_date=TEST_START_DATE)
        session.commit()
    engine.dispose()
    return path


def _engine_from_copy(template: Path, target: Path):
    shutil.copyfile(template, target)
    return build_engine(_url(target))


@pytest.fixture()
def engine(empty_template, tmp_path):
    """A private copy of the empty database."""
    engine = _engine_from_copy(empty_template, tmp_path / "test.db")
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def session_factory(engine):
    return build_session_factory(engine)


@pytest.fixture()
def session(session_factory):
    """An open session on an empty private database."""
    with session_factory() as session:
        yield session


@pytest.fixture()
def seeded(seeded_template, tmp_path):
    """An open session on a private copy of the fully seeded database."""
    engine = _engine_from_copy(seeded_template, tmp_path / "seeded.db")
    try:
        with build_session_factory(engine)() as session:
            yield session
    finally:
        engine.dispose()
