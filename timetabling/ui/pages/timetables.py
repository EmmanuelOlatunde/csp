"""Timetables page: generate timetables and view saved runs."""

from __future__ import annotations

from datetime import time
from typing import TYPE_CHECKING

import streamlit as st

from ...services import timetable_runs
from ..common import (
    USER_ERRORS,
    page_header,
    show_flash,
    show_table,
    user_message,
)
from ..db import session_scope

if TYPE_CHECKING:
    from ...csp import SearchResult

BACKTRACKING_LABEL = "Backtracking Search"
OPTIMISED_LABEL = "Optimised Search"
SEARCH_METHODS = [BACKTRACKING_LABEL, OPTIMISED_LABEL]
SELECTED_RUN_KEY = "timetable_selected_run"


def render() -> None:
    page_header(
        "Timetables",
        "Generate a timetable with backtracking or bounded optimisation, "
        "then inspect saved runs and their invigilators.",
    )
    show_flash()

    st.subheader("Generate timetable")
    st.caption(
        "Backtracking Search returns the first valid timetable. Optimised Search "
        "explores alternatives to reduce soft-constraint penalties; it may take "
        "longer and may not prove a global optimum when its budget is reached."
    )

    run_name = st.text_input(
        "Run name",
        placeholder="e.g. Semester 1 draft",
        key="timetable_run_name",
    )
    method = st.radio(
        "Search method",
        options=SEARCH_METHODS,
        horizontal=True,
        key="timetable_method",
    )
    optimise = method == OPTIMISED_LABEL
    max_extra_nodes = 10_000
    if optimise:
        max_extra_nodes = st.number_input(
            "Maximum extra-node budget",
            min_value=0,
            value=10_000,
            key="timetable_max_extra_nodes",
            help=(
                "Extra recursive search steps allowed after the first valid "
                "timetable is found."
            ),
        )

    if st.button(
        "Generate timetable",
        key="generate_timetable_button",
        type="primary",
    ):
        _generate(
            run_name,
            optimise=optimise,
            max_extra_nodes=max_extra_nodes,
        )

    st.divider()
    st.subheader("Saved timetables")
    _render_saved_timetables()


def _generate(
    run_name: str,
    *,
    optimise: bool,
    max_extra_nodes: int,
) -> None:
    try:
        with st.spinner("Generating timetable..."):
            with session_scope() as session:
                outcome = timetable_runs.generate_timetable(
                    session,
                    run_name,
                    optimise=optimise,
                    max_extra_nodes=max_extra_nodes,
                )
    except USER_ERRORS as exc:
        st.error(user_message(exc))
        return

    result = outcome.result
    if not result.success or outcome.run is None:
        st.error(f"Generation failed: {result.message}")
        _show_search_statistics(result)
        return

    st.success(
        f"Timetable '{outcome.run.name}' saved with status "
        f"{outcome.run.status.value}."
    )
    st.session_state[SELECTED_RUN_KEY] = outcome.run.id
    _show_success(outcome, optimise=optimise)


def _show_success(
    outcome: timetable_runs.GenerationOutcome,
    *,
    optimise: bool,
) -> None:
    assert outcome.run is not None
    result = outcome.result
    st.markdown(
        f"**Run:** {outcome.run.name}  \n"
        f"**Status:** {outcome.run.status.value}"
    )
    summary_columns = st.columns(3)
    summary_columns[0].metric("Scheduled courses", result.assigned_count)
    summary_columns[1].metric("Nodes visited", result.nodes_visited)
    summary_columns[2].metric("Backtracks", result.backtracks)

    score = result.soft_score
    if not optimise or score is None:
        return

    st.markdown("**Soft-constraint score**")
    score_columns = st.columns(4)
    score_columns[0].metric("Break penalty", score.break_penalty)
    score_columns[1].metric("Department penalty", score.department_penalty)
    score_columns[2].metric("Daily penalty", score.daily_penalty)
    score_columns[3].metric("Total soft score", score.total)

    detail_columns = st.columns(2)
    detail_columns[0].metric("Solutions evaluated", result.solutions_evaluated)
    detail_columns[1].metric(
        "Optimisation limit reached",
        "Yes" if result.optimization_limit_reached else "No",
    )


def _show_search_statistics(result: SearchResult) -> None:
    columns = st.columns(3)
    columns[0].metric("Nodes visited", result.nodes_visited)
    columns[1].metric("Backtracks", result.backtracks)
    columns[2].metric("Solutions evaluated", result.solutions_evaluated)
    if result.optimization_limit_reached:
        st.caption("The optimisation budget was reached before the search finished.")


def _render_saved_timetables() -> None:
    with session_scope() as session:
        runs = [
            (run.id, run.name, run.status.value)
            for run in timetable_runs.list_timetable_runs(session)
        ]

    if not runs:
        st.info("No saved timetable runs yet. Generate a timetable to see it here.")
        return

    labels = {
        run_id: f"#{run_id} — {name} ({status})"
        for run_id, name, status in runs
    }
    run_ids = [run_id for run_id, _, _ in runs]
    if st.session_state.get(SELECTED_RUN_KEY) not in run_ids:
        st.session_state.pop(SELECTED_RUN_KEY, None)

    selected_run_id = st.selectbox(
        "Saved timetable run",
        options=run_ids,
        format_func=lambda run_id: labels[run_id],
        key=SELECTED_RUN_KEY,
    )
    selected_name, selected_status = next(
        (name, status) for run_id, name, status in runs if run_id == selected_run_id
    )
    st.write(f"**Run:** {selected_name}  \n**Status:** {selected_status}")

    with session_scope() as session:
        schedules = timetable_runs.list_run_schedules(session, selected_run_id)

    if not schedules:
        st.info("This timetable run has no saved schedules.")
        return

    rows = [
        {
            "Exam date": schedule.exam_date.isoformat(),
            "Period": schedule.period_number,
            "Start": _format_time(schedule.start_time),
            "End": _format_time(schedule.end_time),
            "Course code": schedule.course_code,
            "Course title": schedule.course_title,
            "Hall": schedule.hall_name,
            "Invigilator staff ID": (
                "; ".join(staff_id for staff_id, _ in schedule.invigilators) or "-"
            ),
            "Invigilator name": (
                "; ".join(full_name for _, full_name in schedule.invigilators) or "-"
            ),
        }
        for schedule in schedules
    ]
    show_table(rows)


def _format_time(value: time) -> str:
    return value.strftime("%H:%M")
