"""Service functions added for the Streamlit pages: search, edit, unenroll."""

from __future__ import annotations

from datetime import time

import pytest

from timetabling.domain import (
    DuplicateRecordError,
    HistoricalRecordError,
    RegistrationNotFoundError,
)
from timetabling.services import courses as course_service
from timetabling.services import exam_calendar, statistics
from timetabling.services import halls as hall_service
from timetabling.services import students as student_service
from timetabling.services import timetable_runs


# ---------------------------------------------------------------------------
# Students
# ---------------------------------------------------------------------------
def test_search_students_matches_partial_id_case_insensitively(seeded):
    matches = student_service.search_students(seeded, "stu0001")
    assert [student.student_id for student in matches] == ["STU0001"]

    matches = student_service.search_students(seeded, "STU009")
    assert len(matches) == 10  # STU0090 .. STU0099


def test_search_students_with_empty_query_lists_everyone(seeded):
    assert len(student_service.search_students(seeded, "  ")) == statistics.count_students(seeded)


def test_update_student_renames_and_keeps_registrations(seeded):
    student = student_service.find_student(seeded, "STU0001")
    courses_before = [
        course.course_code for course in student_service.courses_for_student(seeded, student)
    ]

    student_service.update_student(seeded, student, "  STU9000 ")
    seeded.commit()

    assert student.student_id == "STU9000"
    assert student_service.find_student(seeded, "STU0001") is None
    assert [
        course.course_code
        for course in student_service.courses_for_student(seeded, student)
    ] == courses_before


def test_update_student_rejects_empty_and_duplicate_ids(seeded):
    student = student_service.find_student(seeded, "STU0001")

    with pytest.raises(ValueError):
        student_service.update_student(seeded, student, "  ")

    with pytest.raises(DuplicateRecordError, match="STU0002"):
        student_service.update_student(seeded, student, "STU0002")

    assert student.student_id == "STU0001"


def test_unenroll_student_removes_one_registration(seeded):
    student = student_service.find_student(seeded, "STU0001")
    course = student_service.courses_for_student(seeded, student)[0]
    courses_before = statistics.registration_count_for_student(seeded, student)
    enrolments_before = statistics.enrollment_count_for_course(seeded, course)

    student_service.unenroll_student(seeded, student, course)
    seeded.commit()

    assert statistics.registration_count_for_student(seeded, student) == courses_before - 1
    assert statistics.enrollment_count_for_course(seeded, course) == enrolments_before - 1
    assert course not in student_service.courses_for_student(seeded, student)
    assert student_service.find_student(seeded, "STU0001") is not None  # student kept
    assert course_service.find_course(seeded, course.course_code) is not None  # course kept


def test_unenroll_student_rejects_a_missing_registration(seeded):
    student = student_service.find_student(seeded, "STU0001")
    unregistered = next(
        course
        for course in course_service.list_courses(seeded)
        if course not in student_service.courses_for_student(seeded, student)
    )

    with pytest.raises(RegistrationNotFoundError):
        student_service.unenroll_student(seeded, student, unregistered)


def test_registration_count_helpers_match_the_database(seeded):
    student = student_service.find_student(seeded, "STU0001")
    assert statistics.registration_count_for_student(seeded, student) == len(
        student_service.courses_for_student(seeded, student)
    )

    rows = statistics.registration_counts(seeded)
    assert len(rows) == statistics.count_students(seeded)
    assert sum(row.course_count for row in rows) == statistics.count_enrollments(seeded)


# ---------------------------------------------------------------------------
# Courses
# ---------------------------------------------------------------------------
def test_search_courses_matches_code_or_title(seeded):
    by_code = course_service.search_courses(seeded, "csc301")
    assert [course.course_code for course in by_code] == ["CSC301"]

    by_title = course_service.search_courses(seeded, "algorithms")
    assert "CSC301" in [course.course_code for course in by_title]

    assert len(course_service.search_courses(seeded, "")) == statistics.count_courses(seeded)


def test_update_course_title_and_code(seeded):
    course = course_service.find_course(seeded, "CSC301")

    course_service.update_course(seeded, course, course_title="  New title  ")
    seeded.commit()
    assert course.course_title == "New title"

    course_service.update_course(seeded, course, course_code="csc001")
    seeded.commit()
    assert course.course_code == "CSC001"
    assert course.middle_digit == 0  # derived from the new code


def test_update_course_rejects_duplicates_and_bad_codes(seeded):
    course = course_service.find_course(seeded, "CSC301")
    existing = course_service.list_courses(seeded)[1]

    with pytest.raises(DuplicateRecordError):
        course_service.update_course(seeded, course, course_code=existing.course_code)

    with pytest.raises(ValueError):
        course_service.update_course(seeded, course, course_code="CSC321")

    with pytest.raises(ValueError):
        course_service.update_course(seeded, course, course_title="   ")

    assert course.course_code == "CSC301"


def test_update_course_title_allowed_but_code_locked_when_scheduled(seeded):
    run = timetable_runs.create_timetable_run(seeded, "history run")
    course = course_service.find_course(seeded, "CSC301")
    hall = hall_service.list_halls(seeded)[0]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    timetable_runs.record_exam_schedule(seeded, run, course, period, hall)
    seeded.commit()

    with pytest.raises(HistoricalRecordError, match="CSC301"):
        course_service.update_course(seeded, course, course_code="CSC319")

    assert course.course_code == "CSC301"
    assert statistics.schedule_count_for_course(seeded, course) == 1

    course_service.update_course(seeded, course, course_title="Renamed course")
    seeded.commit()
    assert course.course_title == "Renamed course"


# ---------------------------------------------------------------------------
# Halls
# ---------------------------------------------------------------------------
def test_update_hall_name_and_capacity(seeded):
    hall = hall_service.list_halls(seeded)[0]
    new_name = hall.hall_name + " Annex"

    hall_service.update_hall(seeded, hall, hall_name=new_name, capacity=999)
    seeded.commit()

    assert hall.hall_name == new_name
    assert hall.capacity == 999
    assert hall_service.list_halls(seeded)[0].hall_name == new_name


def test_update_hall_rejects_invalid_values(seeded):
    hall = hall_service.list_halls(seeded)[0]
    other = hall_service.list_halls(seeded)[1]
    original_name, original_capacity = hall.hall_name, hall.capacity

    with pytest.raises(DuplicateRecordError):
        hall_service.update_hall(seeded, hall, hall_name=other.hall_name)

    with pytest.raises(ValueError):
        hall_service.update_hall(seeded, hall, hall_name="  ")

    with pytest.raises(ValueError):
        hall_service.update_hall(seeded, hall, capacity=0)

    assert (hall.hall_name, hall.capacity) == (original_name, original_capacity)


def test_update_hall_is_allowed_even_when_history_uses_it(seeded):
    """Name and capacity are administrative facts, unlike protected times/codes."""
    run = timetable_runs.create_timetable_run(seeded, "history run")
    course = course_service.find_course(seeded, "CSC301")
    hall = hall_service.list_halls(seeded)[0]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    timetable_runs.record_exam_schedule(seeded, run, course, period, hall)
    seeded.commit()

    hall_service.update_hall(seeded, hall, capacity=777)
    seeded.commit()

    assert hall.capacity == 777
    assert statistics.schedule_count_for_hall(seeded, hall) == 1


# ---------------------------------------------------------------------------
# Exam periods
# ---------------------------------------------------------------------------
def test_update_exam_period_times(seeded):
    day = exam_calendar.list_exam_days(seeded)[0]
    period = day.periods[0]

    exam_calendar.update_exam_period(
        seeded, period, start_time=time(8, 30), end_time=time(10, 30)
    )
    seeded.commit()

    assert (period.start_time, period.end_time) == (time(8, 30), time(10, 30))


def test_update_exam_period_partial_change_and_validation(seeded):
    day = exam_calendar.list_exam_days(seeded)[0]
    period = day.periods[0]
    original = (period.start_time, period.end_time)

    # Same values: no-op.
    exam_calendar.update_exam_period(
        seeded, period, start_time=original[0], end_time=original[1]
    )

    with pytest.raises(ValueError):
        exam_calendar.update_exam_period(seeded, period, end_time=original[0])

    assert (period.start_time, period.end_time) == original

    exam_calendar.update_exam_period(seeded, period, start_time=time(8, 0))
    seeded.commit()
    assert period.start_time == time(8, 0)
    assert period.end_time == original[1]


def test_update_exam_period_refused_when_scheduled(seeded):
    run = timetable_runs.create_timetable_run(seeded, "history run")
    course = course_service.find_course(seeded, "CSC301")
    hall = hall_service.list_halls(seeded)[0]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    timetable_runs.record_exam_schedule(seeded, run, course, period, hall)
    seeded.commit()
    original = (period.start_time, period.end_time)

    with pytest.raises(HistoricalRecordError, match="Period 1"):
        exam_calendar.update_exam_period(
            seeded, period, start_time=time(8, 0), end_time=time(10, 0)
        )

    assert (period.start_time, period.end_time) == original
    assert statistics.schedule_count_for_period(seeded, period) == 1
