"""Backtracking search tests with Minimum Remaining Values (MRV).

Each instance is deliberately tiny so the search path is easy to follow.
The tests use the real domain builder and the real hard-constraint checker;
no constraint rule is re-implemented here.
"""

from __future__ import annotations

from datetime import date, time

from timetabling.csp import (
    AssignmentValue,
    CourseVariable,
    HallOption,
    PeriodSlot,
    SchedulingProblem,
    backtracking_search,
    check_complete_assignment,
)
from timetabling.models import PowerRequirement, PowerStatus

DAY_ONE = date(2026, 1, 5)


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
    capacity: int,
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
    power: PowerRequirement = PowerRequirement.NONE,
) -> CourseVariable:
    student_ids = frozenset(students)
    return CourseVariable(
        course_id=course_id,
        course_code=code,
        middle_digit=middle,
        enrollment=len(student_ids),
        power_requirement=power,
        department_id=None,
        department_name=None,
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


# ---------------------------------------------------------------------------
# A simple instance: the first path succeeds
# ---------------------------------------------------------------------------
def test_simple_problem_is_solved():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "CSC301", [1])
    beta = make_course(2, "CSC302", [2])
    problem = make_problem(
        [alpha, beta],
        [first, second],
        [hall],
        {1: {10, 11}, 2: {10, 11}},
    )

    result = backtracking_search(problem)

    assert result.success is True
    assert result.assigned_count == 2
    assert set(result.assignment) == {alpha.course_id, beta.course_id}
    assert result.backtracks == 0


# ---------------------------------------------------------------------------
# MRV variable selection
# ---------------------------------------------------------------------------
def test_mrv_selects_fewest_legal_values_over_alphabetical_order():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "AAA101", [1])
    zeta = make_course(
        2, "ZZZ101", [1], power=PowerRequirement.RELIABLE_POWER
    )
    problem = make_problem(
        [alpha, zeta],
        [first, second],
        [hall],
        {1: {10, 11}, 2: {10, 11}},
        power_overrides={(hall.id, second.id): PowerStatus.UNRELIABLE},
    )

    result = backtracking_search(problem)

    assert result.success is True
    assert result.backtracks == 0
    assert result.assignment == {
        zeta.course_id: AssignmentValue(first.id, hall.id),
        alpha.course_id: AssignmentValue(second.id, hall.id),
    }
    assert result.assigned_count == 2


def test_mrv_recalculates_legal_values_after_each_assignment():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    large = make_hall(1, "Large", 100, status=PowerStatus.UNRELIABLE)
    small = make_hall(2, "Small", 1)
    beta = make_course(1, "BBB101", [10, 11])
    gamma = make_course(
        2, "CCC101", [1], power=PowerRequirement.RELIABLE_POWER
    )
    zeta = make_course(3, "ZZZ101", [1, 20])
    problem = make_problem(
        [beta, gamma, zeta],
        [first, second],
        [large, small],
        {1: {10, 11}, 2: {10, 11}},
        power_overrides={(small.id, first.id): PowerStatus.UNRELIABLE},
    )

    result = backtracking_search(problem)

    # Forward Checking prunes Zeta's working domain from two values to one
    # when Gamma is placed, while Beta keeps two. MRV must use those pruned
    # working domains and select Zeta next.
    assert result.success is True
    assert result.backtracks == 0
    assert result.assignment == {
        gamma.course_id: AssignmentValue(second.id, small.id),
        zeta.course_id: AssignmentValue(first.id, large.id),
        beta.course_id: AssignmentValue(second.id, large.id),
    }
    assert check_complete_assignment(problem, result.assignment) == ()


def test_mrv_ties_break_alphabetically_by_course_code():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    hall = make_hall(1, "Hall", 100)
    beta = make_course(2, "BBB101", [2])
    alpha = make_course(1, "AAA101", [1])
    problem = make_problem(
        [beta, alpha],
        [first, second],
        [hall],
        {1: {10}, 2: {10}},
    )

    result = backtracking_search(problem)

    assert result.success is True
    assert result.backtracks == 0
    assert result.assignment == {
        alpha.course_id: AssignmentValue(first.id, hall.id),
        beta.course_id: AssignmentValue(second.id, hall.id),
    }


def test_zero_legal_values_fail_a_branch_immediately():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "AAA101", [1], middle=1)
    beta = make_course(2, "BBB101", [1], middle=1)
    problem = make_problem(
        [alpha, beta],
        [first, second],
        [hall],
        {1: {10, 11}, 2: {10, 11}},
    )

    result = backtracking_search(problem)

    # Either value placed for AAA leaves BBB with an empty working domain
    # because both courses share a student, have middle digit 1, and both
    # periods are on the same day. Forward Checking detects the empty domain
    # immediately, so no recursive child node is visited.
    assert result.success is False
    assert result.assignment == {}
    assert result.nodes_visited == 1
    assert result.backtracks == 2
    assert "No solution" in result.message


# ---------------------------------------------------------------------------
# Forward Checking
# ---------------------------------------------------------------------------
def test_forward_checking_prunes_conflicting_values_after_assignment():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "AAA101", [1])
    beta = make_course(2, "BBB101", [1])
    problem = make_problem(
        [alpha, beta],
        [first, second],
        [hall],
        {1: {10, 11}, 2: {10, 11}},
    )

    result = backtracking_search(problem)

    # Placing AAA101 in the first period prunes that conflicting value from
    # BBB101's working domain, leaving only the second period.
    assert result.success is True
    assert result.backtracks == 0
    assert result.nodes_visited == 2
    assert result.assignment == {
        alpha.course_id: AssignmentValue(first.id, hall.id),
        beta.course_id: AssignmentValue(second.id, hall.id),
    }
    assert check_complete_assignment(problem, result.assignment) == ()


def test_mrv_selects_from_pruned_working_domains():
    day_one_period = make_period(1, 1, time(9, 0), time(11, 0))
    day_two_period_one = make_period(
        2, 1, time(9, 0), time(11, 0), day_id=2, exam_date=date(2026, 1, 6)
    )
    day_two_period_two = make_period(
        3, 2, time(12, 0), time(14, 0), day_id=2, exam_date=date(2026, 1, 6)
    )
    hall = make_hall(1, "Hall", 100, status=PowerStatus.UNRELIABLE)
    alpha = make_course(
        1,
        "AAA101",
        [1],
        middle=1,
        power=PowerRequirement.RELIABLE_POWER,
    )
    beta = make_course(2, "BBB101", [2])
    gamma = make_course(3, "CCC101", [1], middle=1)
    problem = make_problem(
        [alpha, beta, gamma],
        [day_one_period, day_two_period_one, day_two_period_two],
        [hall],
        {1: {10}, 2: {10}, 3: {10}},
        power_overrides={(hall.id, day_two_period_one.id): PowerStatus.RELIABLE},
    )

    result = backtracking_search(problem)

    # AAA101 is forced into day-two period one. Forward Checking then prunes
    # CCC101's working domain to the single day-one period, while BBB101 keeps
    # two values. MRV selects CCC101 before the alphabetically earlier BBB101.
    assert result.success is True
    assert result.backtracks == 0
    assert result.assignment == {
        alpha.course_id: AssignmentValue(day_two_period_one.id, hall.id),
        gamma.course_id: AssignmentValue(day_one_period.id, hall.id),
        beta.course_id: AssignmentValue(day_two_period_two.id, hall.id),
    }
    assert check_complete_assignment(problem, result.assignment) == ()


def test_removed_domain_values_are_restored_after_backtracking():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    third = make_period(
        3, 1, time(9, 0), time(11, 0), day_id=2, exam_date=date(2026, 1, 6)
    )
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "AAA101", [1, 2], middle=1)
    beta = make_course(2, "BBB101", [1], middle=1)
    gamma = make_course(3, "CCC101", [2], middle=1)
    problem = make_problem(
        [alpha, beta, gamma],
        [first, second, third],
        [hall],
        {1: {10, 11}, 2: {10, 11}, 3: {10, 11}},
    )

    result = backtracking_search(problem)

    # AAA101's first two day-one values prune BBB101 and CCC101 down to the
    # day-two period and then fail. Those working domains must be restored
    # before the day-two value can succeed.
    assert result.success is True
    assert result.backtracks >= 1
    assert result.assignment == {
        alpha.course_id: AssignmentValue(third.id, hall.id),
        beta.course_id: AssignmentValue(first.id, hall.id),
        gamma.course_id: AssignmentValue(second.id, hall.id),
    }
    assert check_complete_assignment(problem, result.assignment) == ()


def test_failed_branch_does_not_contaminate_another_branch():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    third = make_period(
        3, 1, time(9, 0), time(11, 0), day_id=2, exam_date=date(2026, 1, 6)
    )
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "AAA101", [1, 2], middle=1)
    beta = make_course(2, "BBB101", [1], middle=1)
    gamma = make_course(3, "CCC101", [2], middle=1)
    problem = make_problem(
        [alpha, beta, gamma],
        [first, second, third],
        [hall],
        {1: {10, 11}, 2: {10, 11}, 3: {10, 11}},
    )

    result = backtracking_search(problem)

    # The failed day-one branches must not leak their pruned domains into
    # the final branch: the solver still reaches the same valid assignment.
    assert result.success is True
    assert result.assigned_count == 3
    assert result.assignment == {
        alpha.course_id: AssignmentValue(third.id, hall.id),
        beta.course_id: AssignmentValue(first.id, hall.id),
        gamma.course_id: AssignmentValue(second.id, hall.id),
    }
    assert check_complete_assignment(problem, result.assignment) == ()


# ---------------------------------------------------------------------------
# An instance that requires undoing an earlier choice
# ---------------------------------------------------------------------------
def test_backtracking_revises_an_earlier_choice():
    day_one_period_one = make_period(1, 1, time(9, 0), time(11, 0))
    day_one_period_two = make_period(2, 2, time(12, 0), time(14, 0))
    day_two_period = make_period(
        3, 1, time(9, 0), time(11, 0), day_id=2, exam_date=date(2026, 1, 6)
    )
    day_three_period = make_period(
        4, 1, time(9, 0), time(11, 0), day_id=3, exam_date=date(2026, 1, 7)
    )
    hall = make_hall(1, "Hall", 100)

    # Every course has middle digit 1. AAA shares a student with every other
    # course and BBB shares a student with every other course, so each must
    # occupy a day alone. CCC and DDD share nobody and may share the first
    # day's two periods. Trying early period values therefore dead-ends.
    alpha = make_course(1, "AAA101", [0, 1, 2, 3], middle=1)
    beta = make_course(2, "BBB101", [2, 3], middle=1)
    gamma = make_course(3, "CCC101", [3], middle=1)
    delta = make_course(4, "DDD101", [0, 2], middle=1)
    problem = make_problem(
        [alpha, beta, gamma, delta],
        [day_one_period_one, day_one_period_two, day_two_period, day_three_period],
        [hall],
        {1: {10, 11}, 2: {10, 11}, 3: {10, 11}, 4: {10, 11}},
    )

    result = backtracking_search(problem)

    assert result.success is True
    assert result.backtracks >= 1
    assert set(result.assignment) == {
        alpha.course_id,
        beta.course_id,
        gamma.course_id,
        delta.course_id,
    }
    assert check_complete_assignment(problem, result.assignment) == ()


# ---------------------------------------------------------------------------
# An instance with no solution
# ---------------------------------------------------------------------------
def test_impossible_problem_returns_a_clear_failure():
    period = make_period(1, 1, time(9, 0), time(11, 0))
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "CSC301", [1])
    beta = make_course(2, "CSC302", [2])
    problem = make_problem(
        [alpha, beta],
        [period],
        [hall],
        {1: {10, 11}},
    )

    result = backtracking_search(problem)

    assert result.success is False
    assert result.assignment == {}
    assert result.assigned_count == 0
    assert "No solution" in result.message
    assert result.backtracks >= 1


def test_course_with_no_legal_value_fails_before_searching():
    period = make_period(1, 1, time(9, 0), time(11, 0))
    small = make_hall(1, "Small", 1)
    course = make_course(1, "CSC301", [1, 2, 3])
    problem = make_problem([course], [period], [small], {1: {10}})

    result = backtracking_search(problem)

    assert result.success is False
    assert result.assignment == {}
    assert "CSC301" in result.message
    assert result.nodes_visited == 0


def test_problem_with_no_courses_succeeds_with_an_empty_assignment():
    period = make_period(1, 1, time(9, 0), time(11, 0))
    hall = make_hall(1, "Hall", 100)
    problem = make_problem([], [period], [hall], {1: {10}})

    result = backtracking_search(problem)

    assert result.success is True
    assert result.assignment == {}
    assert result.assigned_count == 0


# ---------------------------------------------------------------------------
# Result guarantees
# ---------------------------------------------------------------------------
def test_successful_result_assigns_every_variable():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    third = make_period(3, 3, time(15, 0), time(17, 0))
    hall = make_hall(1, "Hall", 100)
    courses = [
        make_course(1, "CSC301", [1]),
        make_course(2, "CSC302", [2]),
        make_course(3, "CSC305", [3]),
    ]
    problem = make_problem(
        courses,
        [first, second, third],
        [hall],
        {1: {10}, 2: {10}, 3: {10}},
    )

    result = backtracking_search(problem)

    assert result.success is True
    assert set(result.assignment) == {course.course_id for course in courses}


def test_returned_assignment_satisfies_every_hard_constraint():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    large = make_hall(1, "Large", 100)
    small = make_hall(2, "Small", 1)

    alpha = make_course(1, "AAA101", [1, 2])
    beta = make_course(2, "BBB101", [1])
    gamma = make_course(3, "CCC101", [2, 3])
    problem = make_problem(
        [alpha, beta, gamma],
        [first, second],
        [large, small],
        {1: {10, 11}, 2: {10, 11}},
    )

    result = backtracking_search(problem)

    assert result.success is True
    assert check_complete_assignment(problem, result.assignment) == ()


def test_failed_branch_leaves_no_assignment_behind():
    period = make_period(1, 1, time(9, 0), time(11, 0))
    hall = make_hall(1, "Hall", 100)
    alpha = make_course(1, "CSC301", [1])
    beta = make_course(2, "CSC302", [2])
    problem = make_problem(
        [alpha, beta],
        [period],
        [hall],
        {1: {10, 11}},
    )

    result = backtracking_search(problem)

    assert result.success is False
    assert result.assignment == {}


def test_search_is_deterministic():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    large = make_hall(1, "Large", 100)
    small = make_hall(2, "Small", 1)

    alpha = make_course(1, "AAA101", [1, 2])
    beta = make_course(2, "BBB101", [1])
    gamma = make_course(3, "CCC101", [2, 3])
    problem = make_problem(
        [alpha, beta, gamma],
        [first, second],
        [large, small],
        {1: {10, 11}, 2: {10, 11}},
    )

    first_result = backtracking_search(problem)
    second_result = backtracking_search(problem)
    assert first_result == second_result
