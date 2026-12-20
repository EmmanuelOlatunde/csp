"""Small shared UI helpers.

Three concerns live here so pages stay readable:

* **Flash messages** survive Streamlit's rerun: a page stores a message, calls
  ``st.rerun()``, and the next run displays it.
* **Error translation** turns domain/database exceptions into a sentence a
  non-technical administrator can act on.
* **Destructive-action confirmation** is one reusable two-step widget instead
  of being re-implemented on every page.
"""

from __future__ import annotations

from typing import Callable

import pandas as pd
import streamlit as st
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..domain import HistoricalRecordError
from .db import session_scope

# Errors we can explain to a user. Anything else is a bug and should surface
# as a Streamlit exception page rather than being hidden.
USER_ERRORS = (ValueError, HistoricalRecordError, IntegrityError)


def page_header(title: str, subtitle: str) -> None:
    st.title(title)
    st.caption(subtitle)


def flash_success(message: str) -> None:
    st.session_state["_flash"] = ("success", message)


def flash_error(message: str) -> None:
    st.session_state["_flash"] = ("error", message)


def show_flash() -> None:
    """Display and clear the message stored by the previous action."""
    kind, message = st.session_state.pop("_flash", (None, None))
    if message:
        getattr(st, kind)(message)


def user_message(exc: Exception) -> str:
    if isinstance(exc, IntegrityError):
        return (
            "The database rejected this change because it would break a "
            "uniqueness or reference rule."
        )
    return str(exc)


def show_table(rows: list[dict]) -> None:
    """Render a list of dictionaries as a read-only table."""
    if not rows:
        st.info("No records to display.")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def confirm_delete(
    *,
    state_key: str,
    record_id: int,
    prompt: str,
    action: Callable[[Session], None],
    success_message: str,
) -> None:
    """Render the second step of a delete confirmation.

    A page's "Delete" button only stores ``record_id`` in
    ``st.session_state[state_key]``. This helper notices that and shows the
    warning with Confirm/Cancel buttons. ``action`` receives an open session.
    """
    if st.session_state.get(state_key) != record_id:
        return

    st.warning(prompt)
    confirm_col, cancel_col = st.columns(2)

    if confirm_col.button("Yes, delete", key=f"{state_key}_confirm", type="primary"):
        try:
            with session_scope() as session:
                action(session)
        except USER_ERRORS as exc:
            st.error(user_message(exc))
            st.session_state.pop(state_key, None)
        else:
            st.session_state.pop(state_key, None)
            flash_success(success_message)
            st.rerun()

    if cancel_col.button("Cancel", key=f"{state_key}_cancel"):
        st.session_state.pop(state_key, None)
        st.rerun()
