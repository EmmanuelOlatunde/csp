"""Power availability page: hall baseline and period-specific overrides."""

from __future__ import annotations

from datetime import time

import streamlit as st

from ...models import ExamPeriod, Hall, PowerStatus
from ...services import halls as hall_service
from ...services import power as power_service
from ..common import (
    USER_ERRORS,
    flash_success,
    page_header,
    show_flash,
    show_table,
    user_message,
)
from ..db import session_scope

POWER_STATUSES = list(PowerStatus)


def render() -> None:
    page_header(
        "Power Availability",
        "Each hall has a baseline status: reliable, unreliable, backup or none. "
        "A period-specific override replaces that baseline for one examination period.",
    )
    show_flash()

    with session_scope() as session:
        halls = hall_service.list_halls(session)
        hall_ids = {hall.hall_name: hall.id for hall in halls}

    if not halls:
        st.info("Add an examination hall first.")
        return

    selected_hall_name = st.selectbox(
        "Hall", options=list(hall_ids), key="power_hall"
    )

    with session_scope() as session:
        hall = session.get(Hall, hall_ids[selected_hall_name])
        if hall is None:
            st.warning("That hall no longer exists. Refresh the page.")
            return
        hall_pk = hall.id
        current_default = hall.default_power_status
        entries = power_service.power_statuses_for_hall(session, hall)
        override_count = sum(1 for entry in entries if entry.is_override)

        power_rows = []
        days_map: dict[int, dict] = {}
        for entry in entries:
            power_rows.append(
                {
                    "Date": entry.exam_day.exam_date.isoformat(),
                    "Period": entry.exam_period.period_number,
                    "Start": _fmt(entry.exam_period.start_time),
                    "End": _fmt(entry.exam_period.end_time),
                    "Effective power": entry.status.value,
                    "Period override": (
                        entry.override_status.value if entry.override_status else "-"
                    ),
                    "Source": "Period override" if entry.is_override else "Hall default",
                }
            )
            day_payload = days_map.setdefault(
                entry.exam_day.id,
                {
                    "id": entry.exam_day.id,
                    "date": entry.exam_day.exam_date.isoformat(),
                    "periods": [],
                },
            )
            day_payload["periods"].append(
                {
                    "id": entry.exam_period.id,
                    "number": entry.exam_period.period_number,
                    "start": entry.exam_period.start_time,
                    "end": entry.exam_period.end_time,
                    "override": entry.override_status,
                }
            )
        days_payload = sorted(days_map.values(), key=lambda item: item["date"])

    st.write(f"**{selected_hall_name}** default power status: **{current_default.value}**")
    st.caption(f"{len(entries)} period(s) configured, with {override_count} period override(s).")

    st.subheader("Hall default power")
    with st.form(f"edit_hall_power_{hall_pk}"):
        chosen_default = st.selectbox(
            "Default power status",
            options=POWER_STATUSES,
            index=POWER_STATUSES.index(current_default),
            format_func=_status_label,
            key=f"power_default_{hall_pk}",
        )
        if st.form_submit_button("Save default status"):
            try:
                with session_scope() as session:
                    target = session.get(Hall, hall_pk)
                    if target is None:
                        raise ValueError("That hall no longer exists.")
                    hall_service.update_hall(
                        session, target, default_power_status=chosen_default
                    )
            except USER_ERRORS as exc:
                st.error(user_message(exc))
            else:
                flash_success(
                    f"{selected_hall_name} default power status set to {chosen_default.value}."
                )
                st.rerun()

    st.subheader("Effective power per period")
    show_table(power_rows)

    if not days_payload:
        st.info("Add examination days and periods first.")
        return

    st.divider()
    st.subheader("Period power override")
    selected_date = st.selectbox(
        "Examination day",
        options=[day["date"] for day in days_payload],
        key="power_day",
    )
    day_payload = next(day for day in days_payload if day["date"] == selected_date)
    period_numbers = [period["number"] for period in day_payload["periods"]]
    selected_period_number = st.selectbox(
        "Period",
        options=period_numbers,
        format_func=lambda number: _period_label(day_payload["periods"], number),
        key=f"power_period_{day_payload['id']}",
    )
    period_payload = next(
        period
        for period in day_payload["periods"]
        if period["number"] == selected_period_number
    )
    initial_status = period_payload["override"] or current_default
    status_key = f"power_override_status_{hall_pk}_{period_payload['id']}"
    chosen_override = st.selectbox(
        "Override status",
        options=POWER_STATUSES,
        index=POWER_STATUSES.index(initial_status),
        format_func=_status_label,
        key=status_key,
    )
    if period_payload["override"] is not None:
        st.caption(
            f"Current override: {period_payload['override'].value}. "
            f"Hall default: {current_default.value}."
        )
    else:
        st.caption(
            f"No override for this period. Hall default {current_default.value} applies."
        )

    save_col, clear_col = st.columns(2)
    if save_col.button("Save power override", key="save_power_override"):
        try:
            with session_scope() as session:
                target_hall = session.get(Hall, hall_pk)
                target_period = session.get(ExamPeriod, period_payload["id"])
                if target_hall is None or target_period is None:
                    raise ValueError("That hall or examination period no longer exists.")
                power_service.set_hall_power_override(
                    session, target_hall, target_period, chosen_override
                )
        except USER_ERRORS as exc:
            st.error(user_message(exc))
        else:
            flash_success(
                f"{selected_hall_name} period {selected_period_number} on {selected_date} "
                f"power override set to {chosen_override.value}."
            )
            st.rerun()

    if clear_col.button(
        "Clear override",
        key="clear_power_override",
        disabled=period_payload["override"] is None,
    ):
        try:
            with session_scope() as session:
                target_hall = session.get(Hall, hall_pk)
                target_period = session.get(ExamPeriod, period_payload["id"])
                if target_hall is None or target_period is None:
                    raise ValueError("That hall or examination period no longer exists.")
                cleared = power_service.clear_hall_power_override(
                    session, target_hall, target_period
                )
                if not cleared:
                    raise ValueError("No period override exists for that hall and period.")
        except USER_ERRORS as exc:
            st.error(user_message(exc))
        else:
            st.session_state.pop(status_key, None)
            flash_success(
                f"Power override cleared for {selected_hall_name} period "
                f"{selected_period_number} on {selected_date}."
            )
            st.rerun()


def _status_label(status: PowerStatus) -> str:
    return status.value.replace("_", " ").capitalize()


def _period_label(periods: list[dict], number: int) -> str:
    period = next(item for item in periods if item["number"] == number)
    return f"Period {number} ({_fmt(period['start'])}-{_fmt(period['end'])})"


def _fmt(value: time) -> str:
    return value.strftime("%H:%M")
