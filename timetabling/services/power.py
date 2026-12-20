"""Power availability for halls and periods, plus course power requirements.

A hall has a baseline ``default_power_status``. A row in
``hall_power_availability`` overrides that baseline for one specific period.
The effective status is therefore:

    period override if one exists, otherwise the hall's default.

No solver logic lives here: these functions only record and query the data a
future CSP engine will use to decide whether an examination can be powered.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models import (
    ExamDay,
    ExamPeriod,
    Hall,
    HallPowerAvailability,
    PowerRequirement,
    PowerStatus,
)


def coerce_power_status(value: PowerStatus | str) -> PowerStatus:
    if isinstance(value, PowerStatus):
        return value
    try:
        return PowerStatus(value)
    except ValueError as exc:
        valid = ", ".join(status.value for status in PowerStatus)
        raise ValueError(f"Invalid power status {value!r}. Expected one of: {valid}.") from exc


def coerce_power_requirement(value: PowerRequirement | str) -> PowerRequirement:
    if isinstance(value, PowerRequirement):
        return value
    try:
        return PowerRequirement(value)
    except ValueError as exc:
        valid = ", ".join(requirement.value for requirement in PowerRequirement)
        raise ValueError(
            f"Invalid power requirement {value!r}. Expected one of: {valid}."
        ) from exc


def find_power_override(
    session: Session, hall: Hall, exam_period: ExamPeriod
) -> HallPowerAvailability | None:
    return session.scalar(
        select(HallPowerAvailability).where(
            HallPowerAvailability.hall_id == hall.id,
            HallPowerAvailability.exam_period_id == exam_period.id,
        )
    )


def list_power_overrides(session: Session, hall: Hall) -> list[HallPowerAvailability]:
    return list(
        session.scalars(
            select(HallPowerAvailability)
            .where(HallPowerAvailability.hall_id == hall.id)
            .order_by(HallPowerAvailability.exam_period_id)
        )
    )


def set_hall_power_override(
    session: Session,
    hall: Hall,
    exam_period: ExamPeriod,
    status: PowerStatus | str,
) -> HallPowerAvailability:
    """Add or change the power status of one hall in one period."""
    status = coerce_power_status(status)
    override = find_power_override(session, hall, exam_period)
    if override is None:
        override = HallPowerAvailability(
            hall=hall, exam_period=exam_period, status=status
        )
        session.add(override)
    else:
        override.status = status
    session.flush()
    return override


def clear_hall_power_override(
    session: Session, hall: Hall, exam_period: ExamPeriod
) -> bool:
    """Remove a period override so the hall default applies again.

    Returns ``True`` when an override existed and was removed.
    """
    override = find_power_override(session, hall, exam_period)
    if override is None:
        return False
    session.delete(override)
    session.flush()
    return True


def effective_power_status(
    session: Session, hall: Hall, exam_period: ExamPeriod
) -> PowerStatus:
    override = find_power_override(session, hall, exam_period)
    return override.status if override is not None else hall.default_power_status


@dataclass(frozen=True)
class HallPowerEntry:
    """One period's resolved power status for a hall."""

    exam_day: ExamDay
    exam_period: ExamPeriod
    status: PowerStatus
    override_status: PowerStatus | None

    @property
    def is_override(self) -> bool:
        return self.override_status is not None


def power_statuses_for_hall(session: Session, hall: Hall) -> list[HallPowerEntry]:
    """Every period's effective status for ``hall``, ordered by date and period."""
    overrides = {
        row.exam_period_id: row.status
        for row in session.scalars(
            select(HallPowerAvailability).where(HallPowerAvailability.hall_id == hall.id)
        )
    }
    days = list(
        session.scalars(
            select(ExamDay)
            .options(selectinload(ExamDay.periods))
            .order_by(ExamDay.exam_date)
        )
    )

    entries: list[HallPowerEntry] = []
    for day in days:
        for period in sorted(day.periods, key=lambda item: item.period_number):
            override_status = overrides.get(period.id)
            entries.append(
                HallPowerEntry(
                    exam_day=day,
                    exam_period=period,
                    status=override_status or hall.default_power_status,
                    override_status=override_status,
                )
            )
    return entries
