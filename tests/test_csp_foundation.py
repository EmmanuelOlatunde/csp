"""CSP foundation: data loading, variable representation, domains and hard rules.

The synthetic instances are deliberately tiny so each test isolates one rule.
The seeded tests prove the same code reads the real project data correctly.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, time

import pytest

from conftest import TEST_START_DATE
from timetabling.csp import (
    AssignmentValue,
    CourseVariable,
    HallOption,
    HardConstraint,
    PeriodSlot,
    SchedulingDataError,
    SchedulingProblem,
    build_domain,
    build_initial_domains,
    check_candidate,
    check_complete_assignment,
    load_scheduling_problem,
)
from timetabling.models import PowerRequirement, PowerStatus
from timetabling.services import exam_calendar

DAY_ONE = date(2026, 1, 5)
DAY_TWO = date(2026, 1, 6)


# ---------------------------------------------------------------------------
# Synthetic builders
# ---------------------------------------------------------------------------
def make_period(
    period_id: int,
    *,
    day: date = DAY_ONE,
    number: int = 1,
    start: time = time(9, 0),
    end: time = time(11, 0),
) -> PeriodSlot:
    return PeriodSlot(
        id=period_id,
        day_id=1 if day == DAY_ONE else 2,
        exam_date=day,
        period_number=number,
        start_time=start,
        end_time=end,
    )


def make_hall(
    hall_id: int,
    name: str | None = None,
    *,
    capacity: int = 100,
    status: PowerStatus = PowerStatus.RELIABLE,
) -> HallOption:
    return HallOption(
        id=hall_id,
        name=name or f"Hall {hall_id}",
        capacity=capacity,
        default_power_status=status,
    )


def make_course(
    course_id: int,
    code: str,
    *,
    middle: int = 0,
    students: object = (1,),
    power: PowerRequirement = PowerRequirement.NONE,
    department_id: int | None = None,
    department_name: str | None = None,
) -> CourseVariable:
    student_ids = frozenset(students)
    return CourseVariable(
        course_id=course_id,
        course_code=code,
        middle_digit=middle,
        enrollment=len(student_ids),
        power_requirement=power,
        department_id=department_id,
        department_name=department_name,
        student_ids=student_ids,
    )


def make_problem(
    *,
    variables: list[CourseVariable],
    periods: list[PeriodSlot],
    halls: list[HallOption],
    overrides: dict[tuple[int, int], PowerStatus] | None = None,
    availability: dict[int, set[int]] | None = None,
) -> SchedulingProblem:
    return SchedulingProblem(
        variables=tuple(variables),
        periods=tuple(periods),
        halls=tuple(halls),
        power_overrides=overrides or {},
        available_invigilators=availability or {},
    )


def period_on(problem: SchedulingProblem, day: date, number: int) -> PeriodSlot:
    return next(
        period
        for period in problem.periods
        if period.exam_date == day and period.period_number == number
    )


def hall_named(problem: SchedulingProblem, name: str) -> HallOption:
    return next(hall for hall in problem.halls if hall.name == name)


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------
def test_loader_excludes_courses_without_registrations(seeded):
    problem = load_scheduling_problem(seeded)

    codes = {variable.course_code for variable in problem.variables}
    assert len(problem.variables) == 18
    assert "CSC318" not in codes
    assert "EEE314" not in codes

    csc301 = next(v for v in problem.variables if v.course_code == "CSC301")
    assert csc301.enrollment == 58
    assert len(csc301.student_ids) == 58
    assert csc301.middle_digit == 0
    assert csc301.power_requirement is PowerRequirement.ANY_POWER
    assert csc301.department_name == "Computer Science"


def test_loader_reads_calendar_halls_power_and_availability(seeded):
    problem = load_scheduling_problem(seeded)

    assert len(problem.periods) == 51
    assert len(problem.halls) == 5
    assert {hall.name for hall in problem.halls} == {
        "Main Auditorium",
        "Lecture Theatre A",
        "Lecture Theatre B",
        "Examination Hall 1",
        "Examination Hall 2",
    }
    assert all(
        len(problem.available_invigilators_for(period.id)) == 10
        for period in problem.periods
    )

    main = hall_named(problem, "Main Auditorium")
    first_day_first = period_on(problem, TEST_START_DATE, 1)
    first_day_third = period_on(problem, TEST_START_DATE, 3)
    assert problem.effective_power(main.id, first_day_first.id) is PowerStatus.RELIABLE
    assert problem.effective_power(main.id, first_day_third.id) is PowerStatus.BACKUP


def test_loader_rejects_overlapping_periods_on_the_same_day(session):
    day = exam_calendar.create_exam_day(session, TEST_START_DATE, periods_per_day=1)
    exam_calendar.add_exam_period(session, day, 2, time(10, 0), time(12, 0))

    with pytest.raises(SchedulingDataError):
        load_scheduling_problem(session)


def test_loader_accepts_periods_that_only_touch(session):
    day = exam_calendar.create_exam_day(session, TEST_START_DATE, periods_per_day=1)
    exam_calendar.add_exam_period(session, day, 2, time(11, 0), time(13, 0))

    problem = load_scheduling_problem(session)
    assert len(problem.periods) == 2


def test_seeded_registration_sets_are_loaded(seeded):
    problem = load_scheduling_problem(seeded)
    csc301 = next(v for v in problem.variables if v.course_code == "CSC301")
    csc302 = next(v for v in problem.variables if v.course_code == "CSC302")

    # The seed deliberately contains students registered in both courses.
    assert csc301.student_ids & csc302.student_ids


# ---------------------------------------------------------------------------
# Initial domains
# ---------------------------------------------------------------------------
def test_domain_respects_hall_capacity():
    period = make_period(1)
    small = make_hall(1, "Small", capacity=10)
    large = make_hall(2, "Large", capacity=50)
    course = make_course(1, "CSC301", students=range(1, 21))
    problem = make_problem(
        variables=[course],
        periods=[period],
        halls=[small, large],
        availability={1: {10}},
    )

    assert build_domain(problem, course) == (AssignmentValue(period_id=1, hall_id=2),)


def test_domain_power_compatibility_table():
    period = make_period(1)
    halls = [
        make_hall(1, "Reliable", status=PowerStatus.RELIABLE),
        make_hall(2, "Backup", status=PowerStatus.BACKUP),
        make_hall(3, "Unreliable", status=PowerStatus.UNRELIABLE),
        make_hall(4, "No Power", status=PowerStatus.NONE),
    ]
    no_power = make_course(1, "MTH301", students=[1], power=PowerRequirement.NONE)
    any_power = make_course(2, "CSC301", students=[2], power=PowerRequirement.ANY_POWER)
    reliable = make_course(
        3, "EEE301", students=[3], power=PowerRequirement.RELIABLE_POWER
    )
    problem = make_problem(
        variables=[no_power, any_power, reliable],
        periods=[period],
        halls=halls,
        availability={1: {10}},
    )

    assert {value.hall_id for value in build_domain(problem, no_power)} == {1, 2, 3, 4}
    assert {value.hall_id for value in build_domain(problem, any_power)} == {1, 2, 3}
    assert {value.hall_id for value in build_domain(problem, reliable)} == {1, 2}


def test_domain_excludes_periods_without_available_invigilators():
    first = make_period(1, number=1)
    second = make_period(2, number=2, start=time(12, 0), end=time(14, 0))
    hall = make_hall(1)
    course = make_course(1, "CSC301")
    problem = make_problem(
        variables=[course],
        periods=[first, second],
        halls=[hall],
        availability={1: {10}},
    )

    assert build_domain(problem, course) == (
        AssignmentValue(period_id=1, hall_id=1),
    )


def test_domain_is_empty_when_no_hall_is_large_enough():
    course = make_course(1, "CSC301", students=range(1, 21))
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1, capacity=10)],
        availability={1: {10}},
    )

    assert build_domain(problem, course) == ()


def test_domain_covers_every_period_and_hall_pair():
    first = make_period(1, number=1)
    second = make_period(2, number=2, start=time(12, 0), end=time(14, 0))
    course = make_course(1, "CSC301")
    problem = make_problem(
        variables=[course],
        periods=[first, second],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}, 2: {10}},
    )

    domains = build_initial_domains(problem)
    assert len(domains[course.course_id]) == 4


def test_seeded_domains_respect_capacity_and_power(seeded):
    problem = load_scheduling_problem(seeded)

    csc301 = next(v for v in problem.variables if v.course_code == "CSC301")
    csc_domain = build_domain(problem, csc301)
    # Examination Hall 2 has 45 seats and no power, so it fails twice for a
    # 58-student any_power course.
    assert "Examination Hall 2" not in {
        problem.hall(value.hall_id).name for value in csc_domain
    }
    assert len(csc_domain) == 51 * 4

    eee301 = next(v for v in problem.variables if v.course_code == "EEE301")
    eee_domain = build_domain(problem, eee301)
    counts = Counter(problem.hall(value.hall_id).name for value in eee_domain)
    assert counts == {
        "Main Auditorium": 51,
        "Lecture Theatre A": 50,  # one period is overridden to unreliable
        "Examination Hall 1": 51,
        "Examination Hall 2": 1,  # one period is overridden from none to backup
    }


# ---------------------------------------------------------------------------
# Hard constraints: students and middle digit
# ---------------------------------------------------------------------------
def test_student_time_conflict_is_rejected_for_overlapping_periods():
    first = make_period(1, number=1, start=time(9, 0), end=time(11, 0))
    second = make_period(2, number=2, start=time(10, 0), end=time(12, 0))
    first_course = make_course(1, "CSC301", students=[1, 2])
    second_course = make_course(2, "CSC302", students=[2, 3])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}, 2: {10}},
    )

    violations = check_candidate(
        problem,
        {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
        second_course.course_id,
        AssignmentValue(period_id=2, hall_id=2),
    )

    assert [violation.code for violation in violations] == [
        HardConstraint.STUDENT_TIME_CONFLICT
    ]


def test_student_time_conflict_allows_non_overlapping_periods():
    first = make_period(1, number=1, start=time(9, 0), end=time(11, 0))
    second = make_period(2, number=2, start=time(12, 0), end=time(14, 0))
    first_course = make_course(1, "CSC301", students=[1, 2])
    second_course = make_course(2, "CSC302", students=[2, 3])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}, 2: {10}},
    )

    assert (
        check_candidate(
            problem,
            {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
            second_course.course_id,
            AssignmentValue(period_id=2, hall_id=2),
        )
        == ()
    )


def test_middle_digit_one_blocks_shared_students_on_the_same_day():
    first = make_period(1, number=1, start=time(9, 0), end=time(11, 0))
    second = make_period(2, number=2, start=time(12, 0), end=time(14, 0))
    first_course = make_course(1, "CSC311", middle=1, students=[1])
    second_course = make_course(2, "CSC312", middle=1, students=[1])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}, 2: {10}},
    )

    violations = check_candidate(
        problem,
        {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
        second_course.course_id,
        AssignmentValue(period_id=2, hall_id=2),
    )

    assert [violation.code for violation in violations] == [
        HardConstraint.MIDDLE_DIGIT_SAME_DAY
    ]


def test_middle_digit_one_allows_disjoint_students_on_the_same_day():
    first = make_period(1, number=1, start=time(9, 0), end=time(11, 0))
    second = make_period(2, number=2, start=time(12, 0), end=time(14, 0))
    first_course = make_course(1, "CSC311", middle=1, students=[1])
    second_course = make_course(2, "CSC312", middle=1, students=[2])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}, 2: {10}},
    )

    assert (
        check_candidate(
            problem,
            {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
            second_course.course_id,
            AssignmentValue(period_id=2, hall_id=2),
        )
        == ()
    )


def test_middle_digit_one_allows_shared_students_on_different_days():
    first = make_period(1, day=DAY_ONE, number=1)
    second = make_period(2, day=DAY_TWO, number=1)
    first_course = make_course(1, "CSC311", middle=1, students=[1])
    second_course = make_course(2, "CSC312", middle=1, students=[1])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}, 2: {10}},
    )

    assert (
        check_candidate(
            problem,
            {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
            second_course.course_id,
            AssignmentValue(period_id=2, hall_id=2),
        )
        == ()
    )


def test_middle_digit_zero_does_not_trigger_the_same_day_rule():
    first = make_period(1, number=1, start=time(9, 0), end=time(11, 0))
    second = make_period(2, number=2, start=time(12, 0), end=time(14, 0))
    first_course = make_course(1, "CSC301", middle=0, students=[1])
    second_course = make_course(2, "CSC302", middle=0, students=[1])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}, 2: {10}},
    )

    assert (
        check_candidate(
            problem,
            {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
            second_course.course_id,
            AssignmentValue(period_id=2, hall_id=2),
        )
        == ()
    )


# ---------------------------------------------------------------------------
# Hard constraints: halls, capacity and power
# ---------------------------------------------------------------------------
def test_hall_double_booking_is_rejected_for_overlapping_periods():
    first = make_period(1, number=1, start=time(9, 0), end=time(11, 0))
    second = make_period(2, number=2, start=time(10, 0), end=time(12, 0))
    first_course = make_course(1, "CSC301", students=[1])
    second_course = make_course(2, "CSC302", students=[2])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1)],
        availability={1: {10}, 2: {10}},
    )

    violations = check_candidate(
        problem,
        {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
        second_course.course_id,
        AssignmentValue(period_id=2, hall_id=1),
    )

    assert [violation.code for violation in violations] == [
        HardConstraint.HALL_DOUBLE_BOOKING
    ]


def test_same_hall_is_allowed_in_non_overlapping_periods():
    first = make_period(1, number=1, start=time(9, 0), end=time(11, 0))
    second = make_period(2, number=2, start=time(12, 0), end=time(14, 0))
    first_course = make_course(1, "CSC301", students=[1])
    second_course = make_course(2, "CSC302", students=[2])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[first, second],
        halls=[make_hall(1)],
        availability={1: {10}, 2: {10}},
    )

    assert (
        check_candidate(
            problem,
            {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
            second_course.course_id,
            AssignmentValue(period_id=2, hall_id=1),
        )
        == ()
    )


def test_capacity_violation_is_reported():
    course = make_course(1, "CSC301", students=range(1, 21))
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1, "Small", capacity=10)],
        availability={1: {10}},
    )

    violations = check_candidate(
        problem, {}, course.course_id, AssignmentValue(period_id=1, hall_id=1)
    )

    assert [violation.code for violation in violations] == [
        HardConstraint.HALL_CAPACITY
    ]


def test_power_violation_is_reported():
    course = make_course(
        1, "EEE301", power=PowerRequirement.RELIABLE_POWER
    )
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1, "Unreliable", status=PowerStatus.UNRELIABLE)],
        availability={1: {10}},
    )

    violations = check_candidate(
        problem, {}, course.course_id, AssignmentValue(period_id=1, hall_id=1)
    )

    assert [violation.code for violation in violations] == [
        HardConstraint.POWER_REQUIREMENT
    ]


def test_power_override_can_make_a_hall_acceptable():
    course = make_course(
        1, "EEE301", power=PowerRequirement.RELIABLE_POWER
    )
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1, "Backup Hall", status=PowerStatus.UNRELIABLE)],
        overrides={(1, 1): PowerStatus.BACKUP},
        availability={1: {10}},
    )

    assert (
        check_candidate(
            problem, {}, course.course_id, AssignmentValue(period_id=1, hall_id=1)
        )
        == ()
    )


def test_any_power_rejects_a_hall_with_no_power():
    course = make_course(1, "CSC301", power=PowerRequirement.ANY_POWER)
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1, "No Power", status=PowerStatus.NONE)],
        availability={1: {10}},
    )

    violations = check_candidate(
        problem, {}, course.course_id, AssignmentValue(period_id=1, hall_id=1)
    )

    assert [violation.code for violation in violations] == [
        HardConstraint.POWER_REQUIREMENT
    ]


# ---------------------------------------------------------------------------
# Hard constraints: invigilator count, invalid ids, complete assignments
# ---------------------------------------------------------------------------
def test_period_cannot_hold_more_examinations_than_available_invigilators():
    first_course = make_course(1, "CSC301", students=[1])
    second_course = make_course(2, "CSC302", students=[2])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[make_period(1)],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10}},
    )

    violations = check_candidate(
        problem,
        {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
        second_course.course_id,
        AssignmentValue(period_id=1, hall_id=2),
    )

    assert [violation.code for violation in violations] == [
        HardConstraint.INVIGILATOR_SHORTAGE
    ]


def test_two_invigilators_allow_two_examinations_in_one_period():
    first_course = make_course(1, "CSC301", students=[1])
    second_course = make_course(2, "CSC302", students=[2])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[make_period(1)],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10, 11}},
    )

    assert (
        check_candidate(
            problem,
            {first_course.course_id: AssignmentValue(period_id=1, hall_id=1)},
            second_course.course_id,
            AssignmentValue(period_id=1, hall_id=2),
        )
        == ()
    )


def test_unknown_period_and_hall_are_reported():
    course = make_course(1, "CSC301")
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1)],
        availability={1: {10}},
    )

    violations = check_candidate(
        problem, {}, course.course_id, AssignmentValue(period_id=999, hall_id=999)
    )

    assert {violation.code for violation in violations} == {
        HardConstraint.INVALID_PERIOD,
        HardConstraint.INVALID_HALL,
    }


def test_complete_assignment_reports_missing_and_unknown_courses():
    course = make_course(1, "CSC301")
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1)],
        availability={1: {10}},
    )

    missing = check_complete_assignment(problem, {})
    assert [violation.code for violation in missing] == [
        HardConstraint.UNASSIGNED_COURSE
    ]

    mixed = check_complete_assignment(
        problem, {999: AssignmentValue(period_id=1, hall_id=1)}
    )
    assert {violation.code for violation in mixed} == {
        HardConstraint.UNKNOWN_COURSE,
        HardConstraint.UNASSIGNED_COURSE,
    }


def test_valid_complete_assignment_has_no_violations():
    course = make_course(1, "CSC301")
    problem = make_problem(
        variables=[course],
        periods=[make_period(1)],
        halls=[make_hall(1)],
        availability={1: {10}},
    )

    assignment = {course.course_id: AssignmentValue(period_id=1, hall_id=1)}
    assert check_complete_assignment(problem, assignment) == ()


def test_complete_assignment_reports_a_conflicting_pair_once():
    first_course = make_course(1, "CSC301", students=[1])
    second_course = make_course(2, "CSC302", students=[1])
    problem = make_problem(
        variables=[first_course, second_course],
        periods=[make_period(1)],
        halls=[make_hall(1), make_hall(2)],
        availability={1: {10, 11}},
    )

    assignment = {
        first_course.course_id: AssignmentValue(period_id=1, hall_id=1),
        second_course.course_id: AssignmentValue(period_id=1, hall_id=2),
    }
    violations = check_complete_assignment(problem, assignment)

    assert sum(
        violation.code is HardConstraint.STUDENT_TIME_CONFLICT
        for violation in violations
    ) == 1


# ---------------------------------------------------------------------------
# Seeded integration for the hard rules
# ---------------------------------------------------------------------------
def test_seeded_capacity_and_power_rules_match_the_stored_data(seeded):
    problem = load_scheduling_problem(seeded)
    csc301 = next(v for v in problem.variables if v.course_code == "CSC301")
    exam_hall_two = hall_named(problem, "Examination Hall 2")
    first_period = problem.periods[0]

    violations = check_candidate(
        problem,
        {},
        csc301.course_id,
        AssignmentValue(period_id=first_period.id, hall_id=exam_hall_two.id),
    )
    codes = {violation.code for violation in violations}
    assert HardConstraint.HALL_CAPACITY in codes
    assert HardConstraint.POWER_REQUIREMENT in codes


def test_seeded_power_override_changes_feasibility(seeded):
    problem = load_scheduling_problem(seeded)
    eee301 = next(v for v in problem.variables if v.course_code == "EEE301")
    lecture_b = hall_named(problem, "Lecture Theatre B")
    lecture_a = hall_named(problem, "Lecture Theatre A")
    exam_hall_one = hall_named(problem, "Examination Hall 1")

    first_day_first = period_on(problem, TEST_START_DATE, 1)
    second_day_second = period_on(problem, date(2026, 1, 6), 2)

    unreliable = check_candidate(
        problem,
        {},
        eee301.course_id,
        AssignmentValue(period_id=first_day_first.id, hall_id=lecture_b.id),
    )
    assert HardConstraint.POWER_REQUIREMENT in {
        violation.code for violation in unreliable
    }

    overridden_down = check_candidate(
        problem,
        {},
        eee301.course_id,
        AssignmentValue(period_id=first_day_first.id, hall_id=lecture_a.id),
    )
    assert HardConstraint.POWER_REQUIREMENT in {
        violation.code for violation in overridden_down
    }

    overridden_up = check_candidate(
        problem,
        {},
        eee301.course_id,
        AssignmentValue(period_id=second_day_second.id, hall_id=exam_hall_one.id),
    )
    assert HardConstraint.POWER_REQUIREMENT not in {
        violation.code for violation in overridden_up
    }
