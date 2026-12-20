"""Counts and add/delete behaviour come from the database, never constants.

Covers requirements 7-12, 14 and 15.
"""

from __future__ import annotations

from datetime import date, time

from sqlalchemy import func, select

from timetabling.models import Course, StudentCourse
from timetabling.services import exam_calendar, statistics
from timetabling.services import courses as course_service
from timetabling.services import halls as hall_service
from timetabling.services import students as student_service


# ---------------------------------------------------------------------------
# Students (7, 8)
# ---------------------------------------------------------------------------
def test_adding_a_student_increases_the_count(seeded):
    before = statistics.count_students(seeded)

    student_service.create_student(seeded, "STU9001")
    seeded.commit()

    assert statistics.count_students(seeded) == before + 1
    assert statistics.get_overview(seeded).total_students == before + 1


def test_deleting_a_student_decreases_the_count(seeded):
    before = statistics.count_students(seeded)

    student_service.delete_student(seeded, student_service.find_student(seeded, "STU0050"))
    seeded.commit()

    assert statistics.count_students(seeded) == before - 1
    assert student_service.find_student(seeded, "STU0050") is None


def test_deleting_a_student_removes_registrations_but_keeps_courses(seeded):
    student = student_service.find_student(seeded, "STU0001")
    registered = student_service.courses_for_student(seeded, student)
    assert len(registered) >= 4

    courses_before = statistics.count_courses(seeded)
    enrolments_before = statistics.count_enrollments(seeded)

    student_service.delete_student(seeded, student)
    seeded.commit()

    assert statistics.count_courses(seeded) == courses_before
    assert statistics.count_enrollments(seeded) == enrolments_before - len(registered)
    for course in registered:
        assert seeded.get(Course, course.id) is not None  # course was not deleted


def test_deleting_a_student_only_affects_their_own_registrations(seeded):
    student = student_service.find_student(seeded, "STU0001")
    other = student_service.find_student(seeded, "STU0002")
    other_before = {
        course.id for course in student_service.courses_for_student(seeded, other)
    }

    student_service.delete_student(seeded, student)
    seeded.commit()

    other_after = {course.id for course in student_service.courses_for_student(seeded, other)}
    assert other_after == other_before


# ---------------------------------------------------------------------------
# Courses (9, 14, 15)
# ---------------------------------------------------------------------------
def test_adding_and_deleting_a_course_updates_the_count(seeded):
    before = statistics.count_courses(seeded)

    course = course_service.create_course(seeded, "sta315", "Survey Sampling")
    seeded.commit()

    assert course.course_code == "STA315"
    assert course.middle_digit == 1
    assert statistics.count_courses(seeded) == before + 1

    # A brand new course has no students: kept, but excluded from scheduling.
    assert course in statistics.courses_without_enrollments(seeded)
    assert course not in statistics.schedulable_courses(seeded)

    course_service.delete_course(seeded, course)
    seeded.commit()

    assert statistics.count_courses(seeded) == before


def test_deleting_a_course_with_registrations_removes_them_and_keeps_students(seeded):
    course = course_service.find_course(seeded, "CSC301")
    registered = statistics.enrollment_count_for_course(seeded, course)
    assert registered > 0

    students_before = statistics.count_students(seeded)
    enrolments_before = statistics.count_enrollments(seeded)

    course_service.delete_course(seeded, course)
    seeded.commit()

    assert statistics.count_students(seeded) == students_before
    assert statistics.count_enrollments(seeded) == enrolments_before - registered
    assert statistics.count_courses_without_enrollments(seeded) == 2


def test_enrolment_counts_match_the_stored_registrations(seeded):
    rows = statistics.enrollment_counts(seeded)
    assert len(rows) == 20

    for row in rows:
        stored = seeded.scalar(
            select(func.count())
            .select_from(StudentCourse)
            .where(StudentCourse.course_id == row.course.id)
        )
        assert row.student_count == stored

    assert sum(row.student_count for row in rows) == statistics.count_enrollments(seeded)


def test_courses_without_registered_students_can_be_identified(seeded):
    empty = statistics.courses_without_enrollments(seeded)
    assert {course.course_code for course in empty} == {"CSC318", "EEE314"}

    per_course = {
        row.course.course_code: row.student_count for row in statistics.enrollment_counts(seeded)
    }
    assert per_course["CSC318"] == 0
    assert per_course["EEE314"] == 0
    assert statistics.count_courses_without_enrollments(seeded) == 2


def test_enrolling_an_existing_student_changes_counts_immediately(seeded):
    empty_course = course_service.find_course(seeded, "CSC318")
    student = student_service.find_student(seeded, "STU0001")
    before = statistics.count_courses_with_enrollments(seeded)

    student_service.enroll_student(seeded, student, empty_course)
    seeded.commit()

    assert statistics.enrollment_count_for_course(seeded, empty_course) == 1
    assert statistics.count_courses_with_enrollments(seeded) == before + 1
    assert statistics.count_courses_without_enrollments(seeded) == 1
    assert empty_course in statistics.schedulable_courses(seeded)


# ---------------------------------------------------------------------------
# Halls (10)
# ---------------------------------------------------------------------------
def test_adding_and_deleting_a_hall_updates_the_count(seeded):
    before = statistics.count_halls(seeded)

    hall = hall_service.create_hall(seeded, "Examination Hall 3", 60)
    seeded.commit()

    assert statistics.count_halls(seeded) == before + 1
    assert statistics.get_overview(seeded).total_halls == before + 1

    hall_service.delete_hall(seeded, hall)
    seeded.commit()

    assert statistics.count_halls(seeded) == before


# ---------------------------------------------------------------------------
# Examination days and periods (11, 12)
# ---------------------------------------------------------------------------
def test_adding_an_exam_day_creates_its_configured_periods(seeded):
    days_before = statistics.count_exam_days(seeded)
    periods_before = statistics.count_exam_periods(seeded)

    day = exam_calendar.create_exam_day(seeded, date(2026, 6, 1))
    seeded.commit()

    assert statistics.count_exam_days(seeded) == days_before + 1
    assert statistics.count_exam_periods(seeded) == periods_before + 3
    assert [period.period_number for period in day.periods] == [1, 2, 3]
    assert [(p.start_time, p.end_time) for p in day.periods] == [
        (time(9, 0), time(11, 0)),
        (time(12, 0), time(14, 0)),
        (time(15, 0), time(17, 0)),
    ]


def test_the_number_of_periods_per_day_is_configurable(session):
    """Three is the default, not a limit: a day can be created with 4 or 2."""
    four = exam_calendar.create_exam_day(session, date(2026, 7, 1), periods_per_day=4)
    two = exam_calendar.create_exam_day(session, date(2026, 7, 2), periods_per_day=2)
    session.commit()

    assert [period.period_number for period in four.periods] == [1, 2, 3, 4]
    assert [period.period_number for period in two.periods] == [1, 2]
    assert statistics.count_exam_periods(session) == 6
    assert statistics.count_exam_days(session) == 2


def test_deleting_an_unused_exam_day_also_removes_its_periods(seeded):
    days_before = statistics.count_exam_days(seeded)
    periods_before = statistics.count_exam_periods(seeded)
    day = exam_calendar.create_exam_day(seeded, date(2026, 6, 1))
    seeded.commit()
    assert statistics.count_exam_periods(seeded) == periods_before + 3

    exam_calendar.delete_exam_day(seeded, day)
    seeded.commit()

    assert statistics.count_exam_days(seeded) == days_before
    assert statistics.count_exam_periods(seeded) == periods_before
