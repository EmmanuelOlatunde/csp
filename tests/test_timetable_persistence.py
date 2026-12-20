"""Persisting successful CSP solutions and assigning invigilators."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import func, select

from timetabling.csp import SearchResult, backtracking_search, load_scheduling_problem
from timetabling.models import (
    Course,
    ExamInvigilator,
    ExamSchedule,
    Invigilator,
    TimetableRun,
    TimetableStatus,
)
from timetabling.services import courses as course_service
from timetabling.services import exam_calendar
from timetabling.services import halls as hall_service
from timetabling.services import invigilators as invigilator_service
from timetabling.services import students as student_service
from timetabling.services import timetable_runs


def _build_scenario(
    session,
    invigilator_periods: list[tuple[str, set[int]]],
):
    """Create two independent courses, two halls, two periods and invigilators."""
    day = exam_calendar.create_exam_day(
        session, date(2026, 1, 5), periods_per_day=2
    )
    periods = {period.period_number: period for period in day.periods}

    hall_a = hall_service.create_hall(session, "Hall A", 100)
    hall_b = hall_service.create_hall(session, "Hall B", 100)
    alpha = course_service.create_course(session, "AAA101", "Alpha")
    beta = course_service.create_course(session, "BBB101", "Beta")

    student_one = student_service.create_student(session, "STU001")
    student_two = student_service.create_student(session, "STU002")
    student_service.enroll_student(session, student_one, alpha)
    student_service.enroll_student(session, student_two, beta)

    invigilators = {}
    for staff_id, period_numbers in invigilator_periods:
        invigilator = invigilator_service.create_invigilator(
            session, staff_id, f"Invigilator {staff_id}"
        )
        for period_number in sorted(period_numbers):
            invigilator_service.add_invigilator_availability(
                session, invigilator, periods[period_number]
            )
        invigilators[staff_id] = invigilator

    return {
        "periods": periods,
        "halls": {"Hall A": hall_a, "Hall B": hall_b},
        "courses": {"AAA101": alpha, "BBB101": beta},
        "invigilators": invigilators,
    }


def _staff_by_course(session, run_id: int) -> dict[str, str]:
    rows = session.execute(
        select(Course.course_code, Invigilator.staff_id)
        .select_from(ExamSchedule)
        .join(Course, Course.id == ExamSchedule.course_id)
        .join(
            ExamInvigilator,
            ExamInvigilator.exam_schedule_id == ExamSchedule.id,
        )
        .join(Invigilator, Invigilator.id == ExamInvigilator.invigilator_id)
        .where(ExamSchedule.timetable_run_id == run_id)
    ).all()
    return {course_code: staff_id for course_code, staff_id in rows}


def test_persist_solution_saves_run_schedules_and_one_invigilator_per_exam(session):
    scenario = _build_scenario(
        session,
        [("INV003", {1, 2}), ("INV001", {1, 2}), ("INV002", {1, 2})],
    )
    problem = load_scheduling_problem(session)
    result = backtracking_search(problem)
    assert result.success is True

    run = timetable_runs.persist_timetable_solution(
        session, "Published timetable", problem, result
    )
    session.commit()

    assert run.status is TimetableStatus.SUCCESSFUL

    schedules = list(
        session.scalars(
            select(ExamSchedule)
            .where(ExamSchedule.timetable_run_id == run.id)
            .order_by(ExamSchedule.course_id)
        )
    )
    assert len(schedules) == len(problem.variables)
    by_course = {schedule.course_id: schedule for schedule in schedules}
    for course_id, value in result.assignment.items():
        schedule = by_course[course_id]
        assert schedule.exam_period_id == value.period_id
        assert schedule.hall_id == value.hall_id

    # Both courses fit in the same period in different halls; they must be
    # assigned different invigilators in that period.
    alpha_schedule = by_course[scenario["courses"]["AAA101"].id]
    beta_schedule = by_course[scenario["courses"]["BBB101"].id]
    assert alpha_schedule.exam_period_id == beta_schedule.exam_period_id

    assignments = list(
        session.scalars(
            select(ExamInvigilator).where(ExamInvigilator.timetable_run_id == run.id)
        )
    )
    assert len(assignments) == len(schedules)
    for schedule in schedules:
        schedule_assignments = [
            assignment
            for assignment in assignments
            if assignment.exam_schedule_id == schedule.id
        ]
        assert len(schedule_assignments) == 1

    assert _staff_by_course(session, run.id) == {
        "AAA101": "INV001",
        "BBB101": "INV002",
    }


def test_invigilator_assignment_is_deterministic_across_runs(session):
    _build_scenario(
        session,
        [("INV003", {1, 2}), ("INV001", {1, 2}), ("INV002", {1, 2})],
    )
    problem = load_scheduling_problem(session)
    result = backtracking_search(problem)
    assert result.success is True

    first_run = timetable_runs.persist_timetable_solution(
        session, "First run", problem, result
    )
    second_run = timetable_runs.persist_timetable_solution(
        session, "Second run", problem, result
    )
    session.commit()

    first_mapping = _staff_by_course(session, first_run.id)
    second_mapping = _staff_by_course(session, second_run.id)
    assert first_mapping == {"AAA101": "INV001", "BBB101": "INV002"}
    assert second_mapping == first_mapping


def test_persist_solution_uses_only_period_available_invigilators(session):
    _build_scenario(
        session,
        [("INV001", {2}), ("INV003", {1, 2}), ("INV002", {1, 2})],
    )
    problem = load_scheduling_problem(session)
    result = backtracking_search(problem)
    assert result.success is True

    run = timetable_runs.persist_timetable_solution(
        session, "Availability run", problem, result
    )
    session.commit()

    # INV001 has the smallest staff_id but is unavailable in period 1, where
    # both examinations were placed. Only available INV002 and INV003 qualify.
    assert _staff_by_course(session, run.id) == {
        "AAA101": "INV002",
        "BBB101": "INV003",
    }


def test_persistence_rolls_back_entire_run_when_assignment_fails(session):
    scenario = _build_scenario(
        session,
        [("INV001", {1, 2}), ("INV002", {1, 2})],
    )
    problem = load_scheduling_problem(session)
    result = backtracking_search(problem)
    assert result.success is True

    # Remove one invigilator's period-1 availability after the CSP snapshot was
    # loaded. The first schedule can still be assigned, but the second cannot.
    invigilator_service.remove_invigilator_availability(
        session,
        scenario["invigilators"]["INV002"],
        scenario["periods"][1],
    )

    with pytest.raises(ValueError, match="No available invigilator remains"):
        timetable_runs.persist_timetable_solution(
            session, "Rolled-back run", problem, result
        )

    assert session.scalar(select(func.count()).select_from(TimetableRun)) == 0
    assert session.scalar(select(func.count()).select_from(ExamSchedule)) == 0
    assert session.scalar(select(func.count()).select_from(ExamInvigilator)) == 0


def test_unsuccessful_search_result_creates_no_timetable_run(session):
    problem = load_scheduling_problem(session)
    result = SearchResult(
        success=False,
        assignment={},
        message="No solution.",
    )

    with pytest.raises(ValueError, match="unsuccessful search result"):
        timetable_runs.persist_timetable_solution(
            session, "Failed run", problem, result
        )

    assert session.scalar(select(func.count()).select_from(TimetableRun)) == 0
    assert session.scalar(select(func.count()).select_from(ExamSchedule)) == 0
    assert session.scalar(select(func.count()).select_from(ExamInvigilator)) == 0


def test_list_run_schedules_returns_schedule_and_invigilator_details(session):
    scenario = _build_scenario(
        session,
        [("INV001", {1, 2}), ("INV002", {1, 2})],
    )
    problem = load_scheduling_problem(session)
    result = backtracking_search(problem)
    assert result.success is True

    run = timetable_runs.persist_timetable_solution(
        session, "Detailed run", problem, result
    )
    session.commit()

    rows = timetable_runs.list_run_schedules(session, run.id)
    period = scenario["periods"][1]
    assert rows == [
        timetable_runs.RunSchedule(
            exam_date=date(2026, 1, 5),
            period_number=1,
            start_time=period.start_time,
            end_time=period.end_time,
            course_code="AAA101",
            course_title="Alpha",
            hall_name="Hall A",
            invigilators=(("INV001", "Invigilator INV001"),),
        ),
        timetable_runs.RunSchedule(
            exam_date=date(2026, 1, 5),
            period_number=1,
            start_time=period.start_time,
            end_time=period.end_time,
            course_code="BBB101",
            course_title="Beta",
            hall_name="Hall B",
            invigilators=(("INV002", "Invigilator INV002"),),
        ),
    ]


def test_list_run_schedules_aggregates_multiple_invigilators(session):
    scenario = _build_scenario(
        session,
        [("INV003", {1, 2}), ("INV001", {1, 2}), ("INV002", {1, 2})],
    )
    problem = load_scheduling_problem(session)
    result = backtracking_search(problem)
    assert result.success is True

    run = timetable_runs.persist_timetable_solution(
        session, "Multiple invigilators", problem, result
    )
    alpha_schedule = session.scalar(
        select(ExamSchedule)
        .join(Course, Course.id == ExamSchedule.course_id)
        .where(
            ExamSchedule.timetable_run_id == run.id,
            Course.course_code == "AAA101",
        )
    )
    assert alpha_schedule is not None
    invigilator_service.assign_invigilator(
        session, alpha_schedule, scenario["invigilators"]["INV003"]
    )
    session.commit()

    rows = {
        row.course_code: row
        for row in timetable_runs.list_run_schedules(session, run.id)
    }
    assert rows["AAA101"].invigilators == (
        ("INV001", "Invigilator INV001"),
        ("INV003", "Invigilator INV003"),
    )
    assert rows["BBB101"].invigilators == (
        ("INV002", "Invigilator INV002"),
    )


def test_list_run_schedules_orders_by_date_period_course_and_hall(session):
    day_one = exam_calendar.create_exam_day(
        session, date(2026, 1, 5), periods_per_day=2
    )
    day_two = exam_calendar.create_exam_day(
        session, date(2026, 1, 6), periods_per_day=2
    )
    day_one_periods = {p.period_number: p for p in day_one.periods}
    day_two_periods = {p.period_number: p for p in day_two.periods}
    hall_a = hall_service.create_hall(session, "Hall A", 100)
    hall_b = hall_service.create_hall(session, "Hall B", 100)
    alpha = course_service.create_course(session, "AAA101", "Alpha")
    beta = course_service.create_course(session, "BBB101", "Beta")
    gamma = course_service.create_course(session, "CCC101", "Gamma")
    delta = course_service.create_course(session, "DDD101", "Delta")

    run = timetable_runs.create_timetable_run(session, "Ordered run")
    # Insert deliberately out of display order.
    timetable_runs.record_exam_schedule(
        session, run, delta, day_two_periods[1], hall_a
    )
    timetable_runs.record_exam_schedule(
        session, run, gamma, day_one_periods[2], hall_a
    )
    timetable_runs.record_exam_schedule(
        session, run, beta, day_one_periods[1], hall_a
    )
    timetable_runs.record_exam_schedule(
        session, run, alpha, day_one_periods[1], hall_b
    )
    session.commit()

    first = timetable_runs.list_run_schedules(session, run.id)
    second = timetable_runs.list_run_schedules(session, run.id)
    assert first == second
    assert [
        (row.exam_date, row.period_number, row.course_code, row.hall_name)
        for row in first
    ] == [
        (date(2026, 1, 5), 1, "AAA101", "Hall B"),
        (date(2026, 1, 5), 1, "BBB101", "Hall A"),
        (date(2026, 1, 5), 2, "CCC101", "Hall A"),
        (date(2026, 1, 6), 1, "DDD101", "Hall A"),
    ]
    assert all(row.invigilators == () for row in first)


def test_list_run_schedules_returns_empty_for_run_without_schedules(session):
    run = timetable_runs.create_timetable_run(session, "Empty run")

    assert timetable_runs.list_run_schedules(session, run.id) == []


def test_generate_timetable_with_backtracking_persists_run(session):
    _build_scenario(
        session,
        [("INV001", {1, 2}), ("INV002", {1, 2})],
    )

    outcome = timetable_runs.generate_timetable(session, "Backtracking run")
    session.commit()

    assert isinstance(outcome, timetable_runs.GenerationOutcome)
    assert outcome.result.success is True
    assert outcome.result.soft_score is None
    assert outcome.run is not None
    assert outcome.run.name == "Backtracking run"
    assert outcome.run.status is TimetableStatus.SUCCESSFUL
    assert session.scalar(select(func.count()).select_from(TimetableRun)) == 1
    assert session.scalar(select(func.count()).select_from(ExamSchedule)) == 2
    assert session.scalar(select(func.count()).select_from(ExamInvigilator)) == 2
    assert len(timetable_runs.list_run_schedules(session, outcome.run.id)) == 2


def test_generate_timetable_with_optimiser_persists_run(session):
    _build_scenario(
        session,
        [("INV001", {1, 2}), ("INV002", {1, 2})],
    )

    outcome = timetable_runs.generate_timetable(
        session, "Optimised run", optimise=True, max_extra_nodes=25
    )
    session.commit()

    assert outcome.result.success is True
    assert outcome.result.soft_score is not None
    assert outcome.result.solutions_evaluated >= 1
    assert outcome.run is not None
    assert outcome.run.name == "Optimised run"
    assert outcome.run.status is TimetableStatus.SUCCESSFUL
    assert session.scalar(select(func.count()).select_from(TimetableRun)) == 1
    assert session.scalar(select(func.count()).select_from(ExamSchedule)) == 2
    assert session.scalar(select(func.count()).select_from(ExamInvigilator)) == 2
    rows = timetable_runs.list_run_schedules(session, outcome.run.id)
    assert len(rows) == 2
    assert all(len(row.invigilators) == 1 for row in rows)


@pytest.mark.parametrize("optimise", [False, True])
def test_generate_timetable_does_not_persist_unsuccessful_search(
    session, optimise
):
    day = exam_calendar.create_exam_day(
        session, date(2026, 1, 5), periods_per_day=1
    )
    period = day.periods[0]
    hall_service.create_hall(session, "Only Hall", 100)
    alpha = course_service.create_course(session, "AAA101", "Alpha")
    beta = course_service.create_course(session, "BBB101", "Beta")
    student = student_service.create_student(session, "STU001")
    student_service.enroll_student(session, student, alpha)
    student_service.enroll_student(session, student, beta)
    invigilator = invigilator_service.create_invigilator(
        session, "INV001", "Invigilator INV001"
    )
    invigilator_service.add_invigilator_availability(
        session, invigilator, period
    )

    outcome = timetable_runs.generate_timetable(
        session,
        "Unsuccessful run",
        optimise=optimise,
        max_extra_nodes=10,
    )
    session.commit()

    assert outcome.result.success is False
    assert outcome.run is None
    assert session.scalar(select(func.count()).select_from(TimetableRun)) == 0
    assert session.scalar(select(func.count()).select_from(ExamSchedule)) == 0
    assert session.scalar(select(func.count()).select_from(ExamInvigilator)) == 0


@pytest.mark.parametrize("run_name", ["", "   "])
def test_generate_timetable_rejects_empty_run_name_before_searching(
    session, monkeypatch, run_name
):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("The solver should not run for an empty run name.")

    monkeypatch.setattr("timetabling.csp.backtracking_search", fail_if_called)
    monkeypatch.setattr("timetabling.csp.optimize_timetable", fail_if_called)

    with pytest.raises(ValueError, match="needs a name"):
        timetable_runs.generate_timetable(session, run_name)

    assert session.scalar(select(func.count()).select_from(TimetableRun)) == 0
