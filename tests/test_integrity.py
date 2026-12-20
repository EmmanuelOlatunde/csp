"""Constraint tests: the database itself enforces the integrity rules.

These tests deliberately bypass the friendly service checks (raw INSERT/UPDATE
statements) to prove that CHECK, UNIQUE and FOREIGN KEY constraints exist and
that SQLite foreign-key enforcement is switched on.
"""

from __future__ import annotations

from datetime import time

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError

from timetabling.domain import DuplicateEnrollmentError, DuplicateRecordError
from timetabling.models import (
    Course,
    ExamDay,
    ExamPeriod,
    Hall,
    StudentCourse,
    TimetableStatus,
)
from timetabling.services import courses as course_service
from timetabling.services import exam_calendar
from timetabling.services import halls as hall_service
from timetabling.services import students as student_service
from timetabling.services import timetable_runs


# ---------------------------------------------------------------------------
# Duplicate student-course registration (13)
# ---------------------------------------------------------------------------
def test_duplicate_enrollment_is_rejected_by_the_service(seeded):
    student = student_service.find_student(seeded, "STU0001")
    course = student_service.courses_for_student(seeded, student)[0]

    with pytest.raises(DuplicateEnrollmentError):
        student_service.enroll_student(seeded, student, course)


def test_duplicate_enrollment_is_rejected_by_the_database(seeded):
    student = student_service.find_student(seeded, "STU0001")
    course = student_service.courses_for_student(seeded, student)[0]

    # Raw INSERT: skips the service check and hits the UNIQUE constraint.
    with pytest.raises(IntegrityError):
        seeded.execute(
            insert(StudentCourse).values(student_id=student.id, course_id=course.id)
        )
    seeded.rollback()


# ---------------------------------------------------------------------------
# Unique business identifiers
# ---------------------------------------------------------------------------
def test_duplicate_student_id_is_rejected(seeded):
    with pytest.raises(DuplicateRecordError):
        student_service.create_student(seeded, "STU0001")


def test_duplicate_course_code_is_rejected(seeded):
    with pytest.raises(DuplicateRecordError):
        course_service.create_course(seeded, "CSC301", "Another title")

    with pytest.raises(IntegrityError):
        seeded.execute(
            insert(Course).values(course_code="CSC301", course_title="x", middle_digit=0)
        )
    seeded.rollback()


def test_duplicate_hall_name_is_rejected(seeded):
    with pytest.raises(DuplicateRecordError):
        hall_service.create_hall(seeded, "Main Auditorium", 100)

    with pytest.raises(IntegrityError):
        seeded.execute(insert(Hall).values(hall_name="Main Auditorium", capacity=100))
    seeded.rollback()


def test_duplicate_exam_date_is_rejected(seeded):
    existing = exam_calendar.list_exam_days(seeded)[0]

    with pytest.raises(DuplicateRecordError):
        exam_calendar.create_exam_day(seeded, existing.exam_date)

    with pytest.raises(IntegrityError):
        seeded.execute(insert(ExamDay).values(exam_date=existing.exam_date))
    seeded.rollback()


# ---------------------------------------------------------------------------
# Value checks
# ---------------------------------------------------------------------------
def test_period_end_time_must_be_after_start_time(seeded):
    day = exam_calendar.list_exam_days(seeded)[0]

    with pytest.raises(ValueError):
        exam_calendar.add_exam_period(seeded, day, 9, time(11, 0), time(9, 0))

    with pytest.raises(IntegrityError):
        seeded.execute(
            insert(ExamPeriod).values(
                exam_day_id=day.id,
                period_number=9,
                start_time=time(11, 0),
                end_time=time(9, 0),
            )
        )
    seeded.rollback()


def test_period_number_is_unique_within_a_day(seeded):
    day = exam_calendar.list_exam_days(seeded)[0]

    with pytest.raises(DuplicateRecordError):
        exam_calendar.add_exam_period(seeded, day, 3, time(18, 0), time(20, 0))

    with pytest.raises(IntegrityError):
        seeded.execute(
            insert(ExamPeriod).values(
                exam_day_id=day.id,
                period_number=3,
                start_time=time(18, 0),
                end_time=time(20, 0),
            )
        )
    seeded.rollback()

    # The same period number on a different day is allowed.
    other_day = exam_calendar.list_exam_days(seeded)[1]
    exam_calendar.add_exam_period(seeded, other_day, 4, time(18, 0), time(20, 0))
    seeded.commit()
    assert 4 in [period.period_number for period in other_day.periods]


def test_hall_capacity_must_be_positive(seeded):
    with pytest.raises(ValueError):
        hall_service.create_hall(seeded, "Zero Hall", 0)

    with pytest.raises(IntegrityError):
        seeded.execute(insert(Hall).values(hall_name="Zero Hall", capacity=0))
    seeded.rollback()


# ---------------------------------------------------------------------------
# Foreign keys are actually enforced
# ---------------------------------------------------------------------------
def test_foreign_keys_are_enforced_on_every_connection(seeded):
    """Without PRAGMA foreign_keys=ON this INSERT would succeed."""
    with pytest.raises(IntegrityError):
        seeded.execute(insert(StudentCourse).values(student_id=999_999, course_id=999_999))
    seeded.rollback()


def test_timetable_run_status_defaults_to_pending_and_is_checked(seeded):
    run = timetable_runs.create_timetable_run(seeded, "First attempt")
    seeded.commit()

    assert run.status is TimetableStatus.PENDING
    stored_status = seeded.execute(
        text("SELECT status FROM timetable_runs WHERE id = :id"), {"id": run.id}
    ).scalar_one()
    assert stored_status == "pending"

    # The stored VARCHAR is restricted to pending / successful / failed.
    with pytest.raises(IntegrityError):
        seeded.execute(
            text("UPDATE timetable_runs SET status = 'finished' WHERE id = :id"),
            {"id": run.id},
        )
    seeded.rollback()


def test_course_appears_only_once_per_timetable_run(seeded):
    run = timetable_runs.create_timetable_run(seeded, "Run A")
    course = course_service.find_course(seeded, "CSC301")
    hall_one, hall_two = hall_service.list_halls(seeded)[:2]
    periods = exam_calendar.list_exam_days(seeded)[0].periods
    seeded.flush()

    timetable_runs.record_exam_schedule(seeded, run, course, periods[0], hall_one)

    with pytest.raises(IntegrityError):
        timetable_runs.record_exam_schedule(seeded, run, course, periods[1], hall_two)
    seeded.rollback()


def test_a_hall_cannot_host_two_exams_in_the_same_period_of_a_run(seeded):
    run = timetable_runs.create_timetable_run(seeded, "Run B")
    first_course = course_service.find_course(seeded, "CSC301")
    second_course = course_service.find_course(seeded, "CSC302")
    hall = hall_service.list_halls(seeded)[0]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    seeded.flush()

    timetable_runs.record_exam_schedule(seeded, run, first_course, period, hall)

    with pytest.raises(IntegrityError):
        timetable_runs.record_exam_schedule(seeded, run, second_course, period, hall)
    seeded.rollback()


def test_different_runs_do_not_collide(seeded):
    """Two timetable runs are independent: same course, hall and period is fine."""
    first_run = timetable_runs.create_timetable_run(seeded, "Run C")
    second_run = timetable_runs.create_timetable_run(seeded, "Run D")
    course = course_service.find_course(seeded, "CSC301")
    hall = hall_service.list_halls(seeded)[0]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]

    timetable_runs.record_exam_schedule(seeded, first_run, course, period, hall)
    timetable_runs.record_exam_schedule(seeded, second_run, course, period, hall)
    seeded.commit()

    assert len(first_run.schedules) == 1
    assert len(second_run.schedules) == 1


def test_same_period_and_hall_is_allowed_for_a_different_hall_or_period(seeded):
    run = timetable_runs.create_timetable_run(seeded, "Run E")
    courses = [course_service.find_course(seeded, code) for code in ("CSC301", "CSC302", "CSC305")]
    halls = hall_service.list_halls(seeded)[:2]
    periods = exam_calendar.list_exam_days(seeded)[0].periods

    timetable_runs.record_exam_schedule(seeded, run, courses[0], periods[0], halls[0])
    timetable_runs.record_exam_schedule(seeded, run, courses[1], periods[0], halls[1])
    timetable_runs.record_exam_schedule(seeded, run, courses[2], periods[1], halls[0])
    seeded.commit()

    assert len(run.schedules) == 3
