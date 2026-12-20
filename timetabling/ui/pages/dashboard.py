"""Dashboard: headline counts read live from the database."""

from __future__ import annotations

import streamlit as st

from ...services import statistics
from ..common import page_header, show_flash
from ..db import session_scope


def render() -> None:
    page_header(
        "Dashboard",
        "Every figure is a database query executed when this page loads - nothing is cached or hardcoded.",
    )
    show_flash()

    with session_scope() as session:
        overview = statistics.get_overview(session)
        empty_courses = statistics.courses_without_enrollments(session)

    top_left, top_right = st.columns([4, 1])
    top_left.write("")
    if top_right.button("Refresh counts", width="stretch"):
        st.rerun()

    first_row = st.columns(4)
    first_row[0].metric("Students", overview.total_students)
    first_row[1].metric("Courses", overview.total_courses)
    first_row[2].metric("Courses with registrations", overview.courses_with_enrollments)
    first_row[3].metric("Courses without registrations", overview.courses_without_enrollments)

    second_row = st.columns(4)
    second_row[0].metric("Student-course registrations", overview.total_enrollments)
    second_row[1].metric("Examination halls", overview.total_halls)
    second_row[2].metric("Examination days", overview.total_exam_days)
    second_row[3].metric("Examination periods", overview.total_exam_periods)

    st.divider()

    if empty_courses:
        codes = ", ".join(course.course_code for course in empty_courses)
        st.info(
            f"{len(empty_courses)} course(s) have no registered students and are excluded from "
            f"timetable generation: {codes}. They stay in the database until an administrator "
            "deletes them."
        )
    else:
        st.success("Every course has at least one registered student.")

    with st.expander("How these figures are produced"):
        st.markdown(
            "- Counts come from `timetabling.services.statistics`, which runs SQL "
            "`COUNT`, `NOT EXISTS` and `GROUP BY` queries on each request.\n"
            "- Adding or deleting a record is visible here immediately; no total is stored "
            "in a table or a constant.\n"
            "- The initial seed data is only a starting point. The database is the source of truth.\n"
            "- Examination periods are the available slots: each examination day contributes "
            "the periods configured for it (three by default).\n"
        )
