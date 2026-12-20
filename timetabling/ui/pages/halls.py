"""Examination halls page: list, add, edit, delete."""

from __future__ import annotations

import streamlit as st

from ...models import Hall, PowerStatus
from ...services import halls as hall_service
from ...services import statistics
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

POWER_STATUSES = list(PowerStatus)
POWER_STATUS_LABELS = {
    PowerStatus.RELIABLE: "Reliable",
    PowerStatus.UNRELIABLE: "Unreliable",
    PowerStatus.BACKUP: "Backup",
    PowerStatus.NONE: "None",
}


def render() -> None:
    page_header(
        "Examination Halls",
        "Add venues and manage their capacity and baseline power status. A hall used by a "
        "saved timetable cannot be deleted.",
    )
    show_flash()

    with st.expander("Add a hall"):
        with st.form("add_hall", clear_on_submit=True):
            left, middle, right = st.columns([2, 1, 1])
            new_name = left.text_input(
                "Hall name", placeholder="Main Hall", key="add_hall_name"
            )
            new_capacity = middle.number_input(
                "Capacity", min_value=1, step=1, value=50, key="add_hall_capacity"
            )
            new_power = right.selectbox(
                "Default power status",
                options=POWER_STATUSES,
                index=POWER_STATUSES.index(PowerStatus.UNRELIABLE),
                format_func=lambda status: POWER_STATUS_LABELS[status],
                key="add_hall_power",
            )
            submitted = st.form_submit_button("Add hall")
        if submitted:
            try:
                with session_scope() as session:
                    hall = hall_service.create_hall(
                        session,
                        new_name,
                        int(new_capacity),
                        default_power_status=new_power,
                    )
                    created_name = hall.hall_name
            except USER_ERRORS as exc:
                st.error(user_message(exc))
            else:
                flash_success(f"Hall {created_name} created.")
                st.rerun()

    with session_scope() as session:
        halls = hall_service.list_halls(session)
        hall_ids = {hall.hall_name: hall.id for hall in halls}
        schedule_counts = {
            hall.id: statistics.schedule_count_for_hall(session, hall) for hall in halls
        }

    st.subheader("Halls")
    st.caption(f"{len(halls)} hall(s).")
    show_table(
        [
            {
                "Hall": hall.hall_name,
                "Capacity": hall.capacity,
                "Default power status": POWER_STATUS_LABELS[hall.default_power_status],
                "Saved exam schedules": schedule_counts.get(hall.id, 0),
            }
            for hall in halls
        ]
    )

    if not halls:
        return

    st.divider()
    st.subheader("Manage a hall")
    selected_name = st.selectbox(
        "Hall", options=list(hall_ids), key="hall_manage"
    )
    with session_scope() as session:
        hall = session.get(Hall, hall_ids[selected_name])
        if hall is None:
            st.warning("That hall no longer exists. Refresh the page.")
            return
        hall_pk = hall.id
        current_name = hall.hall_name
        current_capacity = hall.capacity
        current_power = hall.default_power_status
        schedule_count = statistics.schedule_count_for_hall(session, hall)

    st.write(f"**{current_name}** - capacity {current_capacity}")
    if schedule_count:
        st.caption(f"Used by {schedule_count} saved exam schedule(s).")

    edit_col, delete_col = st.columns(2)

    with edit_col:
        st.markdown("**Edit hall**")
        with st.form(f"edit_hall_{hall_pk}"):
            edited_name = st.text_input(
                "Hall name", value=current_name, key=f"edit_hall_name_{hall_pk}"
            )
            edited_capacity = st.number_input(
                "Capacity",
                min_value=1,
                step=1,
                value=int(current_capacity),
                key=f"edit_hall_capacity_{hall_pk}",
            )
            edited_power = st.selectbox(
                "Default power status",
                options=POWER_STATUSES,
                index=POWER_STATUSES.index(current_power),
                format_func=lambda status: POWER_STATUS_LABELS[status],
                key=f"edit_hall_power_{hall_pk}",
            )
            if st.form_submit_button("Save changes"):
                try:
                    with session_scope() as session:
                        target = session.get(Hall, hall_pk)
                        if target is None:
                            raise ValueError("That hall no longer exists.")
                        hall_service.update_hall(
                            session,
                            target,
                            hall_name=edited_name,
                            capacity=int(edited_capacity),
                            default_power_status=edited_power,
                        )
                except USER_ERRORS as exc:
                    st.error(user_message(exc))
                else:
                    flash_success(f"Hall {edited_name.strip()} updated.")
                    st.rerun()

    with delete_col:
        st.markdown("**Delete hall**")
        st.caption("A hall referenced by a saved timetable cannot be deleted.")
        if st.button("Delete this hall", key="request_delete_hall"):
            st.session_state["confirm_hall_delete"] = hall_pk

        def _delete(session) -> None:
            target = session.get(Hall, hall_pk)
            if target is not None:
                hall_service.delete_hall(session, target)

        confirm_delete(
            state_key="confirm_hall_delete",
            record_id=hall_pk,
            prompt=(
                f"Delete {current_name} (capacity {current_capacity})? This cannot be undone."
            ),
            action=_delete,
            success_message=f"Hall {current_name} deleted.",
        )
