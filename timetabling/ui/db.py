"""Database access for the Streamlit pages.

Streamlit reruns a page script top to bottom on every interaction. Two rules
keep that predictable:

1. The engine and session factory are created once per server process and
   cached with ``st.cache_resource``.
2. Each page opens a short-lived session with ``session_scope()``: commit on
   success, roll back on error, always close.

Pages therefore never hold a transaction open while a user is looking at the
screen, and every figure they show is read fresh from the database.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import streamlit as st
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from ..db import open_database


@st.cache_resource(show_spinner=False)
def _database():
    """Engine + session factory, created once for this Streamlit process."""
    return open_database()


@contextmanager
def session_scope() -> Iterator[Session]:
    """A short database transaction for one page action or read."""
    _, session_factory = _database()
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def database_is_ready() -> bool:
    """True when the migrated tables exist (i.e. ``scripts/init_db.py`` has run)."""
    engine, _ = _database()
    inspector = inspect(engine)
    return inspector.has_table("students") and inspector.has_table("invigilators")
