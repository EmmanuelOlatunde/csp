"""Scheduling data: faculties/departments, invigilators, availability and power."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from conftest import TEST_START_DATE
from timetabling.domain import DuplicateRecordError, HistoricalRecordError
from timetabling.models import (
    Department,
    ExamDay,
    ExamInvigilator,
    ExamPeriod,
    ExamSchedule,
    Faculty,
    Hall,
    HallPowerAvailability,
    Invigilator,
    InvigilatorAvailability,
    PowerRequirement,
    PowerStatus,
)
from timetabling.seed import seed_database
from timetabling.services import academics as academic_service
from timetabling.services import courses as course_service
from timetabling.services import exam_calendar, halls as hall_service
from timetabling.services import invigilators as invigilator_service
from timetabling.services import power as power_service
from timetabling.services import timetable_runs


# ---------------------------------------------------------------------------
# Seed, faculties and departments
# ---------------------------------------------------------------------------
def test_seed_assigns_departments_and_power_requirements_explicitly(seeded):
    faculties = academic_service.list_faculties(seeded)
    departments = academic_service.list_departments(seeded)
    assert {faculty.name for faculty in faculties} == {
        "Faculty of Science",
        "Faculty of Engineering",
    }
    assert len(departments) == 5
    assert all(department.faculty is not None for department in departments)

    csc = course_service.find_course(seeded, "CSC301")
    eee = course_service.find_course(seeded, "EEE301")
    mth = course_service.find_course(seeded, "MTH301")
    assert csc.department.name == "Computer Science"
    assert csc.department.faculty.name == "Faculty of Science"
    assert eee.department.name == "Electrical and Electronic Engineering"
    assert eee.department.faculty.name == "Faculty of Engineering"
    assert mth.department.name == "Mathematics"
    assert csc.power_requirement is PowerRequirement.ANY_POWER
    assert eee.power_requirement is PowerRequirement.RELIABLE_POWER
    assert mth.power_requirement is PowerRequirement.NONE

    # A new course gets no department implicitly, even when its code looks
    # like a seeded department prefix.
    course = course_service.create_course(seeded, "CSC001", "Unassigned Course")
    seeded.commit()
    assert course.department_id is None
    assert course.power_requirement is PowerRequirement.NONE


def test_seed_new_scheduling_data_is_idempotent(seeded):
    counts_before = {
        model.__name__: seeded.scalar(select(func.count()).select_from(model))
        for model in (
            Faculty,
            Department,
            Invigilator,
            InvigilatorAvailability,
            HallPowerAvailability,
        )
    }
    assert counts_before == {
        "Faculty": 2,
        "Department": 5,
        "Invigilator": 12,
        "InvigilatorAvailability": 510,
        "HallPowerAvailability": 4,
    }

    report = seed_database(seeded, start_date=TEST_START_DATE)
    seeded.commit()

    assert report.faculties_created == 0
    assert report.departments_created == 0
    assert report.invigilators_created == 0
    assert report.invigilator_availability_created == 0
    assert report.power_overrides_created == 0
    for model in (
        Faculty,
        Department,
        Invigilator,
        InvigilatorAvailability,
        HallPowerAvailability,
    ):
        assert (
            seeded.scalar(select(func.count()).select_from(model))
            == counts_before[model.__name__]
        )


def test_faculty_and_department_management_rejects_duplicates(session):
    science = academic_service.create_faculty(session, "  Faculty of Science  ")
    assert science.name == "Faculty of Science"
    with pytest.raises(DuplicateRecordError):
        academic_service.create_faculty(session, "Faculty of Science")
    with pytest.raises(ValueError):
        academic_service.create_faculty(session, "   ")

    computer = academic_service.create_department(session, science, "Computer Science")
    engineering = academic_service.create_faculty(session, "Faculty of Engineering")
    # Same department name under another faculty is allowed.
    other = academic_service.create_department(session, engineering, "Computer Science")
    assert computer.id != other.id
    with pytest.raises(DuplicateRecordError):
        academic_service.create_department(session, science, "Computer Science")
    with pytest.raises(ValueError):
        academic_service.create_department(session, science, "  ")

    assert academic_service.find_department(session, science, "Computer Science") is computer
    departments = academic_service.list_departments(session)
    assert {department.faculty.name for department in departments} == {
        "Faculty of Science",
        "Faculty of Engineering",
    }
    session.commit()


def test_course_department_and_power_requirement_can_be_edited_or_cleared(seeded):
    faculty = academic_service.create_faculty(seeded, "Faculty of Arts")
    department = academic_service.create_department(seeded, faculty, "History")
    course = course_service.create_course(
        seeded,
        "HIS301",
        "History of Science",
        department_id=department.id,
        power_requirement=PowerRequirement.ANY_POWER,
    )
    seeded.commit()
    assert course.department_id == department.id
    assert course.power_requirement is PowerRequirement.ANY_POWER

    course_service.update_course(
        seeded,
        course,
        department_id=None,
        power_requirement=PowerRequirement.RELIABLE_POWER,
    )
    seeded.commit()
    assert course.department_id is None
    assert course.power_requirement is PowerRequirement.RELIABLE_POWER

    with pytest.raises(ValueError, match="does not exist"):
        course_service.update_course(seeded, course, department_id=999_999)
    with pytest.raises(ValueError, match="Invalid power requirement"):
        course_service.update_course(seeded, course, power_requirement="solar")
    assert course.department_id is None
    assert course.power_requirement is PowerRequirement.RELIABLE_POWER

    with pytest.raises(ValueError, match="does not exist"):
        course_service.create_course(seeded, "HIS302", "Missing Department", department_id=999_999)


# ---------------------------------------------------------------------------
# Invigilators and explicit availability
# ---------------------------------------------------------------------------
def test_invigilator_create_search_edit_and_validation(seeded):
    invigilator = invigilator_service.create_invigilator(seeded, "  INV900 ", "  Test Person ")
    seeded.commit()
    assert (invigilator.staff_id, invigilator.full_name) == ("INV900", "Test Person")
    assert invigilator_service.find_invigilator(seeded, "INV900") is invigilator

    with pytest.raises(DuplicateRecordError):
        invigilator_service.create_invigilator(seeded, "INV900", "Someone Else")
    with pytest.raises(ValueError):
        invigilator_service.create_invigilator(seeded, "  ", "No ID")
    with pytest.raises(ValueError):
        invigilator_service.create_invigilator(seeded, "INV901", "  ")

    matches = invigilator_service.search_invigilators(seeded, "inv900")
    assert [item.staff_id for item in matches] == ["INV900"]
    matches = invigilator_service.search_invigilators(seeded, "test person")
    assert "INV900" in [item.staff_id for item in matches]

    invigilator_service.update_invigilator(
        seeded, invigilator, staff_id="INV901", full_name="Renamed Person"
    )
    seeded.commit()
    assert invigilator_service.find_invigilator(seeded, "INV900") is None
    assert invigilator_service.find_invigilator(seeded, "INV901").full_name == "Renamed Person"

    with pytest.raises(DuplicateRecordError):
        invigilator_service.update_invigilator(seeded, invigilator, staff_id="INV001")
    with pytest.raises(ValueError):
        invigilator_service.update_invigilator(seeded, invigilator, full_name="  ")
    assert invigilator.staff_id == "INV901"


def test_invigilator_delete_cascades_availability_without_assignments(seeded):
    invigilator = invigilator_service.create_invigilator(seeded, "INV910", "To Delete")
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    invigilator_service.add_invigilator_availability(seeded, invigilator, period)
    seeded.commit()
    assert invigilator_service.availability_count_for_invigilator(seeded, invigilator) == 1

    invigilator_service.delete_invigilator(seeded, invigilator)
    seeded.commit()
    assert seeded.get(Invigilator, invigilator.id) is None
    assert (
        seeded.scalar(
            select(func.count())
            .select_from(InvigilatorAvailability)
            .where(InvigilatorAvailability.invigilator_id == invigilator.id)
        )
        == 0
    )


def test_availability_is_explicit_add_duplicate_remove_and_queries(seeded):
    invigilator = invigilator_service.create_invigilator(seeded, "INV920", "Available Test")
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    seeded.commit()

    # No row means unavailable.
    assert invigilator_service.is_available(seeded, invigilator, period) is False
    assert invigilator_service.available_periods_for_invigilator(seeded, invigilator) == []
    assert invigilator not in invigilator_service.available_invigilators(seeded, period)

    invigilator_service.add_invigilator_availability(seeded, invigilator, period)
    seeded.commit()
    assert invigilator_service.is_available(seeded, invigilator, period) is True
    assert invigilator_service.available_periods_for_invigilator(seeded, invigilator) == [period]
    assert invigilator in invigilator_service.available_invigilators(seeded, period)
    assert invigilator_service.availability_count_for_invigilator(seeded, invigilator) == 1

    with pytest.raises(DuplicateRecordError):
        invigilator_service.add_invigilator_availability(seeded, invigilator, period)

    invigilator_service.remove_invigilator_availability(seeded, invigilator, period)
    seeded.commit()
    assert invigilator_service.is_available(seeded, invigilator, period) is False
    with pytest.raises(ValueError):
        invigilator_service.remove_invigilator_availability(seeded, invigilator, period)


def test_set_day_availability_replaces_only_selected_day(seeded):
    invigilator = invigilator_service.create_invigilator(seeded, "INV930", "Day Test")
    day_one, day_two = exam_calendar.list_exam_days(seeded)[:2]
    seeded.commit()

    assert invigilator_service.set_day_availability(
        seeded, invigilator, day_one, [1, 3]
    ) == [1, 3]
    seeded.commit()
    available = invigilator_service.available_periods_for_invigilator(seeded, invigilator)
    assert [(period.exam_day_id, period.period_number) for period in available] == [
        (day_one.id, 1),
        (day_one.id, 3),
    ]

    invigilator_service.set_day_availability(seeded, invigilator, day_two, [2])
    seeded.commit()
    available = invigilator_service.available_periods_for_invigilator(seeded, invigilator)
    assert [(period.exam_day_id, period.period_number) for period in available] == [
        (day_one.id, 1),
        (day_one.id, 3),
        (day_two.id, 2),
    ]

    invigilator_service.set_day_availability(seeded, invigilator, day_one, [2])
    seeded.commit()
    available = invigilator_service.available_periods_for_invigilator(seeded, invigilator)
    assert [(period.exam_day_id, period.period_number) for period in available] == [
        (day_one.id, 2),
        (day_two.id, 2),
    ]

    with pytest.raises(ValueError, match="no period"):
        invigilator_service.set_day_availability(seeded, invigilator, day_one, [2, 9])
    available = invigilator_service.available_periods_for_invigilator(seeded, invigilator)
    assert len(available) == 2


def test_availability_duplicate_is_blocked_by_the_database(seeded):
    invigilator = invigilator_service.create_invigilator(seeded, "INV940", "Raw Duplicate")
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    invigilator_service.add_invigilator_availability(seeded, invigilator, period)
    seeded.commit()

    with pytest.raises(IntegrityError):
        seeded.execute(
            text(
                "INSERT INTO invigilator_availability (invigilator_id, exam_period_id) "
                "VALUES (:invigilator_id, :period_id)"
            ),
            {"invigilator_id": invigilator.id, "period_id": period.id},
        )
    seeded.rollback()


# ---------------------------------------------------------------------------
# Power availability
# ---------------------------------------------------------------------------
def test_power_defaults_overrides_effective_and_clear(seeded):
    hall = hall_service.create_hall(seeded, "Power Test Hall", 80)
    seeded.commit()
    assert hall.default_power_status is PowerStatus.UNRELIABLE

    backup_hall = hall_service.create_hall(
        seeded, "Backup Hall", 60, default_power_status=PowerStatus.BACKUP
    )
    seeded.commit()
    assert backup_hall.default_power_status is PowerStatus.BACKUP

    with pytest.raises(ValueError):
        hall_service.update_hall(seeded, hall, default_power_status="solar")
    assert hall.default_power_status is PowerStatus.UNRELIABLE

    hall_service.update_hall(seeded, hall, default_power_status=PowerStatus.RELIABLE)
    seeded.commit()
    assert hall.default_power_status is PowerStatus.RELIABLE

    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    assert power_service.effective_power_status(seeded, hall, period) is PowerStatus.RELIABLE

    override = power_service.set_hall_power_override(
        seeded, hall, period, PowerStatus.NONE
    )
    seeded.commit()
    assert power_service.effective_power_status(seeded, hall, period) is PowerStatus.NONE
    assert power_service.find_power_override(seeded, hall, period).status is PowerStatus.NONE

    # Changing the override updates the same row instead of duplicating it.
    changed = power_service.set_hall_power_override(
        seeded, hall, period, PowerStatus.BACKUP
    )
    seeded.commit()
    assert changed.id == override.id
    assert power_service.effective_power_status(seeded, hall, period) is PowerStatus.BACKUP
    assert (
        seeded.scalar(
            select(func.count())
            .select_from(HallPowerAvailability)
            .where(HallPowerAvailability.hall_id == hall.id)
        )
        == 1
    )

    entries = power_service.power_statuses_for_hall(seeded, hall)
    assert len(entries) == 51
    overridden = [entry for entry in entries if entry.is_override]
    assert len(overridden) == 1
    assert overridden[0].exam_period.id == period.id
    assert overridden[0].status is PowerStatus.BACKUP
    assert overridden[0].override_status is PowerStatus.BACKUP
    assert all(
        entry.status is PowerStatus.RELIABLE
        for entry in entries
        if entry.exam_period.id != period.id
    )

    assert power_service.clear_hall_power_override(seeded, hall, period) is True
    seeded.commit()
    assert power_service.effective_power_status(seeded, hall, period) is PowerStatus.RELIABLE
    assert power_service.clear_hall_power_override(seeded, hall, period) is False


def test_power_and_course_requirement_validation_and_database_checks(seeded):
    with pytest.raises(ValueError):
        power_service.coerce_power_status("solar")
    with pytest.raises(ValueError):
        power_service.coerce_power_requirement("solar")
    with pytest.raises(ValueError):
        hall_service.create_hall(seeded, "Bad Power Hall", 20, default_power_status="solar")
    with pytest.raises(ValueError):
        course_service.create_course(
            seeded, "CSC001", "Invalid Power", power_requirement="solar"
        )

    with pytest.raises(IntegrityError):
        seeded.execute(
            text(
                "INSERT INTO halls (hall_name, capacity, default_power_status) "
                "VALUES ('Raw Bad Hall', 20, 'solar')"
            )
        )
    seeded.rollback()

    hall = hall_service.create_hall(seeded, "Constraint Hall", 20)
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    seeded.commit()
    with pytest.raises(IntegrityError):
        seeded.execute(
            text(
                "INSERT INTO hall_power_availability (hall_id, exam_period_id, status) "
                "VALUES (:hall_id, :period_id, 'solar')"
            ),
            {"hall_id": hall.id, "period_id": period.id},
        )
    seeded.rollback()

    power_service.set_hall_power_override(seeded, hall, period, PowerStatus.NONE)
    seeded.commit()
    with pytest.raises(IntegrityError):
        seeded.execute(
            text(
                "INSERT INTO hall_power_availability (hall_id, exam_period_id, status) "
                "VALUES (:hall_id, :period_id, 'reliable')"
            ),
            {"hall_id": hall.id, "period_id": period.id},
        )
    seeded.rollback()


# ---------------------------------------------------------------------------
# Assignment rules and historical protection
# ---------------------------------------------------------------------------
def test_assignment_requires_availability_and_allows_multiple_invigilators(seeded):
    run = timetable_runs.create_timetable_run(seeded, "Assignment run")
    course_one = course_service.find_course(seeded, "CSC301")
    course_two = course_service.find_course(seeded, "CSC302")
    hall_one, hall_two = hall_service.list_halls(seeded)[:2]
    day = exam_calendar.list_exam_days(seeded)[0]
    period_one, period_two = day.periods[0], day.periods[1]
    schedule_one = timetable_runs.record_exam_schedule(
        seeded, run, course_one, period_one, hall_one
    )
    timetable_runs.record_exam_schedule(seeded, run, course_two, period_two, hall_two)

    first = invigilator_service.create_invigilator(seeded, "INV950", "First Invigilator")
    second = invigilator_service.create_invigilator(seeded, "INV951", "Second Invigilator")
    seeded.commit()

    with pytest.raises(ValueError, match="not available"):
        invigilator_service.assign_invigilator(seeded, schedule_one, first)

    invigilator_service.add_invigilator_availability(seeded, first, period_one)
    invigilator_service.add_invigilator_availability(seeded, second, period_one)
    seeded.commit()

    first_assignment = invigilator_service.assign_invigilator(
        seeded, schedule_one, first
    )
    second_assignment = invigilator_service.assign_invigilator(
        seeded, schedule_one, second
    )
    seeded.commit()

    assert first_assignment.id != second_assignment.id
    assert first_assignment.timetable_run_id == run.id
    assert first_assignment.exam_period_id == period_one.id
    assignments = list(
        seeded.scalars(
            select(ExamInvigilator).where(
                ExamInvigilator.exam_schedule_id == schedule_one.id
            )
        )
    )
    assert {assignment.invigilator_id for assignment in assignments} == {
        first.id,
        second.id,
    }

    with pytest.raises(DuplicateRecordError):
        invigilator_service.assign_invigilator(seeded, schedule_one, first)


def test_assignment_rejects_simultaneous_supervision_in_the_same_run(seeded):
    first_run = timetable_runs.create_timetable_run(seeded, "Run one")
    second_run = timetable_runs.create_timetable_run(seeded, "Run two")
    course_one = course_service.find_course(seeded, "CSC301")
    course_two = course_service.find_course(seeded, "CSC302")
    hall_one, hall_two = hall_service.list_halls(seeded)[:2]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]

    first_exam = timetable_runs.record_exam_schedule(
        seeded, first_run, course_one, period, hall_one
    )
    second_exam = timetable_runs.record_exam_schedule(
        seeded, first_run, course_two, period, hall_two
    )
    other_run_exam = timetable_runs.record_exam_schedule(
        seeded, second_run, course_one, period, hall_one
    )
    invigilator = invigilator_service.create_invigilator(seeded, "INV960", "Conflict Test")
    invigilator_service.add_invigilator_availability(seeded, invigilator, period)
    seeded.commit()

    invigilator_service.assign_invigilator(seeded, first_exam, invigilator)
    seeded.commit()

    with pytest.raises(ValueError, match="already supervising"):
        invigilator_service.assign_invigilator(seeded, second_exam, invigilator)

    # Another timetable run is independent history.
    other_assignment = invigilator_service.assign_invigilator(
        seeded, other_run_exam, invigilator
    )
    seeded.commit()
    assert other_assignment.id is not None
    assert invigilator_service.assignment_count_for_invigilator(seeded, invigilator) == 2


def test_invigilator_with_assignment_is_history_protected(seeded):
    run = timetable_runs.create_timetable_run(seeded, "Protected run")
    course = course_service.find_course(seeded, "CSC301")
    hall = hall_service.list_halls(seeded)[0]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    schedule = timetable_runs.record_exam_schedule(seeded, run, course, period, hall)
    invigilator = invigilator_service.create_invigilator(seeded, "INV970", "Protected Staff")
    invigilator_service.add_invigilator_availability(seeded, invigilator, period)
    invigilator_service.assign_invigilator(seeded, schedule, invigilator)
    seeded.commit()

    with pytest.raises(HistoricalRecordError, match="INV970"):
        invigilator_service.delete_invigilator(seeded, invigilator)
    assert seeded.get(Invigilator, invigilator.id) is not None

    with pytest.raises(IntegrityError):
        seeded.execute(delete(Invigilator).where(Invigilator.id == invigilator.id))
    seeded.rollback()
    assert seeded.get(Invigilator, invigilator.id) is not None

    run = seeded.get(type(run), run.id)
    seeded.delete(run)
    seeded.commit()

    invigilator = seeded.get(Invigilator, invigilator.id)
    invigilator_service.delete_invigilator(seeded, invigilator)
    seeded.commit()
    assert seeded.get(Invigilator, invigilator.id) is None


def test_exam_invigilator_database_constraints_reject_duplicates_and_bad_links(seeded):
    run = timetable_runs.create_timetable_run(seeded, "Constraint run")
    course_one = course_service.find_course(seeded, "CSC301")
    course_two = course_service.find_course(seeded, "CSC302")
    hall_one, hall_two = hall_service.list_halls(seeded)[:2]
    period = exam_calendar.list_exam_days(seeded)[0].periods[0]
    first_exam = timetable_runs.record_exam_schedule(
        seeded, run, course_one, period, hall_one
    )
    timetable_runs.record_exam_schedule(seeded, run, course_two, period, hall_two)
    first = invigilator_service.create_invigilator(seeded, "INV980", "First Constraint")
    second = invigilator_service.create_invigilator(seeded, "INV981", "Second Constraint")
    invigilator_service.add_invigilator_availability(seeded, first, period)
    invigilator_service.add_invigilator_availability(seeded, second, period)
    invigilator_service.assign_invigilator(seeded, first_exam, first)
    seeded.commit()

    with pytest.raises(IntegrityError):
        seeded.execute(
            text(
                "INSERT INTO exam_invigilators "
                "(exam_schedule_id, invigilator_id, timetable_run_id, exam_period_id) "
                "VALUES (:schedule_id, :invigilator_id, :run_id, :period_id)"
            ),
            {
                "schedule_id": first_exam.id,
                "invigilator_id": first.id,
                "run_id": run.id,
                "period_id": period.id,
            },
        )
    seeded.rollback()

    # The carried run/period must match the referenced schedule (composite FK).
    with pytest.raises(IntegrityError):
        seeded.execute(
            text(
                "INSERT INTO exam_invigilators "
                "(exam_schedule_id, invigilator_id, timetable_run_id, exam_period_id) "
                "VALUES (:schedule_id, :invigilator_id, :run_id, :period_id)"
            ),
            {
                "schedule_id": first_exam.id,
                "invigilator_id": second.id,
                "run_id": 999_999,
                "period_id": period.id,
            },
        )
    seeded.rollback()

    assert (
        seeded.scalar(
            select(func.count())
            .select_from(ExamInvigilator)
            .where(ExamInvigilator.exam_schedule_id == first_exam.id)
        )
        == 1
    )
