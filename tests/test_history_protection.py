"""Historical timetable records are protected from silent deletion (test 17).

The rule: once a timetable run contains a schedule, the course, hall, day and
period it references cannot be deleted until that run is deleted explicitly.
The service raises ``HistoricalRecordError``; SQLite's RESTRICT foreign keys
enforce the same rule even if the service is bypassed.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from timetabling.domain import HistoricalRecordError
from timetabling.models import Course, ExamDay, ExamPeriod, ExamSchedule, Hall
from timetabling.services import exam_calendar, statistics
from timetabling.services import courses as course_service
from timetabling.services import halls as hall_service
from timetabling.services import students as student_service
from timetabling.services import timetable_runs


@pytest.fixture()
def scheduled(seeded):
    """Seed plus one saved timetable containing a single examination."""
    run = timetable_runs.create_timetable_run(seeded, "2025/2026 first semester")
    course = course_service.find_course(seeded, "CSC301")
    hall = next(hall for hall in hall_service.list_halls(seeded) if hall.hall_name == "Main Auditorium")
    day = exam_calendar.list_exam_days(seeded)[0]
    period = day.periods[0]

    schedule = timetable_runs.record_exam_schedule(seeded, run, course, period, hall)
    seeded.commit()
    return SimpleNamespace(
        session=seeded,
        run=run,
        course=course,
        hall=hall,
        day=day,
        period=period,
        schedule=schedule,
        course_enrolments=statistics.enrollment_count_for_course(seeded, course),
    )


def test_deleting_a_course_used_by_a_timetable_is_refused(scheduled):
    session = scheduled.session

    with pytest.raises(HistoricalRecordError, match="CSC301"):
        course_service.delete_course(session, scheduled.course)

    # Nothing was changed by the failed attempt.
    assert session.get(Course, scheduled.course.id) is not None
    assert session.get(ExamSchedule, scheduled.schedule.id) is not None
    assert (
        statistics.enrollment_count_for_course(session, scheduled.course)
        == scheduled.course_enrolments
    )


def test_deleting_a_hall_used_by_a_timetable_is_refused(scheduled):
    session = scheduled.session

    with pytest.raises(HistoricalRecordError, match="Main Auditorium"):
        hall_service.delete_hall(session, scheduled.hall)

    assert session.get(Hall, scheduled.hall.id) is not None
    assert session.get(ExamSchedule, scheduled.schedule.id) is not None


def test_deleting_an_exam_day_used_by_a_timetable_is_refused(scheduled):
    session = scheduled.session
    periods_before = statistics.count_exam_periods(session)

    with pytest.raises(HistoricalRecordError):
        exam_calendar.delete_exam_day(session, scheduled.day)

    assert session.get(ExamDay, scheduled.day.id) is not None
    assert session.get(ExamPeriod, scheduled.period.id) is not None
    assert statistics.count_exam_periods(session) == periods_before


def test_the_database_restrict_rule_also_blocks_raw_deletes(scheduled):
    """Even SQL that ignores the service cannot destroy referenced rows."""
    session = scheduled.session

    with pytest.raises(IntegrityError):
        session.execute(delete(Course).where(Course.id == scheduled.course.id))
    session.rollback()

    with pytest.raises(IntegrityError):
        session.execute(delete(Hall).where(Hall.id == scheduled.hall.id))
    session.rollback()

    # Deleting the day cascades to its periods, which the RESTRICT rule stops.
    with pytest.raises(IntegrityError):
        session.execute(delete(ExamDay).where(ExamDay.id == scheduled.day.id))
    session.rollback()

    assert session.get(Course, scheduled.course.id) is not None
    assert session.get(Hall, scheduled.hall.id) is not None
    assert session.get(ExamDay, scheduled.day.id) is not None


def test_deleting_the_timetable_run_first_allows_the_cleanup(scheduled):
    session = scheduled.session

    session.delete(scheduled.run)
    session.commit()

    schedule_count = session.scalar(
        select(func.count()).select_from(ExamSchedule).where(ExamSchedule.id == scheduled.schedule.id)
    )
    assert schedule_count == 0  # deleting a run removes its schedules

    course_service.delete_course(session, scheduled.course)
    hall_service.delete_hall(session, scheduled.hall)
    exam_calendar.delete_exam_day(session, scheduled.day)
    session.commit()

    assert session.get(Course, scheduled.course.id) is None
    assert session.get(Hall, scheduled.hall.id) is None
    assert session.get(ExamDay, scheduled.day.id) is None


def test_unrelated_days_can_still_be_deleted_while_history_exists(scheduled):
    session = scheduled.session
    days_before = statistics.count_exam_days(session)
    periods_before = statistics.count_exam_periods(session)
    unused_day = exam_calendar.list_exam_days(session)[-1]

    exam_calendar.delete_exam_day(session, unused_day)
    session.commit()

    assert statistics.count_exam_days(session) == days_before - 1
    assert statistics.count_exam_periods(session) == periods_before - 3
    # The day referenced by the timetable is still protected.
    with pytest.raises(HistoricalRecordError):
        exam_calendar.delete_exam_day(session, scheduled.day)


def test_deleting_a_student_never_touches_timetable_history(scheduled):
    """Students can leave without invalidating a past timetable."""
    session = scheduled.session
    student = student_service.find_student(session, "STU0001")
    was_enrolled_in_historical_course = scheduled.course in student_service.courses_for_student(
        session, student
    )
    schedules_before = session.scalar(select(func.count()).select_from(ExamSchedule))

    student_service.delete_student(session, student)
    session.commit()

    assert session.scalar(select(func.count()).select_from(ExamSchedule)) == schedules_before
    # Only that student's own registration disappears, and only for that course.
    assert statistics.enrollment_count_for_course(session, scheduled.course) == (
        scheduled.course_enrolments - int(was_enrolled_in_historical_course)
    )
