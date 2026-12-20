"""Invigilator availability page: explicit period-by-period availability."""

from __future__ import annotations

from datetime import time

import streamlit as st

from ...models import ExamDay, Invigilator
from ...services import exam_calendar
from ...services import invigilators as invigilator_service
from ..common import (
    USER_ERRORS,
    flash_success,
    page_header,
    show_flash,
    show_table,
    user_message,
)
from ..db import session_scope


def render() -> None:
    page_header(
        "Invigilator Availability",
        "Availability is explicit: only checked periods are available for supervision. "
        "Unchecked periods are unavailable; each examination day is saved separately.",
    )
    show_flash()

    with session_scope() as session:
        query = st.text_input(
            "Find an invigilator",
            placeholder="Search by staff ID or name",
            key="availability_invigilator_search",
        )
        invigilators = invigilator_service.search_invigilators(session, query)

    if not invigilators:
        st.info("No invigilator matches that search.")
        return

    selected_staff_id = st.selectbox(
        "Invigilator",
        options=[invigilator.staff_id for invigilator in invigilators],
        format_func=lambda staff_id: next(
            f"{invigilator.staff_id} - {invigilator.full_name}"
            for invigilator in invigilators
            if invigilator.staff_id == staff_id
        ),
        key="availability_invigilator",
    )

    with session_scope() as session:
        invigilator = invigilator_service.find_invigilator(session, selected_staff_id)
        if invigilator is None:
            st.warning("That invigilator no longer exists. Refresh the page.")
            return
        invigilator_pk = invigilator.id
        available_ids = {
            period.id
            for period in invigilator_service.available_periods_for_invigilator(
                session, invigilator
            )
        }
        days = exam_calendar.list_exam_days(session)
        total_periods = sum(len(day.periods) for day in days)
        availability_rows = []
        days_payload = []
        for day in days:
            periods = sorted(day.periods, key=lambda item: item.period_number)
            payload_periods = []
            for period in periods:
                is_available = period.id in available_ids
                availability_rows.append(
                    {
                        "Date": day.exam_date.isoformat(),
                        "Period": period.period_number,
                        "Start": _fmt(period.start_time),
                        "End": _fmt(period.end_time),
                        "Availability": "Available" if is_available else "Unavailable",
                    }
                )
                payload_periods.append(
                    {
                        "id": period.id,
                        "number": period.period_number,
                        "start": period.start_time,
                        "end": period.end_time,
                        "available": is_available,
                    }
                )
            days_payload.append(
                {
                    "id": day.id,
                    "date": day.exam_date.isoformat(),
                    "periods": payload_periods,
                }
            )

    st.write(
        f"**{selected_staff_id}** is available for {len(available_ids)} of "
        f"{total_periods} examination period(s)."
    )

    st.subheader("All examination periods")
    show_table(availability_rows)

    if not days_payload or total_periods == 0:
        st.info("Add examination days and periods first.")
        return

    st.divider()
    st.subheader("Set availability for a day")
    selected_date = st.selectbox(
        "Examination day",
        options=[day["date"] for day in days_payload],
        key="availability_day",
    )
    day_payload = next(day for day in days_payload if day["date"] == selected_date)
    period_options = [period["number"] for period in day_payload["periods"]]
    default_selected = [
        period["number"] for period in day_payload["periods"] if period["available"]
    ]

    chosen_periods = st.multiselect(
        "Available periods on this day",
        options=period_options,
        default=default_selected,
        format_func=lambda number: _period_label(day_payload["periods"], number),
        key=f"availability_periods_{invigilator_pk}_{day_payload['id']}",
    )
    if st.button("Save availability for day", key="save_availability"):
        try:
            with session_scope() as session:
                target_invigilator = session.get(Invigilator, invigilator_pk)
                target_day = session.get(ExamDay, day_payload["id"])
                if target_invigilator is None or target_day is None:
                    raise ValueError("That invigilator or examination day no longer exists.")
                saved = invigilator_service.set_day_availability(
                    session, target_invigilator, target_day, chosen_periods
                )
        except USER_ERRORS as exc:
            st.error(user_message(exc))
        else:
            flash_success(
                f"Availability for {selected_staff_id} on {selected_date} saved "
                f"({len(saved)} available period(s))."
            )
            st.rerun()


def _period_label(periods: list[dict], number: int) -> str:
    period = next(item for item in periods if item["number"] == number)
    return f"Period {number} ({_fmt(period['start'])}-{_fmt(period['end'])})"


def _fmt(value: time) -> str:
    return value.strftime("%H:%M")
