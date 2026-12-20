"""Examination calendar: days and their periods.

The calendar is data, not schema. A day is created with a configurable number
of periods (three by default), so an administrator can later add a day with
four periods without a migration.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..config import Settings, get_settings
from ..domain import DuplicateRecordError, HistoricalRecordError
from ..models import ExamDay, ExamPeriod, ExamSchedule


def build_period_times(
    count: int,
    *,
    first_start: time,
    duration_minutes: int,
    gap_minutes: int,
) -> list[tuple[time, time]]:
    """Generate ``count`` back-to-back period times.

    With the defaults (09:00, 120 minutes, 60 minute gap) three periods become
    09:00-11:00, 12:00-14:00 and 15:00-17:00. Nothing here assumes the number
    three; ``count`` is a parameter.
    """
    if count < 1:
        raise ValueError("An examination day needs at least one period.")
    if duration_minutes <= 0:
        raise ValueError("duration_minutes must be greater than zero.")

    periods: list[tuple[time, time]] = []
    cursor = datetime.combine(date(2000, 1, 1), first_start)
    for _ in range(count):
        end = cursor + timedelta(minutes=duration_minutes)
        if end.date() != cursor.date():
            raise ValueError(
                "Periods would run past midnight. Use fewer periods or an earlier start."
            )
        periods.append((cursor.time(), end.time()))
        cursor = end + timedelta(minutes=gap_minutes)
    return periods


def create_exam_day(
    session: Session,
    exam_date: date,
    *,
    periods_per_day: int | None = None,
    settings: Settings | None = None,
) -> ExamDay:
    """Create one examination day together with its available periods."""
    settings = settings or get_settings()
    periods_per_day = settings.default_periods_per_day if periods_per_day is None else periods_per_day

    if session.scalar(select(ExamDay).where(ExamDay.exam_date == exam_date)) is not None:
        raise DuplicateRecordError(f"Examination day {exam_date.isoformat()} already exists.")

    period_times = build_period_times(
        periods_per_day,
        first_start=settings.first_period_start,
        duration_minutes=settings.period_duration_minutes,
        gap_minutes=settings.period_gap_minutes,
    )

    exam_day = ExamDay(exam_date=exam_date)
    exam_day.periods = [
        ExamPeriod(period_number=number, start_time=start, end_time=end)
        for number, (start, end) in enumerate(period_times, start=1)
    ]
    session.add(exam_day)
    session.flush()
    return exam_day


def add_exam_period(
    session: Session,
    exam_day: ExamDay,
    period_number: int,
    start_time: time,
    end_time: time,
) -> ExamPeriod:
    """Add a single period to an existing day.

    The unique constraint on (exam_day_id, period_number) rejects duplicates;
    the explicit check keeps the error readable.
    """
    if end_time <= start_time:
        raise ValueError("end_time must be later than start_time.")

    duplicate = session.scalar(
        select(ExamPeriod).where(
            ExamPeriod.exam_day_id == exam_day.id,
            ExamPeriod.period_number == period_number,
        )
    )
    if duplicate is not None:
        raise DuplicateRecordError(
            f"Day {exam_day.exam_date.isoformat()} already has period {period_number}."
        )

    # Assign the relationship (not just exam_day_id) so an already-loaded
    # exam_day.periods collection stays in sync in memory.
    period = ExamPeriod(
        exam_day=exam_day,
        period_number=period_number,
        start_time=start_time,
        end_time=end_time,
    )
    session.add(period)
    session.flush()
    return period


def update_exam_period(
    session: Session,
    period: ExamPeriod,
    *,
    start_time: time | None = None,
    end_time: time | None = None,
) -> ExamPeriod:
    """Change a period's times, unless a saved timetable already uses it.

    Changing the times of a period that appears in a generated timetable would
    rewrite history, so it is refused. Add a new period and regenerate the
    timetable instead.
    """
    new_start = start_time if start_time is not None else period.start_time
    new_end = end_time if end_time is not None else period.end_time
    if new_end <= new_start:
        raise ValueError("end_time must be later than start_time.")
    if (new_start, new_end) == (period.start_time, period.end_time):
        return period

    schedule_count = (
        session.scalar(
            select(func.count())
            .select_from(ExamSchedule)
            .where(ExamSchedule.exam_period_id == period.id)
        )
        or 0
    )
    if schedule_count:
        raise HistoricalRecordError(
            f"Period {period.period_number} on "
            f"{period.exam_day.exam_date.isoformat()} is used by {schedule_count} saved exam "
            "schedule(s), so its times cannot change."
        )

    period.start_time = new_start
    period.end_time = new_end
    session.flush()
    return period


def list_exam_days(session: Session) -> list[ExamDay]:
    """All days with their periods pre-loaded (no N+1 queries)."""
    statement = (
        select(ExamDay).options(selectinload(ExamDay.periods)).order_by(ExamDay.exam_date)
    )
    return list(session.scalars(statement))


def delete_exam_day(session: Session, exam_day: ExamDay) -> None:
    """Delete a day and its periods, unless a saved timetable uses them.

    Historical protection: if any period of this day appears in
    ``exam_schedules``, the deletion is refused. Otherwise the periods are
    removed with the day (cascade), which is the expected administrative
    behaviour.
    """
    schedule_count = session.scalar(
        select(func.count())
        .select_from(ExamSchedule)
        .join(ExamPeriod, ExamPeriod.id == ExamSchedule.exam_period_id)
        .where(ExamPeriod.exam_day_id == exam_day.id)
    )
    if schedule_count:
        raise HistoricalRecordError(
            f"Examination day {exam_day.exam_date.isoformat()} is used by "
            f"{schedule_count} saved exam schedule(s). Delete the affected timetable run first."
        )

    session.delete(exam_day)
    session.flush()
