"""Course registrations: pick a student, add/remove registrations."""

from __future__ import annotations

import streamlit as st

from ...models import Course, Student
from ...services import courses as course_service
from ...services import statistics
from ...services import students as student_service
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
        "Course Registrations",
        "Register a student for several courses at once, or remove a registration. "
        "Duplicates are rejected and enrolment counts update immediately.",
    )
    show_flash()

    with session_scope() as session:
        student_query = st.text_input(
            "Find a student by ID", placeholder="e.g. STU00", key="registration_student_search"
        )
        students = student_service.search_students(session, student_query)
        all_courses = course_service.list_courses(session)
        course_counts = {
            row.course.id: row.student_count for row in statistics.enrollment_counts(session)
        }

    if not students:
        st.info("No student matches that search.")
        return

    selected_student_id = st.selectbox(
        "Student",
        options=[student.student_id for student in students],
        key="registration_student",
    )

    with session_scope() as session:
        student = student_service.find_student(session, selected_student_id)
        if student is None:
            st.warning("That student no longer exists. Refresh the page.")
            return
        student_pk = student.id
        registered = student_service.courses_for_student(session, student)
        registered_codes = {course.course_code for course in registered}
        registration_count = statistics.registration_count_for_student(session, student)

    available = [course for course in all_courses if course.course_code not in registered_codes]
    available_codes = {course.course_code: course.id for course in available}
    registered_pk_by_code = {course.course_code: course.id for course in registered}

    st.write(f"**{selected_student_id}** is registered for {registration_count} course(s).")

    st.subheader("Current registrations")
    show_table(
        [
            {
                "Code": course.course_code,
                "Title": course.course_title,
                "Students enrolled": course_counts.get(course.id, 0),
            }
            for course in registered
        ]
    )

    add_col, remove_col = st.columns(2)

    with add_col:
        st.markdown("**Add registrations**")
        if available:
            chosen_codes = st.multiselect(
                "Available courses",
                options=[course.course_code for course in available],
                format_func=lambda code: next(
                    f"{code} - {course.course_title}"
                    for course in available
                    if course.course_code == code
                ),
                key=f"register_codes_{student_pk}",
            )
            if st.button("Register selected courses", key="register_button", disabled=not chosen_codes):
                try:
                    with session_scope() as session:
                        student = session.get(Student, student_pk)
                        if student is None:
                            raise ValueError("That student no longer exists.")
                        for code in chosen_codes:
                            course = session.get(Course, available_codes[code])
                            if course is None:
                                raise ValueError(f"Course {code} no longer exists.")
                            student_service.enroll_student(session, student, course)
                except USER_ERRORS as exc:
                    st.error(user_message(exc))
                else:
                    st.session_state.pop(f"register_codes_{student_pk}", None)
                    flash_success(
                        f"Registered {selected_student_id} for {', '.join(chosen_codes)}."
                    )
                    st.rerun()
        else:
            st.info("This student is already registered for every available course.")

    with remove_col:
        st.markdown("**Remove a registration**")
        if registered:
            chosen_remove = st.selectbox(
                "Registered course",
                options=[course.course_code for course in registered],
                format_func=lambda code: next(
                    f"{code} - {course.course_title}"
                    for course in registered
                    if course.course_code == code
                ),
                key=f"remove_code_{student_pk}",
            )
            if st.button("Remove registration", key="remove_button"):
                try:
                    with session_scope() as session:
                        student = session.get(Student, student_pk)
                        course = session.get(Course, registered_pk_by_code[chosen_remove])
                        if student is None or course is None:
                            raise ValueError("That student or course no longer exists.")
                        student_service.unenroll_student(session, student, course)
                except USER_ERRORS as exc:
                    st.error(user_message(exc))
                else:
                    st.session_state.pop(f"remove_code_{student_pk}", None)
                    flash_success(f"Removed {selected_student_id} from {chosen_remove}.")
                    st.rerun()
        else:
            st.info("This student has no registrations to remove.")
