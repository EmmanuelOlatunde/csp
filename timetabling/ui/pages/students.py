"""Students page: search, create, edit, delete and inspect registrations."""

from __future__ import annotations

import streamlit as st

from ...models import Student
from ...services import statistics
from ...services import students as student_service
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
        "Students",
        "Synthetic student records. Deleting a student removes their registrations but keeps the courses.",
    )
    show_flash()

    with st.expander("Add a student"):
        with st.form("add_student", clear_on_submit=True):
            new_student_id = st.text_input("Student ID", placeholder="STU0101")
            submitted = st.form_submit_button("Add student")
        if submitted:
            try:
                with session_scope() as session:
                    student_service.create_student(session, new_student_id)
            except USER_ERRORS as exc:
                st.error(user_message(exc))
            else:
                flash_success(f"Student {new_student_id.strip()} created.")
                st.rerun()

    st.subheader("Find students")
    query = st.text_input(
        "Search by student ID",
        placeholder="Type part of an ID, e.g. STU00",
        key="student_search",
    )

    with session_scope() as session:
        students = student_service.search_students(session, query)
        counts = {
            row.student.id: row.course_count for row in statistics.registration_counts(session)
        }

    st.caption(f"{len(students)} student(s) shown.")
    show_table(
        [
            {
                "Student ID": student.student_id,
                "Registered courses": counts.get(student.id, 0),
                "Created": student.created_at.strftime("%Y-%m-%d") if student.created_at else "",
            }
            for student in students
        ]
    )

    if not students:
        return

    st.divider()
    st.subheader("Manage a student")
    selected_id = st.selectbox(
        "Student", options=[student.student_id for student in students], key="student_manage"
    )

    with session_scope() as session:
        student = student_service.find_student(session, selected_id)
        if student is None:
            st.warning("That student no longer exists. Refresh the page.")
            return
        registered_courses = student_service.courses_for_student(session, student)
        registration_count = statistics.registration_count_for_student(session, student)
        student_pk = student.id

    st.write(f"**{selected_id}** - {registration_count} registered course(s)")
    show_table(
        [
            {
                "Code": course.course_code,
                "Title": course.course_title,
                "Middle digit": course.middle_digit,
            }
            for course in registered_courses
        ]
    )

    edit_col, delete_col = st.columns(2)

    with edit_col:
        st.markdown("**Edit student**")
        with st.form(f"edit_student_{student_pk}"):
            edited_id = st.text_input(
                "Student ID", value=selected_id, key=f"edit_student_id_{student_pk}"
            )
            if st.form_submit_button("Save changes"):
                try:
                    with session_scope() as session:
                        target = session.get(Student, student_pk)
                        if target is None:
                            raise ValueError("That student no longer exists.")
                        student_service.update_student(session, target, edited_id)
                except USER_ERRORS as exc:
                    st.error(user_message(exc))
                else:
                    st.session_state["student_manage"] = edited_id.strip()
                    flash_success("Student updated.")
                    st.rerun()

    with delete_col:
        st.markdown("**Delete student**")
        st.caption("Registrations are removed. Courses are not deleted.")
        if st.button("Delete this student", key="request_delete_student"):
            st.session_state["confirm_student_delete"] = student_pk

        def _delete(session) -> None:
            target = session.get(Student, student_pk)
            if target is not None:
                student_service.delete_student(session, target)

        confirm_delete(
            state_key="confirm_student_delete",
            record_id=student_pk,
            prompt=(
                f"Delete {selected_id} and their {registration_count} registration(s)? "
                "This cannot be undone."
            ),
            action=_delete,
            success_message=f"Student {selected_id} deleted.",
        )
