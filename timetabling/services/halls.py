"""Hall operations."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain import DuplicateRecordError, HistoricalRecordError
from ..models import ExamSchedule, Hall, PowerStatus
from .power import coerce_power_status


def create_hall(
    session: Session,
    hall_name: str,
    capacity: int,
    *,
    default_power_status: PowerStatus | str = PowerStatus.UNRELIABLE,
) -> Hall:
    """Create a hall. Capacity is declared manually and must be positive.

    A new hall defaults to ``unreliable`` power unless a status is given.
    """
    name = hall_name.strip()
    if not name:
        raise ValueError("hall_name cannot be empty.")
    if capacity <= 0:
        raise ValueError("capacity must be greater than zero.")
    status = coerce_power_status(default_power_status)

    if session.scalar(select(Hall).where(Hall.hall_name == name)) is not None:
        raise DuplicateRecordError(f"Hall {name!r} already exists.")

    hall = Hall(hall_name=name, capacity=capacity, default_power_status=status)
    session.add(hall)
    session.flush()
    return hall


def list_halls(session: Session) -> list[Hall]:
    return list(session.scalars(select(Hall).order_by(Hall.hall_name)))


def update_hall(
    session: Session,
    hall: Hall,
    *,
    hall_name: str | None = None,
    capacity: int | None = None,
    default_power_status: PowerStatus | str | None = None,
) -> Hall:
    """Edit a hall's name, capacity and/or baseline power status.

    These are administrative facts, so they can be corrected even if a saved
    timetable already uses the hall.
    """
    new_name: str | None = None
    new_status: PowerStatus | None = None

    if hall_name is not None:
        name = hall_name.strip()
        if not name:
            raise ValueError("hall_name cannot be empty.")
        if name != hall.hall_name:
            duplicate = session.scalar(select(Hall).where(Hall.hall_name == name))
            if duplicate is not None and duplicate.id != hall.id:
                raise DuplicateRecordError(f"Hall {name!r} already exists.")
            new_name = name

    if capacity is not None and capacity <= 0:
        raise ValueError("capacity must be greater than zero.")

    if default_power_status is not None:
        new_status = coerce_power_status(default_power_status)

    if new_name is not None:
        hall.hall_name = new_name
    if capacity is not None:
        hall.capacity = capacity
    if new_status is not None:
        hall.default_power_status = new_status

    session.flush()
    return hall


def delete_hall(session: Session, hall: Hall) -> None:
    """Delete a hall only when no saved timetable uses it."""
    schedule_count = session.scalar(
        select(func.count()).select_from(ExamSchedule).where(ExamSchedule.hall_id == hall.id)
    )
    if schedule_count:
        raise HistoricalRecordError(
            f"Hall {hall.hall_name!r} is used by {schedule_count} saved exam schedule(s). "
            "Delete the affected timetable run first."
        )

    session.delete(hall)
    session.flush()
