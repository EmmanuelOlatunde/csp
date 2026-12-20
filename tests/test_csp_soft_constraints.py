"""Soft-constraint scoring tests for complete assignments."""

from __future__ import annotations

from datetime import date, time

import pytest

from timetabling.csp import (
    AssignmentValue,
    CourseVariable,
    PeriodSlot,
    SchedulingProblem,
    SoftScore,
    evaluate_soft_constraints,
)
from timetabling.models import PowerRequirement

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


def make_course(
    course_id: int,
    code: str,
    students: object,
    *,
    department_id: int | None = None,
) -> CourseVariable:
    student_ids = frozenset(students)
    return CourseVariable(
        course_id=course_id,
        course_code=code,
        middle_digit=0,
        enrollment=len(student_ids),
        power_requirement=PowerRequirement.NONE,
        department_id=department_id,
        department_name=(
            f"Department {department_id}" if department_id is not None else None
        ),
        student_ids=student_ids,
    )


def make_problem(
    courses: list[CourseVariable],
    periods: list[PeriodSlot],
) -> SchedulingProblem:
    return SchedulingProblem(
        variables=tuple(courses),
        periods=tuple(periods),
        halls=(),
        power_overrides={},
        available_invigilators={},
    )


def assignment(*pairs: tuple[int, int]) -> dict[int, AssignmentValue]:
    return {
        course_id: AssignmentValue(period_id, hall_id=1)
        for course_id, period_id in pairs
    }


def test_student_with_exactly_60_minutes_between_exams_has_no_break_penalty():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(12, 0), time(14, 0))
    alpha = make_course(1, "AAA101", {1})
    beta = make_course(2, "BBB101", {1})
    problem = make_problem([alpha, beta], [first, second])

    score = evaluate_soft_constraints(
        problem, assignment((alpha.course_id, first.id), (beta.course_id, second.id))
    )

    assert score.break_penalty == 0


def test_student_with_less_than_60_minutes_between_exams_accumulates_shortfall():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(11, 30), time(13, 30))
    alpha = make_course(1, "AAA101", {1})
    beta = make_course(2, "BBB101", {1})
    problem = make_problem([alpha, beta], [first, second])

    score = evaluate_soft_constraints(
        problem, assignment((alpha.course_id, first.id), (beta.course_id, second.id))
    )

    # 11:30 - 11:00 = 30 minutes, so the shortfall is 60 - 30 = 30.
    assert score.break_penalty == 30


def test_exams_on_different_days_do_not_incur_break_penalty():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(
        2,
        1,
        time(9, 0),
        time(11, 0),
        day_id=2,
        exam_date=date(2026, 1, 6),
    )
    alpha = make_course(1, "AAA101", {1})
    beta = make_course(2, "BBB101", {1})
    problem = make_problem([alpha, beta], [first, second])

    score = evaluate_soft_constraints(
        problem, assignment((alpha.course_id, first.id), (beta.course_id, second.id))
    )

    assert score.break_penalty == 0


def test_multiple_courses_from_same_department_on_one_day_are_penalized():
    periods = [
        make_period(1, 1, time(9, 0), time(11, 0)),
        make_period(2, 2, time(12, 0), time(14, 0)),
        make_period(3, 3, time(15, 0), time(17, 0)),
    ]
    courses = [
        make_course(1, "AAA101", {1}, department_id=7),
        make_course(2, "BBB101", {2}, department_id=7),
        make_course(3, "CCC101", {3}, department_id=7),
    ]
    problem = make_problem(courses, periods)

    score = evaluate_soft_constraints(
        problem,
        assignment(
            (courses[0].course_id, periods[0].id),
            (courses[1].course_id, periods[1].id),
            (courses[2].course_id, periods[2].id),
        ),
    )

    # Three same-department exams on one day: 3 * 2 / 2 = 3 pairs.
    assert score.department_penalty == 3


def test_courses_without_departments_do_not_incur_department_penalty():
    periods = [
        make_period(1, 1, time(9, 0), time(11, 0)),
        make_period(2, 2, time(12, 0), time(14, 0)),
    ]
    courses = [
        make_course(1, "AAA101", {1}, department_id=None),
        make_course(2, "BBB101", {2}, department_id=None),
    ]
    problem = make_problem(courses, periods)

    score = evaluate_soft_constraints(
        problem,
        assignment(
            (courses[0].course_id, periods[0].id),
            (courses[1].course_id, periods[1].id),
        ),
    )

    assert score.department_penalty == 0


def test_evenly_distributed_examinations_over_available_days():
    periods = [
        make_period(
            day_id,
            1,
            time(9, 0),
            time(11, 0),
            day_id=day_id,
            exam_date=date(2026, 1, 4 + day_id),
        )
        for day_id in range(1, 6)
    ]
    courses = [
        make_course(index, f"AAA10{index}", {index})
        for index in range(1, 5)
    ]
    # Five available days, including day 5 with no examination.
    problem = make_problem(courses, periods)

    score = evaluate_soft_constraints(
        problem,
        assignment(
            (courses[0].course_id, periods[0].id),
            (courses[1].course_id, periods[1].id),
            (courses[2].course_id, periods[2].id),
            (courses[3].course_id, periods[3].id),
        ),
    )

    # Daily counts are [1, 1, 1, 1, 0] -> sum of squares = 4.
    assert score.daily_penalty == 4


def test_concentrated_examinations_on_fewer_days_are_penalized_more():
    periods = [
        make_period(
            day_id,
            1,
            time(9, 0),
            time(11, 0),
            day_id=day_id,
            exam_date=date(2026, 1, 4 + day_id),
        )
        for day_id in range(1, 6)
    ]
    courses = [
        make_course(index, f"AAA10{index}", {index})
        for index in range(1, 5)
    ]
    problem = make_problem(courses, periods)

    concentrated = evaluate_soft_constraints(
        problem,
        assignment(
            (courses[0].course_id, periods[0].id),
            (courses[1].course_id, periods[0].id),
            (courses[2].course_id, periods[0].id),
            (courses[3].course_id, periods[0].id),
        ),
    )
    evenly = evaluate_soft_constraints(
        problem,
        assignment(
            (courses[0].course_id, periods[0].id),
            (courses[1].course_id, periods[1].id),
            (courses[2].course_id, periods[2].id),
            (courses[3].course_id, periods[3].id),
        ),
    )

    # Daily counts are [4, 0, 0, 0, 0] -> sum of squares = 16.
    assert concentrated.daily_penalty == 16
    assert concentrated.daily_penalty > evenly.daily_penalty


def test_total_is_sum_of_visible_penalty_components():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    second = make_period(2, 2, time(11, 30), time(13, 30))
    alpha = make_course(1, "AAA101", {1}, department_id=7)
    beta = make_course(2, "BBB101", {1}, department_id=7)
    problem = make_problem([alpha, beta], [first, second])

    score = evaluate_soft_constraints(
        problem, assignment((alpha.course_id, first.id), (beta.course_id, second.id))
    )

    assert score == SoftScore(
        break_penalty=30,
        department_penalty=1,
        daily_penalty=4,
        total=35.0,
    )


def test_empty_problem_and_empty_assignment_score_zero():
    problem = make_problem([], [])

    score = evaluate_soft_constraints(problem, {})

    assert score == SoftScore(
        break_penalty=0,
        department_penalty=0,
        daily_penalty=0,
        total=0.0,
    )


def test_incomplete_assignment_is_rejected():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    alpha = make_course(1, "AAA101", {1})
    beta = make_course(2, "BBB101", {2})
    problem = make_problem([alpha, beta], [first])

    with pytest.raises(ValueError, match="complete assignment"):
        evaluate_soft_constraints(problem, assignment((alpha.course_id, first.id)))


def test_unknown_course_or_period_is_rejected():
    first = make_period(1, 1, time(9, 0), time(11, 0))
    alpha = make_course(1, "AAA101", {1})
    problem = make_problem([alpha], [first])

    with pytest.raises(ValueError, match="unknown course"):
        evaluate_soft_constraints(
            problem,
            assignment((alpha.course_id, first.id), (999, first.id)),
        )

    with pytest.raises(ValueError, match="unknown period"):
        evaluate_soft_constraints(
            problem,
            assignment((alpha.course_id, 999)),
        )
