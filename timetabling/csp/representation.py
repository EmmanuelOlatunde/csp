"""Immutable snapshot of the data a CSP run reasons about.

This module is a *loader*, not a solver. It reads the existing tables once and
turns them into plain Python values, so later stages (domains, constraint
checks, and eventually search) never need an open SQLAlchemy session.

Two rules are enforced here because they are properties of the input data,
not decisions the solver can make:

* only courses with at least one registration become variables;
* examination periods on the same day must not overlap.

Everything else is copied faithfully. No table is modified.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from types import MappingProxyType
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models import (
    Course,
    ExamDay,
    ExamPeriod,
    Hall,
    HallPowerAvailability,
    InvigilatorAvailability,
    PowerRequirement,
    PowerStatus,
    StudentCourse,
)


class SchedulingDataError(ValueError):
    """Raised when the stored data cannot form a valid CSP instance."""


@dataclass(frozen=True)
class PeriodSlot:
    """One examination period, with its day and exact time interval."""

    id: int
    day_id: int
    exam_date: date
    period_number: int
    start_time: time
    end_time: time

    def overlaps(self, other: "PeriodSlot") -> bool:
        """True when both slots are on the same day and their times intersect.

        Touching intervals (one ends exactly when the other starts) do not
        overlap. Periods on different days never overlap.
        """
        return (
            self.day_id == other.day_id
            and self.start_time < other.end_time
            and other.start_time < self.end_time
        )

    @property
    def label(self) -> str:
        return f"{self.exam_date.isoformat()} period {self.period_number}"


@dataclass(frozen=True)
class HallOption:
    """A hall and the facts a CSP needs: capacity and baseline power."""

    id: int
    name: str
    capacity: int
    default_power_status: PowerStatus


@dataclass(frozen=True)
class CourseVariable:
    """One CSP variable: a course that must receive one examination slot.

    ``student_ids`` is the registration set used by the per-student
    constraints. ``enrollment`` is simply ``len(student_ids)``; keeping both
    makes the capacity rule readable without a second query.
    """

    course_id: int
    course_code: str
    middle_digit: int
    enrollment: int
    power_requirement: PowerRequirement
    department_id: int | None
    department_name: str | None
    student_ids: frozenset[int]


@dataclass(frozen=True, order=True)
class AssignmentValue:
    """One candidate value for a variable: a period and a hall."""

    period_id: int
    hall_id: int


@dataclass(frozen=True)
class SchedulingProblem:
    """Everything the CSP foundation needs, detached from the database.

    The constructor sorts variables, periods and halls into a deterministic
    order and freezes the mappings, so two runs over the same data behave
    identically.
    """

    variables: tuple[CourseVariable, ...]
    periods: tuple[PeriodSlot, ...]
    halls: tuple[HallOption, ...]
    # Only explicit period overrides are stored; otherwise the hall default
    # applies. Key: (hall_id, period_id).
    power_overrides: Mapping[tuple[int, int], PowerStatus]
    # Period id -> invigilators with an explicit availability row.
    # A missing key means no invigilator is available.
    available_invigilators: Mapping[int, frozenset[int]]

    def __post_init__(self) -> None:
        variables = tuple(sorted(self.variables, key=lambda item: item.course_code))
        periods = tuple(
            sorted(self.periods, key=lambda item: (item.exam_date, item.period_number, item.id))
        )
        halls = tuple(sorted(self.halls, key=lambda item: (item.name, item.id)))

        object.__setattr__(self, "variables", variables)
        object.__setattr__(self, "periods", periods)
        object.__setattr__(self, "halls", halls)
        object.__setattr__(
            self, "power_overrides", MappingProxyType(dict(self.power_overrides))
        )
        object.__setattr__(
            self,
            "available_invigilators",
            MappingProxyType(
                {
                    period_id: frozenset(invigilator_ids)
                    for period_id, invigilator_ids in self.available_invigilators.items()
                }
            ),
        )
        object.__setattr__(
            self, "_variables_by_id", MappingProxyType({v.course_id: v for v in variables})
        )
        object.__setattr__(
            self, "_periods_by_id", MappingProxyType({p.id: p for p in periods})
        )
        object.__setattr__(self, "_halls_by_id", MappingProxyType({h.id: h for h in halls}))

    @property
    def variables_by_id(self) -> Mapping[int, CourseVariable]:
        return self._variables_by_id

    @property
    def periods_by_id(self) -> Mapping[int, PeriodSlot]:
        return self._periods_by_id

    @property
    def halls_by_id(self) -> Mapping[int, HallOption]:
        return self._halls_by_id

    def variable(self, course_id: int) -> CourseVariable | None:
        return self._variables_by_id.get(course_id)

    def period(self, period_id: int) -> PeriodSlot | None:
        return self._periods_by_id.get(period_id)

    def hall(self, hall_id: int) -> HallOption | None:
        return self._halls_by_id.get(hall_id)

    def effective_power(self, hall_id: int, period_id: int) -> PowerStatus:
        """Period override if one exists, otherwise the hall's default."""
        hall = self._halls_by_id[hall_id]
        return self.power_overrides.get((hall_id, period_id), hall.default_power_status)

    def available_invigilators_for(self, period_id: int) -> frozenset[int]:
        return self.available_invigilators.get(period_id, frozenset())


def load_scheduling_problem(session: Session) -> SchedulingProblem:
    """Read the database into a :class:`SchedulingProblem`.

    The query set is intentionally small and read-only:
    courses + registrations, days/periods, halls, power overrides and
    invigilator availability. Nothing is cached between calls.
    """
    courses = list(
        session.scalars(
            select(Course)
            .options(selectinload(Course.department))
            .order_by(Course.course_code)
        )
    )

    students_by_course: dict[int, set[int]] = {}
    for course_id, student_id in session.execute(
        select(StudentCourse.course_id, StudentCourse.student_id)
    ):
        students_by_course.setdefault(course_id, set()).add(student_id)

    variables = tuple(
        CourseVariable(
            course_id=course.id,
            course_code=course.course_code,
            middle_digit=course.middle_digit,
            enrollment=len(students_by_course[course.id]),
            power_requirement=course.power_requirement,
            department_id=course.department_id,
            department_name=course.department.name if course.department else None,
            student_ids=frozenset(students_by_course[course.id]),
        )
        for course in courses
        if students_by_course.get(course.id)
    )

    periods = tuple(
        PeriodSlot(
            id=period.id,
            day_id=period.exam_day_id,
            exam_date=exam_date,
            period_number=period.period_number,
            start_time=period.start_time,
            end_time=period.end_time,
        )
        for period, exam_date in session.execute(
            select(ExamPeriod, ExamDay.exam_date)
            .join(ExamDay, ExamDay.id == ExamPeriod.exam_day_id)
            .order_by(ExamDay.exam_date, ExamPeriod.period_number)
        )
    )

    halls = tuple(
        HallOption(
            id=hall.id,
            name=hall.hall_name,
            capacity=hall.capacity,
            default_power_status=hall.default_power_status,
        )
        for hall in session.scalars(select(Hall).order_by(Hall.hall_name))
    )

    power_overrides = {
        (row.hall_id, row.exam_period_id): row.status
        for row in session.scalars(select(HallPowerAvailability))
    }

    availability: dict[int, set[int]] = {}
    for invigilator_id, period_id in session.execute(
        select(
            InvigilatorAvailability.invigilator_id,
            InvigilatorAvailability.exam_period_id,
        )
    ):
        availability.setdefault(period_id, set()).add(invigilator_id)

    problem = SchedulingProblem(
        variables=variables,
        periods=periods,
        halls=halls,
        power_overrides=power_overrides,
        available_invigilators={
            period_id: frozenset(invigilator_ids)
            for period_id, invigilator_ids in availability.items()
        },
    )
    _validate_calendar(problem)
    return problem


def _validate_calendar(problem: SchedulingProblem) -> None:
    """Reject a calendar whose periods overlap on the same day.

    The database only checks ``end_time > start_time`` and a unique period
    number; it does not prevent two periods on one day from intersecting.
    The CSP treats that as invalid input rather than trying to schedule
    against contradictory time slots.
    """
    periods_by_day: dict[int, list[PeriodSlot]] = {}
    for period in problem.periods:
        periods_by_day.setdefault(period.day_id, []).append(period)

    for day_periods in periods_by_day.values():
        for index, first in enumerate(day_periods):
            for second in day_periods[index + 1 :]:
                if first.overlaps(second):
                    raise SchedulingDataError(
                        f"Periods {first.period_number} and {second.period_number} on "
                        f"{first.exam_date.isoformat()} overlap. Examination periods on "
                        "the same day must not overlap."
                    )
