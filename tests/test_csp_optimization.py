"""Bounded best-so-far soft-constraint optimisation tests."""

from __future__ import annotations

from datetime import date, time
from itertools import product

import pytest
from sqlalchemy import select

from timetabling.csp import (
    AssignmentValue,
    CourseVariable,
    HallOption,
    PeriodSlot,
    SchedulingProblem,
    SoftScore,
    backtracking_search,
    build_initial_domains,
    check_complete_assignment,
    evaluate_soft_constraints,
    load_scheduling_problem,
    optimize_timetable,
)
from timetabling.models import (
    ExamInvigilator,
    ExamSchedule,
    PowerRequirement,
    PowerStatus,
    TimetableStatus,
)
from timetabling.services import timetable_runs

DAY_ONE = date(2026, 1, 5)
DAY_TWO = date(2026, 1, 6)


def make_period(
    period_id: int,
    number: int,
    start: time,
    end: time,
    *,
    day_id: int = 1,
    exam_date: date = DAY_ONE,
) -> PeriodSlot:
    return PeriodSlot(
        id=period_id,
        day_id=day_id,
        exam_date=exam_date,
        period_number=number,
        start_time=start,
        end_time=end,
    )


def make_hall(
    hall_id: int,
    name: str,
    capacity: int = 100,
    *,
    status: PowerStatus = PowerStatus.RELIABLE,
) -> HallOption:
    return HallOption(
        id=hall_id,
        name=name,
        capacity=capacity,
        default_power_status=status,
    )


def make_course(
    course_id: int,
    code: str,
    students: object,
    *,
    middle: int = 0,
    department_id: int | None = None,
    power: PowerRequirement = PowerRequirement.NONE,
) -> CourseVariable:
    student_ids = frozenset(students)
    return CourseVariable(
        course_id=course_id,
        course_code=code,
        middle_digit=middle,
        enrollment=len(student_ids),
        power_requirement=power,
        department_id=department_id,
        department_name=(
            f"Department {department_id}" if department_id is not None else None
        ),
        student_ids=student_ids,
    )


def make_problem(
    variables: list[CourseVariable],
    periods: list[PeriodSlot],
    halls: list[HallOption],
    availability: dict[int, set[int]],
    *,
    power_overrides: dict[tuple[int, int], PowerStatus] | None = None,
) -> SchedulingProblem:
    return SchedulingProblem(
        variables=tuple(variables),
        periods=tuple(periods),
        halls=tuple(halls),
        power_overrides=power_overrides or {},
        available_invigilators=availability,
    )


def _two_day_distribution_problem() -> SchedulingProblem:
    """Two independent courses, two days, two halls.

    The first DFS solution places both courses on day 1 (daily penalty 4).
    Spreading them across the two days lowers the daily penalty to 2.
    """
    day_one = make_period(
        1, 1, time(9, 0), time(11, 0), day_id=1, exam_date=DAY_ONE
    )
    day_two = make_period(
        2, 1, time(9, 0), time(11, 0), day_id=2, exam_date=DAY_TWO
    )
    hall_a = make_hall(1, "Hall A")
    hall_b = make_hall(2, "Hall B")
    alpha = make_course(1, "AAA101", {1})
    beta = make_course(2, "BBB101", {2})
    return make_problem(
        [alpha, beta],
        [day_one, day_two],
        [hall_a, hall_b],
        {1: {10, 11}, 2: {10, 11}},
    )


def _all_hard_valid_assignments(
    problem: SchedulingProblem,
) -> list[dict[int, AssignmentValue]]:
    domains = build_initial_domains(problem)
    variables = problem.variables
    valid: list[dict[int, AssignmentValue]] = []
    for values in product(*(domains[variable.course_id] for variable in variables)):
        assignment = {
            variable.course_id: value
            for variable, value in zip(variables, values)
        }
        if not check_complete_assignment(problem, assignment):
            valid.append(assignment)
    return valid


def test_optimizer_improves_on_first_solution():
    problem = _two_day_distribution_problem()
    first = backtracking_search(problem)
    optimized = optimize_timetable(problem)

    assert first.success is True
    assert optimized.success is True
    assert optimized.assignment != first.assignment
    assert optimized.soft_score is not None

    first_score = evaluate_soft_constraints(problem, first.assignment)
    assert first_score.daily_penalty == 4
    assert optimized.soft_score.total < first_score.total
    assert optimized.soft_score.daily_penalty == 2


def test_optimizer_compares_candidates_using_total_score():
    problem = _two_day_distribution_problem()
    valid_assignments = _all_hard_valid_assignments(problem)
    scores = [
        evaluate_soft_constraints(problem, assignment)
        for assignment in valid_assignments
    ]
    expected_minimum = min(score.total for score in scores)

    result = optimize_timetable(problem)

    assert result.success is True
    assert result.soft_score is not None
    assert result.soft_score.total == expected_minimum
    assert result.soft_score.total == (
        result.soft_score.break_penalty
        + result.soft_score.department_penalty
        + result.soft_score.daily_penalty
    )
    selected_score = evaluate_soft_constraints(problem, result.assignment)
    assert selected_score.total == expected_minimum
    assert result.soft_score == selected_score


def test_optimizer_never_returns_a_hard_invalid_assignment():
    distribution_problem = _two_day_distribution_problem()

    shared_day_one = make_period(
        10, 1, time(9, 0), time(11, 0), day_id=1, exam_date=DAY_ONE
    )
    shared_day_two = make_period(
        11, 1, time(9, 0), time(11, 0), day_id=2, exam_date=DAY_TWO
    )
    hall = make_hall(10, "Hall")
    middle_alpha = make_course(10, "CCC101", {1}, middle=1)
    middle_beta = make_course(11, "DDD101", {1}, middle=1)
    constrained_problem = make_problem(
        [middle_alpha, middle_beta],
        [shared_day_one, shared_day_two],
        [hall],
        {10: {10, 11}, 11: {10, 11}},
    )

    for problem in (distribution_problem, constrained_problem):
        result = optimize_timetable(problem)
        assert result.success is True
        assert set(result.assignment) == {
            variable.course_id for variable in problem.variables
        }
        assert check_complete_assignment(problem, result.assignment) == ()


def test_returned_soft_score_matches_evaluate_soft_constraints():
    problem = _two_day_distribution_problem()

    result = optimize_timetable(problem)

    assert result.success is True
    assert isinstance(result.soft_score, SoftScore)
    assert result.soft_score == evaluate_soft_constraints(
        problem, result.assignment
    )


def test_bounded_search_stops_after_extra_node_budget():
    problem = _two_day_distribution_problem()
    first = backtracking_search(problem)

    zero_budget = optimize_timetable(problem, max_extra_nodes=0)
    assert zero_budget.success is True
    assert zero_budget.assignment == first.assignment
    assert zero_budget.soft_score == evaluate_soft_constraints(
        problem, first.assignment
    )
    assert zero_budget.solutions_evaluated == 1
    assert zero_budget.optimization_limit_reached is True

    one_extra_node = optimize_timetable(problem, max_extra_nodes=1)
    assert one_extra_node.success is True
    assert one_extra_node.solutions_evaluated <= 2
    assert one_extra_node.soft_score is not None
    assert one_extra_node.soft_score.total <= zero_budget.soft_score.total
    assert one_extra_node.optimization_limit_reached is True

    with pytest.raises(ValueError, match="non-negative"):
        optimize_timetable(problem, max_extra_nodes=-1)


def test_exhaustive_search_on_small_instance_finds_global_minimum():
    problem = _two_day_distribution_problem()
    valid_assignments = _all_hard_valid_assignments(problem)
    expected_minimum = min(
        evaluate_soft_constraints(problem, assignment).total
        for assignment in valid_assignments
    )

    result = optimize_timetable(problem, max_extra_nodes=10_000)

    assert result.success is True
    assert result.optimization_limit_reached is False
    assert result.soft_score is not None
    assert result.soft_score.total == expected_minimum
    assert result.solutions_evaluated == len(valid_assignments)


def test_infeasible_problem_returns_failure_without_scoring():
    period = make_period(1, 1, time(9, 0), time(11, 0))
    hall = make_hall(1, "Hall")
    alpha = make_course(1, "AAA101", {1})
    beta = make_course(2, "BBB101", {2})
    problem = make_problem(
        [alpha, beta],
        [period],
        [hall],
        {1: {10, 11}},
    )

    result = optimize_timetable(problem)

    assert result.success is False
    assert result.assignment == {}
    assert result.soft_score is None
    assert result.solutions_evaluated == 0
    assert result.optimization_limit_reached is False
    assert "No solution" in result.message


def test_optimizer_is_deterministic():
    problem = _two_day_distribution_problem()

    first_run = optimize_timetable(problem, max_extra_nodes=2)
    second_run = optimize_timetable(problem, max_extra_nodes=2)

    assert first_run == second_run


def test_equal_score_tie_retains_the_earlier_solution():
    day_one = make_period(
        1, 1, time(9, 0), time(11, 0), day_id=1, exam_date=DAY_ONE
    )
    day_two = make_period(
        2, 1, time(9, 0), time(11, 0), day_id=2, exam_date=DAY_TWO
    )
    hall = make_hall(1, "Hall")
    alpha = make_course(1, "AAA101", {1})
    problem = make_problem(
        [alpha],
        [day_one, day_two],
        [hall],
        {1: {10}, 2: {10}},
    )
    first = backtracking_search(problem)

    result = optimize_timetable(problem)

    assert first.success is True
    assert result.success is True
    assert result.assignment == first.assignment
    assert result.solutions_evaluated == 2
    assert result.optimization_limit_reached is False
    assert result.soft_score == evaluate_soft_constraints(
        problem, result.assignment
    )


def test_backtracking_search_keeps_its_existing_result_behaviour():
    problem = _two_day_distribution_problem()

    result = backtracking_search(problem)

    assert result.success is True
    assert result.soft_score is None
    assert result.solutions_evaluated == 0
    assert result.optimization_limit_reached is False
    assert result.assignment == {
        1: AssignmentValue(1, 1),
        2: AssignmentValue(1, 2),
    }


def test_optimizer_result_persists_through_existing_service(seeded):
    problem = load_scheduling_problem(seeded)
    result = optimize_timetable(problem, max_extra_nodes=0)

    assert result.success is True
    assert result.optimization_limit_reached is True
    assert check_complete_assignment(problem, result.assignment) == ()

    run = timetable_runs.persist_timetable_solution(
        seeded, "Optimizer compatibility run", problem, result
    )
    seeded.commit()

    assert run.status is TimetableStatus.SUCCESSFUL
    schedules = list(
        seeded.scalars(
            select(ExamSchedule).where(ExamSchedule.timetable_run_id == run.id)
        )
    )
    assignments = list(
        seeded.scalars(
            select(ExamInvigilator).where(
                ExamInvigilator.timetable_run_id == run.id
            )
        )
    )
    assert len(schedules) == len(problem.variables)
    assert len(assignments) == len(problem.variables)
