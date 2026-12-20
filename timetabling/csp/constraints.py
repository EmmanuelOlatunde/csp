"""Hard-constraint checking for candidate and complete assignments.

Nothing here searches. The functions answer one question: *given the courses
already placed, is this candidate legal?* A future backtracking solver can
call :func:`check_candidate` after each tentative assignment and
:func:`check_complete_assignment` when a full timetable has been built.

The approved rules implemented here:

* a student cannot sit two overlapping examinations;
* a student cannot take two middle-digit-1 courses on the same day;
* a hall cannot host two overlapping examinations;
* a course must fit its hall;
* the hall's effective power must satisfy the course requirement;
* every examination needs one invigilator, and a period cannot hold more
  examinations than it has available invigilators;
* only existing periods and halls are legal values.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum as PyEnum
from typing import Mapping

from .domains import power_satisfies
from .representation import (
    AssignmentValue,
    CourseVariable,
    PeriodSlot,
    SchedulingProblem,
)


class HardConstraint(str, PyEnum):
    """Stable identifiers for the rules a violation can break."""

    INVALID_PERIOD = "invalid_period"
    INVALID_HALL = "invalid_hall"
    HALL_CAPACITY = "hall_capacity"
    POWER_REQUIREMENT = "power_requirement"
    STUDENT_TIME_CONFLICT = "student_time_conflict"
    MIDDLE_DIGIT_SAME_DAY = "middle_digit_same_day"
    HALL_DOUBLE_BOOKING = "hall_double_booking"
    INVIGILATOR_SHORTAGE = "invigilator_shortage"
    UNASSIGNED_COURSE = "unassigned_course"
    UNKNOWN_COURSE = "unknown_course"


@dataclass(frozen=True)
class Violation:
    """Structured failure information returned to the caller.

    ``course_id`` is the course whose candidate value failed. For period-wide
    problems (too many examinations for the available invigilators) it is
    ``None`` and ``period_id`` identifies the period.
    """

    code: HardConstraint
    message: str
    course_id: int | None = None
    related_course_id: int | None = None
    period_id: int | None = None
    hall_id: int | None = None


def check_candidate(
    problem: SchedulingProblem,
    assignment: Mapping[int, AssignmentValue],
    course_id: int,
    value: AssignmentValue,
) -> tuple[Violation, ...]:
    """Check one tentative ``(period, hall)`` value for one course.

    ``assignment`` is the current partial assignment. The course being tested
    may already appear in it; in that case its old value is ignored so the
    function also works for replacement checks.

    Returns an empty tuple when the value is legal.
    """
    variable = problem.variable(course_id)
    if variable is None:
        raise ValueError(
            f"Course id {course_id} is not a schedulable variable in this problem."
        )

    violations = list(_unary_violations(problem, variable, value))
    for other_id in sorted(assignment):
        if other_id == course_id:
            continue
        other = problem.variable(other_id)
        if other is None:
            continue
        violations.extend(
            _binary_violations(problem, variable, value, other, assignment[other_id])
        )
    violations.extend(
        _staffing_violation_for_period(problem, assignment, course_id, value)
    )
    return tuple(violations)


def check_complete_assignment(
    problem: SchedulingProblem,
    assignment: Mapping[int, AssignmentValue],
) -> tuple[Violation, ...]:
    """Validate a whole assignment and report every hard-constraint failure.

    The check covers missing variables, unknown course ids, unary rules,
    each pair of courses once, and the per-period invigilator count.
    """
    known_ids = set(problem.variables_by_id)
    violations: list[Violation] = []

    for course_id in sorted(assignment):
        if course_id not in known_ids:
            violations.append(
                Violation(
                    HardConstraint.UNKNOWN_COURSE,
                    f"Course id {course_id} is not a schedulable variable.",
                    course_id=course_id,
                )
            )

    for variable in problem.variables:
        value = assignment.get(variable.course_id)
        if value is None:
            violations.append(
                Violation(
                    HardConstraint.UNASSIGNED_COURSE,
                    f"{variable.course_code} has no examination assignment.",
                    course_id=variable.course_id,
                )
            )
            continue
        violations.extend(_unary_violations(problem, variable, value))

    assigned_ids = sorted(course_id for course_id in assignment if course_id in known_ids)
    for index, course_id in enumerate(assigned_ids):
        variable = problem.variable(course_id)
        value = assignment[course_id]
        for other_id in assigned_ids[index + 1 :]:
            violations.extend(
                _binary_violations(
                    problem,
                    variable,
                    value,
                    problem.variable(other_id),
                    assignment[other_id],
                )
            )

    violations.extend(_staffing_violations(problem, assignment))
    return tuple(violations)


# ---------------------------------------------------------------------------
# Internal rule helpers
# ---------------------------------------------------------------------------
def _unary_violations(
    problem: SchedulingProblem, variable: CourseVariable, value: AssignmentValue
) -> list[Violation]:
    violations: list[Violation] = []
    period = problem.period(value.period_id)
    hall = problem.hall(value.hall_id)

    if period is None:
        violations.append(
            Violation(
                HardConstraint.INVALID_PERIOD,
                f"Period id {value.period_id} does not exist.",
                course_id=variable.course_id,
                period_id=value.period_id,
            )
        )
    if hall is None:
        violations.append(
            Violation(
                HardConstraint.INVALID_HALL,
                f"Hall id {value.hall_id} does not exist.",
                course_id=variable.course_id,
                hall_id=value.hall_id,
            )
        )

    if hall is not None and variable.enrollment > hall.capacity:
        violations.append(
            Violation(
                HardConstraint.HALL_CAPACITY,
                f"{variable.course_code} has {variable.enrollment} students but "
                f"{hall.name} holds {hall.capacity}.",
                course_id=variable.course_id,
                hall_id=hall.id,
            )
        )

    if period is not None and hall is not None:
        status = problem.effective_power(hall.id, period.id)
        if not power_satisfies(variable.power_requirement, status):
            violations.append(
                Violation(
                    HardConstraint.POWER_REQUIREMENT,
                    f"{variable.course_code} requires "
                    f"{variable.power_requirement.value} power but {hall.name} has "
                    f"{status.value} in {period.label}.",
                    course_id=variable.course_id,
                    period_id=period.id,
                    hall_id=hall.id,
                )
            )

    return violations


def _binary_violations(
    problem: SchedulingProblem,
    variable: CourseVariable,
    value: AssignmentValue,
    other: CourseVariable,
    other_value: AssignmentValue,
) -> list[Violation]:
    period = problem.period(value.period_id)
    other_period = problem.period(other_value.period_id)
    if period is None or other_period is None:
        return []

    violations: list[Violation] = []
    overlap = period.overlaps(other_period)
    hall = problem.hall(value.hall_id)

    if value.hall_id == other_value.hall_id and overlap and hall is not None:
        violations.append(
            Violation(
                HardConstraint.HALL_DOUBLE_BOOKING,
                f"{variable.course_code} and {other.course_code} both use "
                f"{hall.name} in overlapping periods ({period.label} and "
                f"{other_period.label}).",
                course_id=variable.course_id,
                related_course_id=other.course_id,
                period_id=period.id,
                hall_id=hall.id,
            )
        )

    shared_students = variable.student_ids & other.student_ids
    if shared_students and overlap:
        violations.append(
            Violation(
                HardConstraint.STUDENT_TIME_CONFLICT,
                f"{len(shared_students)} student(s) are registered for both "
                f"{variable.course_code} and {other.course_code}, whose "
                f"examinations overlap ({period.label} and {other_period.label}).",
                course_id=variable.course_id,
                related_course_id=other.course_id,
                period_id=period.id,
            )
        )

    if (
        shared_students
        and variable.middle_digit == 1
        and other.middle_digit == 1
        and period.day_id == other_period.day_id
    ):
        violations.append(
            Violation(
                HardConstraint.MIDDLE_DIGIT_SAME_DAY,
                f"{len(shared_students)} student(s) take both "
                f"{variable.course_code} and {other.course_code}; both have "
                f"middle digit 1 and are scheduled on "
                f"{period.exam_date.isoformat()}.",
                course_id=variable.course_id,
                related_course_id=other.course_id,
                period_id=period.id,
            )
        )

    return violations


def _staffing_violation_for_period(
    problem: SchedulingProblem,
    assignment: Mapping[int, AssignmentValue],
    course_id: int,
    value: AssignmentValue,
) -> list[Violation]:
    """Incremental check for the period receiving the candidate."""
    period = problem.period(value.period_id)
    if period is None:
        return []

    examination_count = (
        sum(
            1
            for other_id, other_value in assignment.items()
            if other_id != course_id and other_value.period_id == value.period_id
        )
        + 1
    )
    available = len(problem.available_invigilators_for(value.period_id))
    if examination_count <= available:
        return []

    return [
        Violation(
            HardConstraint.INVIGILATOR_SHORTAGE,
            f"{period.label} would hold {examination_count} examination(s) but "
            f"only {available} invigilator(s) are available.",
            course_id=course_id,
            period_id=period.id,
        )
    ]


def _staffing_violations(
    problem: SchedulingProblem, assignment: Mapping[int, AssignmentValue]
) -> list[Violation]:
    """One check per period for a complete assignment."""
    by_period: dict[int, list[int]] = {}
    for course_id, value in assignment.items():
        if problem.variable(course_id) is None:
            continue
        by_period.setdefault(value.period_id, []).append(course_id)

    violations: list[Violation] = []
    for period_id in sorted(by_period):
        period = problem.period(period_id)
        if period is None:
            continue
        course_ids = by_period[period_id]
        available = len(problem.available_invigilators_for(period_id))
        if len(course_ids) <= available:
            continue
        codes = ", ".join(
            sorted(
                problem.variable(course_id).course_code
                for course_id in course_ids
                if problem.variable(course_id) is not None
            )
        )
        violations.append(
            Violation(
                HardConstraint.INVIGILATOR_SHORTAGE,
                f"{period.label} holds {len(course_ids)} examination(s) "
                f"({codes}) but only {available} invigilator(s) are available.",
                period_id=period_id,
            )
        )
    return violations
