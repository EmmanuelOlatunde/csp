"""Examination calendar page: days, periods and period times."""

from __future__ import annotations

from datetime import date, time

import streamlit as st

from ...config import get_settings
from ...models import ExamDay, ExamPeriod
from ...services import exam_calendar as calendar_service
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


def render() -> None:
    page_header(
        "Examination Calendar",
        "Each examination day owns its own periods, so different days can have "
        "different numbers of periods. Periods used by a saved timetable are protected.",
    )
    show_flash()
    default_periods = get_settings().default_periods_per_day

    with st.expander("Add an examination day"):
        with st.form("add_exam_day", clear_on_submit=True):
            left, right = st.columns([2, 1])
            new_date = left.date_input("Examination date", value=date.today())
            new_periods = right.number_input(
                "Periods for this day", min_value=1, step=1, value=int(default_periods)
            )
            submitted = st.form_submit_button("Add examination day")
        if submitted:
            try:
                with session_scope() as session:
                    calendar_service.create_exam_day(
                        session, new_date, periods_per_day=int(new_periods)
                    )
            except USER_ERRORS as exc:
                st.error(user_message(exc))
            else:
                flash_success(
                    f"Examination day {new_date.isoformat()} created with "
                    f"{int(new_periods)} period(s)."
                )
                st.rerun()

    with session_scope() as session:
        exam_days = calendar_service.list_exam_days(session)
        day_ids = {day.exam_date.isoformat(): day.id for day in exam_days}
        day_rows = [
            {
                "Date": day.exam_date.isoformat(),
                "Periods": len(day.periods),
                "Period times": ", ".join(
                    f"P{period.period_number} {_fmt(period.start_time)}-{_fmt(period.end_time)}"
                    for period in sorted(day.periods, key=lambda p: p.period_number)
                ),
            }
            for day in exam_days
        ]

    st.subheader("Examination days")
    st.caption(f"{len(exam_days)} day(s).")
    show_table(day_rows)

    if not exam_days:
        return

    st.divider()
    selected_date = st.selectbox(
        "Examination day", options=[day.exam_date.isoformat() for day in exam_days],
        key="calendar_manage_day",
    )

    with session_scope() as session:
        day = session.get(ExamDay, day_ids[selected_date])
        if day is None:
            st.warning("That examination day no longer exists. Refresh the page.")
            return
        periods = sorted(day.periods, key=lambda p: p.period_number)
        period_ids = {period.period_number: period.id for period in periods}
        period_times = {
            period.period_number: (period.start_time, period.end_time) for period in periods
        }
        period_rows = [
            {
                "Period": period.period_number,
                "Start": _fmt(period.start_time),
                "End": _fmt(period.end_time),
                "Saved exam schedules": statistics.schedule_count_for_period(session, period),
            }
            for period in periods
        ]
        day_pk = day.id

    st.markdown(f"**{selected_date}** has {len(periods)} period(s).")
    show_table(period_rows)

    max_period = max(period_ids) if period_ids else 0
    add_col, edit_col, delete_col = st.columns(3)

    with add_col:
        st.markdown("**Add a period**")
        if periods:
            st.caption(f"This day currently has periods 1-{max_period}.")
        with st.form(f"add_period_{day_pk}", clear_on_submit=True):
            number = st.number_input(
                "Period number",
                min_value=1,
                step=1,
                value=int(max_period) + 1,
                key=f"add_period_number_{day_pk}",
            )
            start = st.time_input("Start time", value=time(9, 0), key=f"add_period_start_{day_pk}")
            end = st.time_input("End time", value=time(11, 0), key=f"add_period_end_{day_pk}")
            if st.form_submit_button("Add period"):
                try:
                    with session_scope() as session:
                        target_day = session.get(ExamDay, day_pk)
                        if target_day is None:
                            raise ValueError("That examination day no longer exists.")
                        calendar_service.add_exam_period(
                            session, target_day, int(number), start, end
                        )
                except USER_ERRORS as exc:
                    st.error(user_message(exc))
                else:
                    flash_success(f"Period {int(number)} added to {selected_date}.")
                    st.rerun()

    with edit_col:
        st.markdown("**Edit period times**")
        if periods:
            chosen_period = st.selectbox(
                "Period to edit",
                options=list(period_ids),
                format_func=lambda number: f"Period {number}",
                key="edit_period_number",
            )
            with st.form(f"edit_period_{day_pk}_{chosen_period}"):
                current_start, current_end = period_times[chosen_period]
                new_start = st.time_input(
                    "New start time",
                    value=current_start,
                    key=f"edit_period_start_{day_pk}_{chosen_period}",
                )
                new_end = st.time_input(
                    "New end time",
                    value=current_end,
                    key=f"edit_period_end_{day_pk}_{chosen_period}",
                )
                if st.form_submit_button("Save period times"):
                    try:
                        with session_scope() as session:
                            target_period = session.get(ExamPeriod, period_ids[chosen_period])
                            if target_period is None:
                                raise ValueError("That period no longer exists.")
                            calendar_service.update_exam_period(
                                session,
                                target_period,
                                start_time=new_start,
                                end_time=new_end,
                            )
                    except USER_ERRORS as exc:
                        st.error(user_message(exc))
                    else:
                        flash_success(
                            f"Period {chosen_period} on {selected_date} updated to "
                            f"{_fmt(new_start)}-{_fmt(new_end)}."
                        )
                        st.rerun()
        else:
            st.caption("This day has no periods. Add one first.")

    with delete_col:
        st.markdown("**Delete examination day**")
        st.caption("Removes the day and its periods unless a saved timetable uses them.")
        if st.button("Delete this day", key="request_delete_day"):
            st.session_state["confirm_day_delete"] = day_pk

        def _delete(session) -> None:
            target = session.get(ExamDay, day_pk)
            if target is not None:
                calendar_service.delete_exam_day(session, target)

        confirm_delete(
            state_key="confirm_day_delete",
            record_id=day_pk,
            prompt=(
                f"Delete examination day {selected_date} and its {len(periods)} period(s)? "
                "This cannot be undone."
            ),
            action=_delete,
            success_message=f"Examination day {selected_date} deleted.",
        )


def _fmt(value: time) -> str:
    return value.strftime("%H:%M")
