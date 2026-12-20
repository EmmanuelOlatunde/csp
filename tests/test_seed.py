"""Initial dataset: quantities, shape and idempotency (tests 1-6)."""

from __future__ import annotations

import random
from datetime import date, time

from conftest import TEST_START_DATE

from timetabling.seed import (
    SEED_RANDOM_SEED,
    build_enrolment_plan,
    seed_database,
)
from timetabling.services import exam_calendar, statistics
from timetabling.services import halls as hall_service
from timetabling.services import students as student_service

EXPECTED_EMPTY_COURSES = {"CSC318", "EEE314"}


def test_initial_seed_creates_100_students(seeded):
    assert statistics.count_students(seeded) == 100


def test_initial_seed_creates_20_courses(seeded):
    assert statistics.count_courses(seeded) == 20


def test_initial_seed_creates_5_halls(seeded):
    assert statistics.count_halls(seeded) == 5


def test_initial_seed_creates_17_exam_days(seeded):
    assert statistics.count_exam_days(seeded) == 17


def test_each_initial_exam_day_has_exactly_3_periods(seeded):
    days = exam_calendar.list_exam_days(seeded)

    assert len(days) == 17
    for day in days:
        assert [period.period_number for period in day.periods] == [1, 2, 3]


def test_initial_seed_creates_51_exam_periods(seeded):
    assert statistics.count_exam_periods(seeded) == 51
    assert statistics.count_exam_days(seeded) * 3 == 51


def test_seed_creates_realistic_calendar_times(seeded):
    first_day = exam_calendar.list_exam_days(seeded)[0]
    times = [(period.start_time, period.end_time) for period in first_day.periods]
    assert times == [
        (time(9, 0), time(11, 0)),
        (time(12, 0), time(14, 0)),
        (time(15, 0), time(17, 0)),
    ]


def test_seed_exam_dates_skip_weekends_by_default(seeded):
    days = exam_calendar.list_exam_days(seeded)
    assert days[0].exam_date == TEST_START_DATE
    assert all(day.exam_date.weekday() < 5 for day in days)


def test_seed_is_idempotent_when_run_twice(seeded):
    before = statistics.get_overview(seeded)

    report = seed_database(seeded, start_date=TEST_START_DATE)
    seeded.commit()

    assert report.students_created == 0
    assert report.courses_created == 0
    assert report.halls_created == 0
    assert report.exam_days_created == 0
    assert report.exam_periods_created == 0
    assert report.enrolments_created == 0
    assert statistics.get_overview(seeded) == before


def test_seed_plan_is_deterministic():
    first = build_enrolment_plan(random.Random(SEED_RANDOM_SEED))
    second = build_enrolment_plan(random.Random(SEED_RANDOM_SEED))
    assert first == second


def test_seed_uses_configurable_dates_days_and_periods(session):
    report = seed_database(
        session,
        start_date=date(2026, 2, 2),
        exam_day_count=4,
        periods_per_day=4,
    )
    session.commit()

    days = exam_calendar.list_exam_days(session)
    assert [day.exam_date for day in days] == [
        date(2026, 2, 2),
        date(2026, 2, 3),
        date(2026, 2, 4),
        date(2026, 2, 5),
    ]
    assert all(len(day.periods) == 4 for day in days)
    assert report.exam_periods_created == 16
    assert statistics.count_exam_periods(session) == 16


def test_seed_can_include_weekends_when_asked(session):
    seed_database(session, start_date=date(2026, 2, 6), exam_day_count=4, include_weekends=True)
    session.commit()

    dates = [day.exam_date for day in exam_calendar.list_exam_days(session)]
    assert dates == [
        date(2026, 2, 6),  # Friday
        date(2026, 2, 7),  # Saturday
        date(2026, 2, 8),  # Sunday
        date(2026, 2, 9),  # Monday
    ]


def test_enrolment_distribution_has_heavy_and_light_courses(seeded):
    rows = statistics.enrollment_counts(seeded)
    counts = {row.course.course_code: row.student_count for row in rows}
    non_zero = [count for count in counts.values() if count > 0]

    assert max(non_zero) >= 40  # some courses have many students
    assert min(non_zero) <= 15  # some courses have relatively few


def test_students_have_different_but_shared_course_combinations(seeded):
    students = student_service.list_students(seeded)

    combinations = set()
    for student in students:
        codes = tuple(
            course.course_code for course in student_service.courses_for_student(seeded, student)
        )
        assert 4 <= len(codes) <= 7
        combinations.add(codes)

    assert len(combinations) >= 50  # combinations are mostly different
    rows = statistics.enrollment_counts(seeded)
    assert sum(1 for row in rows if row.student_count >= 2) >= 15  # courses are shared


def test_empty_courses_exist_and_are_excluded_from_scheduling(seeded):
    empty = statistics.courses_without_enrollments(seeded)
    assert {course.course_code for course in empty} == EXPECTED_EMPTY_COURSES

    schedulable = statistics.schedulable_courses(seeded)
    schedulable_codes = {course.course_code for course in schedulable}
    assert len(schedulable) == 18
    assert schedulable_codes.isdisjoint(EXPECTED_EMPTY_COURSES)

    # Excluded from scheduling, but still kept in the database.
    assert statistics.count_courses(seeded) == 20
    assert statistics.count_courses_with_enrollments(seeded) == 18
    assert statistics.count_courses_without_enrollments(seeded) == 2


def test_halls_have_different_capacities(seeded):
    capacities = sorted(hall.capacity for hall in hall_service.list_halls(seeded))
    assert len(capacities) == 5
    assert len(set(capacities)) == 5  # all different, so capacity matters
    assert max(capacities) >= 300
    assert min(capacities) <= 60
