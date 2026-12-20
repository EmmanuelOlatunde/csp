"""Timetable runs, generation and persistence of CSP solutions.

``record_exam_schedule`` stores one course/period/hall decision, and
``persist_timetable_solution`` saves a complete successful search result with
one automatically assigned invigilator per examination. ``generate_timetable``
loads the scheduling problem once, runs the selected solver and reuses
``persist_timetable_solution`` for successful results. None of these functions
commits: the caller owns the transaction (see ``timetabling.db.session_scope``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Course,
    ExamDay,
    ExamInvigilator,
    ExamPeriod,
    ExamSchedule,
    Hall,
    Invigilator,
    TimetableRun,
    TimetableStatus,
)
from .invigilators import assign_invigilator, available_invigilators

if TYPE_CHECKING:
    from ..csp import SchedulingProblem, SearchResult


@dataclass(frozen=True)
class RunSchedule:
    """One saved examination presented for display.

    ``invigilators`` contains ``(staff_id, full_name)`` pairs ordered by staff
    ID. A schedule with several assigned invigilators lists them all.
    """

    exam_date: date
    period_number: int
    start_time: time
    end_time: time
    course_code: str
    course_title: str
    hall_name: str
    invigilators: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class GenerationOutcome:
    """The solver result and, on success, the timetable run that was saved."""

    result: SearchResult
    run: TimetableRun | None


def create_timetable_run(session: Session, name: str) -> TimetableRun:
    """Start a new generation attempt. Runs are never overwritten."""
    name = name.strip()
    if not name:
        raise ValueError("A timetable run needs a name.")

    run = TimetableRun(name=name, status=TimetableStatus.PENDING)
    session.add(run)
    session.flush()
    return run


def record_exam_schedule(
    session: Session,
    run: TimetableRun,
    course: Course,
    exam_period: ExamPeriod,
    hall: Hall,
) -> ExamSchedule:
    """Persist one course/period/hall decision for ``run``.

    The two unique constraints do the hard work:
    * a course appears once per run,
    * a hall hosts one examination per period per run.

    Capacity and overlap rules are deliberately *not* checked here; they are
    CSP constraints for the next development stage.
    """
    schedule = ExamSchedule(
        timetable_run=run,
        course=course,
        exam_period=exam_period,
        hall=hall,
    )
    session.add(schedule)
    session.flush()
    return schedule


def persist_timetable_solution(
    session: Session,
    run_name: str,
    problem: SchedulingProblem,
    result: SearchResult,
) -> TimetableRun:
    """Persist a successful CSP solution and assign invigilators.

    The result must contain one assignment for every course in ``problem``.
    Schedules are recorded in course-code order. For each schedule, the
    alphabetically first available invigilator (by ``staff_id``) who has not
    already been used in that period of this run is assigned through
    :func:`~timetabling.services.invigilators.assign_invigilator`.

    The run is marked successful only after every schedule has been saved and
    assigned. Any failure rolls back the savepoint, leaving no partial run,
    schedules or assignments. Like other services, this function does not
    commit; callers use ``session_scope`` or commit explicitly.
    """
    if not result.success:
        raise ValueError("Cannot persist an unsuccessful search result.")

    expected_course_ids = set(problem.variables_by_id)
    if set(result.assignment) != expected_course_ids:
        raise ValueError(
            "The search result's assignment does not match the scheduling problem's courses."
        )

    planned_rows: list[tuple[Course, ExamPeriod, Hall]] = []
    for variable in problem.variables:
        value = result.assignment[variable.course_id]
        course = session.get(Course, variable.course_id)
        exam_period = session.get(ExamPeriod, value.period_id)
        hall = session.get(Hall, value.hall_id)
        if course is None:
            raise ValueError(f"Course {variable.course_id!r} does not exist.")
        if exam_period is None:
            raise ValueError(f"Examination period {value.period_id!r} does not exist.")
        if hall is None:
            raise ValueError(f"Hall {value.hall_id!r} does not exist.")
        planned_rows.append((course, exam_period, hall))

    with session.begin_nested():
        run = create_timetable_run(session, run_name)
        used_invigilator_ids: dict[int, set[int]] = {}

        for course, exam_period, hall in planned_rows:
            schedule = record_exam_schedule(session, run, course, exam_period, hall)
            used = used_invigilator_ids.setdefault(exam_period.id, set())
            eligible = available_invigilators(session, exam_period)
            invigilator = next(
                (candidate for candidate in eligible if candidate.id not in used),
                None,
            )
            if invigilator is None:
                raise ValueError(
                    f"No available invigilator remains for course "
                    f"{course.course_code!r} in examination period "
                    f"{exam_period.id}."
                )
            assign_invigilator(session, schedule, invigilator)
            used.add(invigilator.id)

        run.status = TimetableStatus.SUCCESSFUL
        session.flush()

    return run


def list_timetable_runs(session: Session) -> list[TimetableRun]:
    return list(session.scalars(select(TimetableRun).order_by(TimetableRun.id)))


def list_run_schedules(session: Session, run_id: int) -> list[RunSchedule]:
    """Return one run's schedules with their assigned invigilators.

    Schedules are ordered by examination date, period number, course code and
    hall name; each schedule's invigilators are ordered by staff ID. A run
    with no schedules returns an empty list.
    """
    rows = session.execute(
        select(
            ExamSchedule.id,
            ExamDay.exam_date,
            ExamPeriod.period_number,
            ExamPeriod.start_time,
            ExamPeriod.end_time,
            Course.course_code,
            Course.course_title,
            Hall.hall_name,
            Invigilator.staff_id,
            Invigilator.full_name,
        )
        .select_from(ExamSchedule)
        .join(Course, Course.id == ExamSchedule.course_id)
        .join(ExamPeriod, ExamPeriod.id == ExamSchedule.exam_period_id)
        .join(ExamDay, ExamDay.id == ExamPeriod.exam_day_id)
        .join(Hall, Hall.id == ExamSchedule.hall_id)
        .outerjoin(
            ExamInvigilator,
            ExamInvigilator.exam_schedule_id == ExamSchedule.id,
        )
        .outerjoin(Invigilator, Invigilator.id == ExamInvigilator.invigilator_id)
        .where(ExamSchedule.timetable_run_id == run_id)
        .order_by(
            ExamDay.exam_date,
            ExamPeriod.period_number,
            Course.course_code,
            Hall.hall_name,
            Invigilator.staff_id,
        )
    ).all()

    grouped: dict[
        int,
        tuple[
            tuple[date, int, time, time, str, str, str],
            list[tuple[str, str]],
        ],
    ] = {}
    for (
        schedule_id,
        exam_date,
        period_number,
        start_time,
        end_time,
        course_code,
        course_title,
        hall_name,
        staff_id,
        full_name,
    ) in rows:
        if schedule_id not in grouped:
            grouped[schedule_id] = (
                (
                    exam_date,
                    period_number,
                    start_time,
                    end_time,
                    course_code,
                    course_title,
                    hall_name,
                ),
                [],
            )
        if staff_id is not None:
            grouped[schedule_id][1].append((staff_id, full_name))

    return [
        RunSchedule(
            exam_date=exam_date,
            period_number=period_number,
            start_time=start_time,
            end_time=end_time,
            course_code=course_code,
            course_title=course_title,
            hall_name=hall_name,
            invigilators=tuple(invigilators),
        )
        for (
            (
                exam_date,
                period_number,
                start_time,
                end_time,
                course_code,
                course_title,
                hall_name,
            ),
            invigilators,
        ) in grouped.values()
    ]


def generate_timetable(
    session: Session,
    run_name: str,
    *,
    optimise: bool = False,
    max_extra_nodes: int = 10_000,
) -> GenerationOutcome:
    """Run the selected solver and persist a successful timetable.

    The scheduling problem is loaded once. Unsuccessful results are returned
    without creating a run or schedules. Successful results are saved through
    :func:`persist_timetable_solution`, which also assigns invigilators.
    """
    run_name = run_name.strip()
    if not run_name:
        raise ValueError("A timetable run needs a name.")

    from ..csp import (
        backtracking_search,
        load_scheduling_problem,
        optimize_timetable,
    )

    problem = load_scheduling_problem(session)
    if optimise:
        result = optimize_timetable(problem, max_extra_nodes=max_extra_nodes)
    else:
        result = backtracking_search(problem)

    if not result.success:
        return GenerationOutcome(result=result, run=None)

    run = persist_timetable_solution(session, run_name, problem, result)
    return GenerationOutcome(result=result, run=run)
