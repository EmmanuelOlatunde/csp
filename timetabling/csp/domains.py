"""Initial domains for the CSP.

A domain is the set of ``(period, hall)`` pairs a course could legally take
before any other course is assigned. Three rules are unary and can therefore
be applied here:

* the hall must be large enough for the course's enrollment;
* the effective power status must satisfy the course's requirement;
* the period must have at least one available invigilator, because every
  examination needs one.

Student conflicts, middle-digit restrictions, hall double-booking and the
per-period invigilator count depend on other assignments, so they belong to
the constraint checker instead.
"""

from __future__ import annotations

from ..models import PowerRequirement, PowerStatus
from .representation import AssignmentValue, CourseVariable, SchedulingProblem

# Approved compatibility table:
#   none            -> any status
#   any_power       -> reliable, backup, unreliable
#   reliable_power  -> reliable, backup
_POWER_ACCEPTANCE: dict[PowerRequirement, frozenset[PowerStatus]] = {
    PowerRequirement.NONE: frozenset(PowerStatus),
    PowerRequirement.ANY_POWER: frozenset(
        {PowerStatus.RELIABLE, PowerStatus.BACKUP, PowerStatus.UNRELIABLE}
    ),
    PowerRequirement.RELIABLE_POWER: frozenset(
        {PowerStatus.RELIABLE, PowerStatus.BACKUP}
    ),
}


def power_satisfies(requirement: PowerRequirement, status: PowerStatus) -> bool:
    """Whether a hall's effective status meets a course's requirement."""
    return status in _POWER_ACCEPTANCE[requirement]


def build_domain(
    problem: SchedulingProblem, variable: CourseVariable
) -> tuple[AssignmentValue, ...]:
    """Every legal ``(period, hall)`` pair for one course, in a stable order.

    Periods are ordered by date and number, halls by name, so the same data
    always produces the same domain.
    """
    values: list[AssignmentValue] = []
    for period in problem.periods:
        if not problem.available_invigilators_for(period.id):
            continue
        for hall in problem.halls:
            if hall.capacity < variable.enrollment:
                continue
            if not power_satisfies(
                variable.power_requirement,
                problem.effective_power(hall.id, period.id),
            ):
                continue
            values.append(AssignmentValue(period_id=period.id, hall_id=hall.id))
    return tuple(values)


def build_initial_domains(
    problem: SchedulingProblem,
) -> dict[int, tuple[AssignmentValue, ...]]:
    """Build the initial domain for every variable, keyed by course id."""
    return {
        variable.course_id: build_domain(problem, variable)
        for variable in problem.variables
    }
