"""Soft-constraint scoring for completed timetable assignments.

The three approved soft constraints are independent of hard-constraint
validation. This module only scores a complete assignment; it never decides
whether an assignment is legal and never changes the search algorithms.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import time
from typing import Mapping

from .representation import AssignmentValue, PeriodSlot, SchedulingProblem

MIN_STUDENT_BREAK_MINUTES = 60


@dataclass(frozen=True)
class SoftScore:
    """Penalty components for one complete assignment.

    All penalties are lower-is-better. The initial total uses equal weights of
    1.0 for each component; the separate fields remain visible because their
    scales differ.
    """

    break_penalty: int
    department_penalty: int
    daily_penalty: int
    total: float


def _minutes_since_midnight(value: time) -> int:
    return value.hour * 60 + value.minute


def _student_break_penalty(
    problem: SchedulingProblem,
    periods_by_course: Mapping[int, PeriodSlot],
) -> int:
    periods_by_student: dict[int, list[PeriodSlot]] = {}
    for variable in problem.variables:
        period = periods_by_course[variable.course_id]
        for student_id in variable.student_ids:
            periods_by_student.setdefault(student_id, []).append(period)

    penalty = 0
    for student_periods in periods_by_student.values():
        student_periods.sort(
            key=lambda period: (period.exam_date, period.start_time, period.id)
        )
        for previous, current in zip(student_periods, student_periods[1:]):
            if previous.day_id != current.day_id:
                continue
            gap_minutes = _minutes_since_midnight(
                current.start_time
            ) - _minutes_since_midnight(previous.end_time)
            penalty += max(0, MIN_STUDENT_BREAK_MINUTES - gap_minutes)
    return penalty


def _department_penalty(
    problem: SchedulingProblem,
    periods_by_course: Mapping[int, PeriodSlot],
) -> int:
    department_day_counts: Counter[tuple[int, int]] = Counter()
    for variable in problem.variables:
        if variable.department_id is None:
            continue
        period = periods_by_course[variable.course_id]
        department_day_counts[(variable.department_id, period.day_id)] += 1

    return sum(
        count * (count - 1) // 2
        for count in department_day_counts.values()
    )


def _daily_penalty(
    problem: SchedulingProblem,
    periods_by_course: Mapping[int, PeriodSlot],
) -> int:
    day_counts = {period.day_id: 0 for period in problem.periods}
    for variable in problem.variables:
        day_counts[periods_by_course[variable.course_id].day_id] += 1
    return sum(count * count for count in day_counts.values())


def evaluate_soft_constraints(
    problem: SchedulingProblem,
    assignment: Mapping[int, AssignmentValue],
) -> SoftScore:
    """Score one complete assignment against the three soft constraints.

    Every course variable must have exactly one assignment and every assigned
    period must exist in ``problem``. Incomplete or structurally invalid
    mappings raise ``ValueError``. Hard-constraint legality is deliberately not
    checked here.
    """
    expected_course_ids = set(problem.variables_by_id)
    assigned_course_ids = set(assignment)
    missing = sorted(expected_course_ids - assigned_course_ids)
    unknown = sorted(assigned_course_ids - expected_course_ids)
    problems: list[str] = []
    if missing:
        problems.append(f"missing course id(s): {missing}")
    if unknown:
        problems.append(f"unknown course id(s): {unknown}")
    if problems:
        raise ValueError(
            "Soft-constraint scoring requires a complete assignment ("
            + "; ".join(problems)
            + ")."
        )

    periods_by_course: dict[int, PeriodSlot] = {}
    for variable in problem.variables:
        value = assignment[variable.course_id]
        period = problem.period(value.period_id)
        if period is None:
            raise ValueError(
                f"{variable.course_code} is assigned to unknown period id "
                f"{value.period_id}."
            )
        periods_by_course[variable.course_id] = period

    break_penalty = _student_break_penalty(problem, periods_by_course)
    department_penalty = _department_penalty(problem, periods_by_course)
    daily_penalty = _daily_penalty(problem, periods_by_course)
    total = 1.0 * (break_penalty + department_penalty + daily_penalty)

    return SoftScore(
        break_penalty=break_penalty,
        department_penalty=department_penalty,
        daily_penalty=daily_penalty,
        total=total,
    )
