"""Courses page: search, create, edit, delete and flag empty courses."""

from __future__ import annotations

import streamlit as st

from ...models import Course, PowerRequirement
from ...services import academics as academic_service
from ...services import courses as course_service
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

POWER_REQUIREMENTS = list(PowerRequirement)
POWER_REQUIREMENT_LABELS = {
    PowerRequirement.NONE: "None",
    PowerRequirement.ANY_POWER: "Any power",
    PowerRequirement.RELIABLE_POWER: "Reliable power",
}


def render() -> None:
    page_header(
        "Courses",
        "Codes follow the pattern three letters + three digits (e.g. CSC301). "
        "The middle digit must be 0 or 1. Departments are assigned explicitly, never "
        "inferred from codes. Courses with no registered students are flagged.",
    )
    show_flash()

    with session_scope() as session:
        departments = academic_service.list_departments(session)
        department_labels_by_id = {
            department.id: f"{department.faculty.name} / {department.name}"
            for department in departments
        }
    department_labels = ["Unassigned", *department_labels_by_id.values()]
    department_label_to_id: dict[str, int | None] = {"Unassigned": None}
    for department_id, label in department_labels_by_id.items():
        department_label_to_id[label] = department_id

    with st.expander("Add a course"):
        with st.form("add_course", clear_on_submit=True):
            left, right = st.columns([1, 2])
            new_code = left.text_input(
                "Course code", placeholder="CSC301", key="add_course_code"
            )
            new_title = right.text_input(
                "Course title", placeholder="Algorithms", key="add_course_title"
            )
            meta_left, meta_right = st.columns(2)
            new_department_label = meta_left.selectbox(
                "Department", options=department_labels, key="add_course_department"
            )
            new_power = meta_right.selectbox(
                "Power requirement",
                options=POWER_REQUIREMENTS,
                format_func=lambda requirement: POWER_REQUIREMENT_LABELS[requirement],
                key="add_course_power",
            )
            submitted = st.form_submit_button("Add course")
        if submitted:
            try:
                with session_scope() as session:
                    course = course_service.create_course(
                        session,
                        new_code,
                        new_title,
                        department_id=department_label_to_id[new_department_label],
                        power_requirement=new_power,
                    )
                    created_code = course.course_code
            except USER_ERRORS as exc:
                st.error(user_message(exc))
            else:
                flash_success(f"Course {created_code} created.")
                st.rerun()

    st.subheader("Find courses")
    query = st.text_input(
        "Search by course code or title",
        placeholder="e.g. CSC or Algorithms",
        key="course_search",
    )

    with session_scope() as session:
        courses = course_service.search_courses(session, query)
        counts = {
            row.course.id: row.student_count for row in statistics.enrollment_counts(session)
        }
        schedule_counts = {
            course.id: statistics.schedule_count_for_course(session, course) for course in courses
        }
        course_meta = {}
        for course in courses:
            department = course.department
            course_meta[course.id] = {
                "department": (
                    f"{department.faculty.name} / {department.name}"
                    if department is not None
                    else "Unassigned"
                ),
                "power_requirement": course.power_requirement,
            }

    st.caption(f"{len(courses)} course(s) shown.")
    show_table(
        [
            {
                "Code": course.course_code,
                "Title": course.course_title,
                "Department": course_meta[course.id]["department"],
                "Power requirement": POWER_REQUIREMENT_LABELS[
                    course_meta[course.id]["power_requirement"]
                ],
                "Middle digit": course.middle_digit,
                "Registered students": counts.get(course.id, 0),
                "Status": (
                    "NO REGISTRATIONS - excluded from timetable generation"
                    if counts.get(course.id, 0) == 0
                    else "Active"
                ),
                "Saved exam schedules": schedule_counts.get(course.id, 0),
            }
            for course in courses
        ]
    )

    if not courses:
        return

    st.divider()
    st.subheader("Manage a course")
    selected_code = st.selectbox(
        "Course", options=[course.course_code for course in courses], key="course_manage"
    )
    with session_scope() as session:
        course = course_service.find_course(session, selected_code)
        if course is None:
            st.warning("That course no longer exists. Refresh the page.")
            return
        course_pk = course.id
        current_title = course.course_title
        current_code = course.course_code
        current_department_id = course.department_id
        current_department_label = department_labels_by_id.get(
            current_department_id, "Unassigned"
        )
        current_power = course.power_requirement
        enrolled = statistics.enrollment_count_for_course(session, course)
        schedule_count = statistics.schedule_count_for_course(session, course)

    st.write(f"**{current_code}** - {current_title}")
    if enrolled == 0:
        st.warning(
            f"{current_code} has no registered students. It stays in the database but is "
            "excluded from timetable generation until someone registers."
        )
    else:
        st.caption(f"{enrolled} registered student(s).")

    edit_col, delete_col = st.columns(2)

    with edit_col:
        st.markdown("**Edit course**")
        with st.form(f"edit_course_{course_pk}"):
            edited_code = st.text_input(
                "Course code", value=current_code, key=f"edit_course_code_{course_pk}"
            )
            edited_title = st.text_input(
                "Course title", value=current_title, key=f"edit_course_title_{course_pk}"
            )
            edited_department_label = st.selectbox(
                "Department",
                options=department_labels,
                index=department_labels.index(current_department_label),
                key=f"edit_course_department_{course_pk}",
            )
            edited_power = st.selectbox(
                "Power requirement",
                options=POWER_REQUIREMENTS,
                index=POWER_REQUIREMENTS.index(current_power),
                format_func=lambda requirement: POWER_REQUIREMENT_LABELS[requirement],
                key=f"edit_course_power_{course_pk}",
            )
            if schedule_count:
                st.caption(
                    "The code is locked because a saved timetable uses this course; "
                    "the title can still be corrected."
                )
            if st.form_submit_button("Save changes"):
                try:
                    with session_scope() as session:
                        target = session.get(Course, course_pk)
                        if target is None:
                            raise ValueError("That course no longer exists.")
                        course_service.update_course(
                            session,
                            target,
                            course_code=edited_code,
                            course_title=edited_title,
                            department_id=department_label_to_id[edited_department_label],
                            power_requirement=edited_power,
                        )
                except USER_ERRORS as exc:
                    st.error(user_message(exc))
                else:
                    flash_success(f"Course {edited_code.strip()} updated.")
                    st.rerun()

    with delete_col:
        st.markdown("**Delete course**")
        st.caption("Registrations are removed. Courses used by a saved timetable cannot be deleted.")
        if st.button("Delete this course", key="request_delete_course"):
            st.session_state["confirm_course_delete"] = course_pk

        def _delete(session) -> None:
            target = session.get(Course, course_pk)
            if target is not None:
                course_service.delete_course(session, target)

        confirm_delete(
            state_key="confirm_course_delete",
            record_id=course_pk,
            prompt=(
                f"Delete {current_code} - {current_title} and its {enrolled} registration(s)? "
                "This cannot be undone."
            ),
            action=_delete,
            success_message=f"Course {current_code} deleted.",
        )
