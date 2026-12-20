"""Invigilators page: search, add, edit, delete and inspect assignments."""

from __future__ import annotations

import streamlit as st

from ...models import Invigilator
from ...services import invigilators as invigilator_service
from ..common import (
    USER_ERRORS,
    confirm_delete,
    flash_success,
    page_header,
    show_flash,
    show_table,
    user_message,
)
from ..db import session_scope


def render() -> None:
    page_header(
        "Invigilators",
        "Staff who may supervise examinations. Availability is recorded separately "
        "and an invigilator already assigned to a saved timetable is protected from deletion.",
    )
    show_flash()

    with st.expander("Add an invigilator"):
        with st.form("add_invigilator", clear_on_submit=True):
            left, right = st.columns([1, 2])
            new_staff_id = left.text_input(
                "Staff ID", placeholder="INV013", key="add_invigilator_staff_id"
            )
            new_full_name = right.text_input(
                "Full name", placeholder="Full name", key="add_invigilator_full_name"
            )
            submitted = st.form_submit_button("Add invigilator")
        if submitted:
            try:
                with session_scope() as session:
                    invigilator = invigilator_service.create_invigilator(
                        session, new_staff_id, new_full_name
                    )
                    created_staff_id = invigilator.staff_id
            except USER_ERRORS as exc:
                st.error(user_message(exc))
            else:
                flash_success(f"Invigilator {created_staff_id} created.")
                st.rerun()

    st.subheader("Find invigilators")
    query = st.text_input(
        "Search by staff ID or full name",
        placeholder="e.g. INV001 or Okafor",
        key="invigilator_search",
    )

    with session_scope() as session:
        invigilators = invigilator_service.search_invigilators(session, query)
        counts = {
            invigilator.id: (
                invigilator_service.availability_count_for_invigilator(session, invigilator),
                invigilator_service.assignment_count_for_invigilator(session, invigilator),
            )
            for invigilator in invigilators
        }

    st.caption(f"{len(invigilators)} invigilator(s) shown.")
    show_table(
        [
            {
                "Staff ID": invigilator.staff_id,
                "Full name": invigilator.full_name,
                "Available periods": counts.get(invigilator.id, (0, 0))[0],
                "Saved exam assignments": counts.get(invigilator.id, (0, 0))[1],
            }
            for invigilator in invigilators
        ]
    )

    if not invigilators:
        return

    st.divider()
    st.subheader("Manage an invigilator")
    selected_staff_id = st.selectbox(
        "Invigilator",
        options=[invigilator.staff_id for invigilator in invigilators],
        format_func=lambda staff_id: next(
            f"{invigilator.staff_id} - {invigilator.full_name}"
            for invigilator in invigilators
            if invigilator.staff_id == staff_id
        ),
        key="invigilator_manage",
    )

    with session_scope() as session:
        invigilator = invigilator_service.find_invigilator(session, selected_staff_id)
        if invigilator is None:
            st.warning("That invigilator no longer exists. Refresh the page.")
            return
        invigilator_pk = invigilator.id
        current_staff_id = invigilator.staff_id
        current_full_name = invigilator.full_name
        available_count = invigilator_service.availability_count_for_invigilator(
            session, invigilator
        )
        assignment_count = invigilator_service.assignment_count_for_invigilator(
            session, invigilator
        )

    st.write(f"**{current_staff_id}** - {current_full_name}")
    st.caption(
        f"Available for {available_count} period(s); assigned to {assignment_count} saved "
        "exam schedule(s). Use Invigilator Availability to change the periods."
    )

    edit_col, delete_col = st.columns(2)

    with edit_col:
        st.markdown("**Edit invigilator**")
        with st.form(f"edit_invigilator_{invigilator_pk}"):
            edited_staff_id = st.text_input(
                "Staff ID", value=current_staff_id, key=f"edit_staff_id_{invigilator_pk}"
            )
            edited_full_name = st.text_input(
                "Full name", value=current_full_name, key=f"edit_full_name_{invigilator_pk}"
            )
            if st.form_submit_button("Save changes"):
                try:
                    with session_scope() as session:
                        target = session.get(Invigilator, invigilator_pk)
                        if target is None:
                            raise ValueError("That invigilator no longer exists.")
                        invigilator_service.update_invigilator(
                            session,
                            target,
                            staff_id=edited_staff_id,
                            full_name=edited_full_name,
                        )
                except USER_ERRORS as exc:
                    st.error(user_message(exc))
                else:
                    flash_success(f"Invigilator {edited_staff_id.strip()} updated.")
                    st.rerun()

    with delete_col:
        st.markdown("**Delete invigilator**")
        st.caption(
            "Availability records are removed with the invigilator. A record used by a saved "
            "timetable cannot be deleted."
        )
        if st.button("Delete this invigilator", key="request_delete_invigilator"):
            st.session_state["confirm_invigilator_delete"] = invigilator_pk

        def _delete(session) -> None:
            target = session.get(Invigilator, invigilator_pk)
            if target is not None:
                invigilator_service.delete_invigilator(session, target)

        confirm_delete(
            state_key="confirm_invigilator_delete",
            record_id=invigilator_pk,
            prompt=(
                f"Delete {current_staff_id} - {current_full_name} and their "
                f"{available_count} availability record(s)? This cannot be undone."
            ),
            action=_delete,
            success_message=f"Invigilator {current_staff_id} deleted.",
        )
