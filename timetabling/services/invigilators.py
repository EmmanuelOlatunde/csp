"""Invigilator records, explicit availability and examination assignments.

Availability is explicit: an ``invigilator_availability`` row means the
invigilator is available for that period; no row means unavailable.

The assignment function is intentionally not a solver. It stores one
invigilator on one already-decided examination schedule while rejecting
unavailable invigilators, duplicates and simultaneous supervision of two
examinations in the same timetable run. A future CSP solver will call these
same rules when it searches for assignments.
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain import DuplicateRecordError, HistoricalRecordError
from ..models import (
    ExamDay,
    ExamInvigilator,
    ExamPeriod,
    ExamSchedule,
    Invigilator,
    InvigilatorAvailability,
)


def create_invigilator(session: Session, staff_id: str, full_name: str) -> Invigilator:
    staff_id = staff_id.strip()
    full_name = full_name.strip()
    if not staff_id:
        raise ValueError("staff_id cannot be empty.")
    if not full_name:
        raise ValueError("full_name cannot be empty.")

    if session.scalar(select(Invigilator).where(Invigilator.staff_id == staff_id)) is not None:
        raise DuplicateRecordError(f"Invigilator {staff_id!r} already exists.")

    invigilator = Invigilator(staff_id=staff_id, full_name=full_name)
    session.add(invigilator)
    session.flush()
    return invigilator


def find_invigilator(session: Session, staff_id: str) -> Invigilator | None:
    return session.scalar(select(Invigilator).where(Invigilator.staff_id == staff_id.strip()))


def list_invigilators(session: Session) -> list[Invigilator]:
    return list(session.scalars(select(Invigilator).order_by(Invigilator.staff_id)))


def search_invigilators(session: Session, query: str) -> list[Invigilator]:
    """Case-insensitive partial match on staff ID or full name."""
    term = query.strip()
    statement = select(Invigilator).order_by(Invigilator.staff_id)
    if term:
        pattern = f"%{term}%"
        statement = statement.where(
            Invigilator.staff_id.ilike(pattern) | Invigilator.full_name.ilike(pattern)
        )
    return list(session.scalars(statement))


def update_invigilator(
    session: Session,
    invigilator: Invigilator,
    *,
    staff_id: str | None = None,
    full_name: str | None = None,
) -> Invigilator:
    """Edit the staff ID and/or full name; assignments follow the surrogate key."""
    new_staff_id = invigilator.staff_id
    new_full_name = invigilator.full_name

    if staff_id is not None:
        new_staff_id = staff_id.strip()
        if not new_staff_id:
            raise ValueError("staff_id cannot be empty.")
    if full_name is not None:
        new_full_name = full_name.strip()
        if not new_full_name:
            raise ValueError("full_name cannot be empty.")

    if new_staff_id != invigilator.staff_id:
        duplicate = session.scalar(
            select(Invigilator).where(Invigilator.staff_id == new_staff_id)
        )
        if duplicate is not None and duplicate.id != invigilator.id:
            raise DuplicateRecordError(f"Invigilator {new_staff_id!r} already exists.")

    invigilator.staff_id = new_staff_id
    invigilator.full_name = new_full_name
    session.flush()
    return invigilator


def assignment_count_for_invigilator(session: Session, invigilator: Invigilator) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(ExamInvigilator)
            .where(ExamInvigilator.invigilator_id == invigilator.id)
        )
        or 0
    )


def availability_count_for_invigilator(session: Session, invigilator: Invigilator) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(InvigilatorAvailability)
            .where(InvigilatorAvailability.invigilator_id == invigilator.id)
        )
        or 0
    )


def delete_invigilator(session: Session, invigilator: Invigilator) -> None:
    """Delete an invigilator and their availability unless already assigned.

    Saved examination assignments are history and protect the record: the
    service raises ``HistoricalRecordError`` and the database RESTRICT foreign
    key enforces the same rule.
    """
    assignment_count = assignment_count_for_invigilator(session, invigilator)
    if assignment_count:
        raise HistoricalRecordError(
            f"Invigilator {invigilator.staff_id!r} is assigned to {assignment_count} saved "
            "exam schedule(s). Delete the affected timetable run first."
        )

    session.delete(invigilator)
    session.flush()


# ---------------------------------------------------------------------------
# Explicit availability
# ---------------------------------------------------------------------------
def _availability_row(
    session: Session, invigilator: Invigilator, exam_period: ExamPeriod
) -> InvigilatorAvailability | None:
    return session.scalar(
        select(InvigilatorAvailability).where(
            InvigilatorAvailability.invigilator_id == invigilator.id,
            InvigilatorAvailability.exam_period_id == exam_period.id,
        )
    )


def is_available(
    session: Session, invigilator: Invigilator, exam_period: ExamPeriod
) -> bool:
    return _availability_row(session, invigilator, exam_period) is not None


def add_invigilator_availability(
    session: Session, invigilator: Invigilator, exam_period: ExamPeriod
) -> InvigilatorAvailability:
    """Record that ``invigilator`` is available for ``exam_period``."""
    if _availability_row(session, invigilator, exam_period) is not None:
        raise DuplicateRecordError(
            f"Invigilator {invigilator.staff_id!r} is already available for that period."
        )
    row = InvigilatorAvailability(invigilator=invigilator, exam_period=exam_period)
    session.add(row)
    session.flush()
    return row


def remove_invigilator_availability(
    session: Session, invigilator: Invigilator, exam_period: ExamPeriod
) -> None:
    row = _availability_row(session, invigilator, exam_period)
    if row is None:
        raise ValueError(
            f"Invigilator {invigilator.staff_id!r} is not marked available for that period."
        )
    session.delete(row)
    session.flush()


def available_periods_for_invigilator(
    session: Session, invigilator: Invigilator
) -> list[ExamPeriod]:
    """All periods where an explicit availability row exists."""
    statement = (
        select(ExamPeriod)
        .join(
            InvigilatorAvailability,
            InvigilatorAvailability.exam_period_id == ExamPeriod.id,
        )
        .join(ExamDay, ExamDay.id == ExamPeriod.exam_day_id)
        .where(InvigilatorAvailability.invigilator_id == invigilator.id)
        .order_by(ExamDay.exam_date, ExamPeriod.period_number)
    )
    return list(session.scalars(statement))


def available_invigilators(
    session: Session, exam_period: ExamPeriod
) -> list[Invigilator]:
    """Invigilators with an explicit availability row for ``exam_period``."""
    statement = (
        select(Invigilator)
        .join(
            InvigilatorAvailability,
            InvigilatorAvailability.invigilator_id == Invigilator.id,
        )
        .where(InvigilatorAvailability.exam_period_id == exam_period.id)
        .order_by(Invigilator.staff_id)
    )
    return list(session.scalars(statement))


def set_day_availability(
    session: Session,
    invigilator: Invigilator,
    exam_day: ExamDay,
    period_numbers: Collection[int],
) -> list[int]:
    """Set availability for one examination day exactly as selected.

    Periods on other days are untouched. Each selected number is added if
    missing, and unselected periods of this day are removed.
    """
    day_periods = list(
        session.scalars(select(ExamPeriod).where(ExamPeriod.exam_day_id == exam_day.id))
    )
    by_number = {period.period_number: period for period in day_periods}
    desired_numbers = {int(number) for number in period_numbers}
    unknown = sorted(desired_numbers - set(by_number))
    if unknown:
        raise ValueError(
            f"Examination day {exam_day.exam_date.isoformat()} has no period(s) "
            f"{', '.join(str(number) for number in unknown)}."
        )

    periods_by_id = {period.id: period for period in day_periods}
    existing = list(
        session.scalars(
            select(InvigilatorAvailability).where(
                InvigilatorAvailability.invigilator_id == invigilator.id,
                InvigilatorAvailability.exam_period_id.in_(periods_by_id),
            )
        )
    )
    existing_by_period = {row.exam_period_id: row for row in existing}

    desired_period_ids = {by_number[number].id for number in desired_numbers}
    for period_id, row in existing_by_period.items():
        if period_id not in desired_period_ids:
            session.delete(row)
    for period_id in desired_period_ids:
        if period_id not in existing_by_period:
            session.add(
                InvigilatorAvailability(
                    invigilator=invigilator,
                    exam_period=periods_by_id[period_id],
                )
            )
    session.flush()
    return sorted(desired_numbers)


# ---------------------------------------------------------------------------
# Assignment to an existing examination schedule
# ---------------------------------------------------------------------------
def assign_invigilator(
    session: Session,
    exam_schedule: ExamSchedule,
    invigilator: Invigilator,
) -> ExamInvigilator:
    """Assign one invigilator to one saved examination schedule.

    Rules enforced here (and by the database constraints):
    * the invigilator must have an explicit availability row for the period;
    * the same invigilator cannot be listed twice on one examination;
    * the same invigilator cannot supervise two examinations in the same
      period of one timetable run;
    * several different invigilators may be assigned to one examination.
    """
    period = session.get(ExamPeriod, exam_schedule.exam_period_id)
    if period is None:
        raise ValueError("The examination period for this schedule no longer exists.")
    if not is_available(session, invigilator, period):
        day = session.get(ExamDay, period.exam_day_id)
        day_text = day.exam_date.isoformat() if day is not None else "that day"
        raise ValueError(
            f"Invigilator {invigilator.staff_id!r} is not available for period "
            f"{period.period_number} on {day_text}."
        )

    duplicate = session.scalar(
        select(ExamInvigilator).where(
            ExamInvigilator.exam_schedule_id == exam_schedule.id,
            ExamInvigilator.invigilator_id == invigilator.id,
        )
    )
    if duplicate is not None:
        raise DuplicateRecordError(
            f"Invigilator {invigilator.staff_id!r} is already assigned to this examination."
        )

    conflicting = session.scalar(
        select(ExamInvigilator).where(
            ExamInvigilator.timetable_run_id == exam_schedule.timetable_run_id,
            ExamInvigilator.invigilator_id == invigilator.id,
            ExamInvigilator.exam_period_id == exam_schedule.exam_period_id,
        )
    )
    if conflicting is not None:
        raise ValueError(
            f"Invigilator {invigilator.staff_id!r} is already supervising another "
            f"examination in period {period.period_number} of this timetable run."
        )

    assignment = ExamInvigilator(
        exam_schedule=exam_schedule,
        invigilator=invigilator,
        timetable_run_id=exam_schedule.timetable_run_id,
        exam_period_id=exam_schedule.exam_period_id,
    )
    session.add(assignment)
    session.flush()
    return assignment
