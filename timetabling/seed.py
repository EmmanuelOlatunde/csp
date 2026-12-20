"""Deterministic synthetic data generation.

Two properties matter more than the exact numbers:

1. **Idempotent** - every insert is keyed on a natural key (student_id,
   course_code, hall_name, exam_date, or the student/course pair). Running the
   script twice inserts nothing the second time.
2. **Deterministic** - a fixed random seed produces the same enrolment plan on
   every machine, so tests and demonstrations are reproducible.

The numbers below are *seed defaults*, not application limits. Nothing in the
schema or the services depends on 100, 20, 5 or 17.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .models import (
    InvigilatorAvailability,
    PowerRequirement,
    PowerStatus,
    StudentCourse,
)
from .services import academics as academic_service
from .services import courses as course_service
from .services import exam_calendar, halls as hall_service, students as student_service
from .services import invigilators as invigilator_service
from .services import power as power_service

SEED_STUDENT_COUNT = 100
SEED_STUDENT_ID_PREFIX = "STU"
SEED_EXAM_DAY_COUNT = 17
SEED_RANDOM_SEED = 20260101

# (hall_name, capacity). Deliberately uneven: a large course needs a large
# hall, a small course does not. Capacity is a declared fact, not a guess.
SEED_HALLS: tuple[tuple[str, int], ...] = (
    ("Main Auditorium", 400),
    ("Lecture Theatre A", 250),
    ("Lecture Theatre B", 150),
    ("Examination Hall 1", 90),
    ("Examination Hall 2", 45),
)

# (course_code, course_title, popularity_weight).
# Weight 0 = the course exists but has no registrations. Two such courses are
# included so the "exclude empty courses" rule can be exercised immediately.
SEED_COURSES: tuple[tuple[str, str, int], ...] = (
    ("CSC301", "Data Structures and Algorithms", 30),
    ("CSC302", "Computer Architecture", 24),
    ("CSC311", "Operating Systems", 26),
    ("CSC312", "Database Systems", 28),
    ("CSC314", "Software Engineering", 18),
    ("CSC305", "Computer Networks", 20),
    ("CSC310", "Artificial Intelligence", 22),
    ("CSC318", "Human Computer Interaction", 0),
    ("EEE301", "Circuit Theory", 16),
    ("EEE311", "Digital Electronics", 14),
    ("EEE313", "Control Systems", 10),
    ("EEE305", "Electrical Machines", 12),
    ("EEE314", "Power Systems Analysis", 0),
    ("MTH301", "Linear Algebra", 15),
    ("MTH311", "Numerical Analysis", 9),
    ("MTH315", "Discrete Mathematics", 13),
    ("PHY301", "Classical Mechanics", 7),
    ("PHY311", "Electromagnetism", 5),
    ("STA301", "Probability Theory", 11),
    ("STA311", "Statistical Inference", 4),
)


# Explicit faculties and departments. Departments are assigned to courses by
# the explicit SEED_COURSE_DEPARTMENTS map below, never inferred from codes.
SEED_FACULTIES: tuple[str, ...] = (
    "Faculty of Science",
    "Faculty of Engineering",
)

SEED_DEPARTMENTS: tuple[tuple[str, str], ...] = (
    ("Faculty of Science", "Computer Science"),
    ("Faculty of Science", "Mathematics"),
    ("Faculty of Science", "Physics"),
    ("Faculty of Science", "Statistics"),
    ("Faculty of Engineering", "Electrical and Electronic Engineering"),
)

SEED_COURSE_DEPARTMENTS: dict[str, tuple[str, str]] = {
    "CSC301": ("Faculty of Science", "Computer Science"),
    "CSC302": ("Faculty of Science", "Computer Science"),
    "CSC311": ("Faculty of Science", "Computer Science"),
    "CSC312": ("Faculty of Science", "Computer Science"),
    "CSC314": ("Faculty of Science", "Computer Science"),
    "CSC305": ("Faculty of Science", "Computer Science"),
    "CSC310": ("Faculty of Science", "Computer Science"),
    "CSC318": ("Faculty of Science", "Computer Science"),
    "EEE301": ("Faculty of Engineering", "Electrical and Electronic Engineering"),
    "EEE311": ("Faculty of Engineering", "Electrical and Electronic Engineering"),
    "EEE313": ("Faculty of Engineering", "Electrical and Electronic Engineering"),
    "EEE305": ("Faculty of Engineering", "Electrical and Electronic Engineering"),
    "EEE314": ("Faculty of Engineering", "Electrical and Electronic Engineering"),
    "MTH301": ("Faculty of Science", "Mathematics"),
    "MTH311": ("Faculty of Science", "Mathematics"),
    "MTH315": ("Faculty of Science", "Mathematics"),
    "PHY301": ("Faculty of Science", "Physics"),
    "PHY311": ("Faculty of Science", "Physics"),
    "STA301": ("Faculty of Science", "Statistics"),
    "STA311": ("Faculty of Science", "Statistics"),
}

SEED_COURSE_POWER: dict[str, PowerRequirement] = {
    "CSC301": PowerRequirement.ANY_POWER,
    "CSC302": PowerRequirement.ANY_POWER,
    "CSC311": PowerRequirement.ANY_POWER,
    "CSC312": PowerRequirement.ANY_POWER,
    "CSC314": PowerRequirement.ANY_POWER,
    "CSC305": PowerRequirement.ANY_POWER,
    "CSC310": PowerRequirement.ANY_POWER,
    "CSC318": PowerRequirement.ANY_POWER,
    "EEE301": PowerRequirement.RELIABLE_POWER,
    "EEE311": PowerRequirement.RELIABLE_POWER,
    "EEE313": PowerRequirement.RELIABLE_POWER,
    "EEE305": PowerRequirement.RELIABLE_POWER,
    "EEE314": PowerRequirement.RELIABLE_POWER,
    "MTH301": PowerRequirement.NONE,
    "MTH311": PowerRequirement.NONE,
    "MTH315": PowerRequirement.NONE,
    "PHY301": PowerRequirement.ANY_POWER,
    "PHY311": PowerRequirement.ANY_POWER,
    "STA301": PowerRequirement.NONE,
    "STA311": PowerRequirement.NONE,
}

SEED_HALL_POWER: dict[str, PowerStatus] = {
    "Main Auditorium": PowerStatus.RELIABLE,
    "Lecture Theatre A": PowerStatus.RELIABLE,
    "Lecture Theatre B": PowerStatus.UNRELIABLE,
    "Examination Hall 1": PowerStatus.BACKUP,
    "Examination Hall 2": PowerStatus.NONE,
}

# (hall_name, zero-based exam-day index, period number, status)
SEED_POWER_OVERRIDES: tuple[tuple[str, int, int, PowerStatus], ...] = (
    ("Main Auditorium", 0, 3, PowerStatus.BACKUP),
    ("Lecture Theatre A", 0, 1, PowerStatus.UNRELIABLE),
    ("Examination Hall 1", 1, 2, PowerStatus.RELIABLE),
    ("Examination Hall 2", 2, 1, PowerStatus.BACKUP),
)

SEED_INVIGILATORS: tuple[tuple[str, str], ...] = (
    ("INV001", "Adaeze Okafor"),
    ("INV002", "Bola Adeyemi"),
    ("INV003", "Chidi Nwosu"),
    ("INV004", "Damilola Ogunleye"),
    ("INV005", "Emeka Eze"),
    ("INV006", "Fatima Bello"),
    ("INV007", "Grace Adebayo"),
    ("INV008", "Hassan Musa"),
    ("INV009", "Ifeoma Obi"),
    ("INV010", "Jubril Ibrahim"),
    ("INV011", "Kemi Afolabi"),
    ("INV012", "Lukman Sanni"),
)


@dataclass(frozen=True)
class SeedReport:
    """What one seed run actually did."""

    students_created: int
    students_skipped: int
    courses_created: int
    courses_skipped: int
    halls_created: int
    halls_skipped: int
    exam_days_created: int
    exam_days_skipped: int
    exam_periods_created: int
    enrolments_created: int
    enrolments_skipped: int
    faculties_created: int = 0
    faculties_skipped: int = 0
    departments_created: int = 0
    departments_skipped: int = 0
    invigilators_created: int = 0
    invigilators_skipped: int = 0
    invigilator_availability_created: int = 0
    invigilator_availability_skipped: int = 0
    power_overrides_created: int = 0
    power_overrides_skipped: int = 0


def default_start_date(today: date | None = None) -> date:
    """Next Monday on or after ``today``.

    A default, not a rule: pass ``start_date`` to use any other date. The
    academic session is never hardcoded in the schema.
    """
    today = today or date.today()
    return today + timedelta(days=(7 - today.weekday()) % 7)


def exam_dates(start: date, count: int, *, include_weekends: bool) -> list[date]:
    """``count`` dates starting at ``start``, skipping weekends by default."""
    if count < 0:
        raise ValueError("count cannot be negative.")

    dates: list[date] = []
    cursor = start
    while len(dates) < count:
        if include_weekends or cursor.weekday() < 5:
            dates.append(cursor)
        cursor += timedelta(days=1)
    return dates


def _weighted_sample(rng: random.Random, pool: list[tuple[str, int]], count: int) -> list[str]:
    """Pick ``count`` course codes without replacement, favouring popular ones.

    Popularity weights model the real world: some courses are taken by a whole
    class, others by a handful of students.
    """
    remaining = list(pool)
    chosen: list[str] = []
    for _ in range(min(count, len(remaining))):
        total_weight = sum(weight for _, weight in remaining)
        threshold = rng.uniform(0, total_weight)
        running = 0.0
        for index, (code, weight) in enumerate(remaining):
            running += weight
            if threshold <= running:
                chosen.append(code)
                remaining.pop(index)
                break
    return chosen


def build_enrolment_plan(rng: random.Random) -> dict[str, list[str]]:
    """Return ``{student_id: [course_code, ...]}`` for the whole seed.

    Built from the declared constants only (never from current database
    contents), which is what makes repeated runs produce the same plan.
    """
    enrollable = [(code, weight) for code, _, weight in SEED_COURSES if weight > 0]
    plan: dict[str, list[str]] = {}

    for number in range(1, SEED_STUDENT_COUNT + 1):
        student_id = f"{SEED_STUDENT_ID_PREFIX}{number:04d}"
        # 4 to 7 courses per student: different combinations, shared courses.
        plan[student_id] = _weighted_sample(rng, enrollable, rng.randint(4, 7))

    # Guarantee that every non-empty course is taken by at least one student,
    # so only the intended weight-0 courses end up empty.
    taken = Counter(code for codes in plan.values() for code in codes)
    for code, _ in enrollable:
        if taken[code] == 0:
            lucky_student = rng.choice(sorted(plan))
            plan[lucky_student].append(code)

    return plan


def _seed_students(session: Session) -> tuple[int, int]:
    created = skipped = 0
    for number in range(1, SEED_STUDENT_COUNT + 1):
        student_id = f"{SEED_STUDENT_ID_PREFIX}{number:04d}"
        if student_service.find_student(session, student_id) is not None:
            skipped += 1
            continue
        student_service.create_student(session, student_id)
        created += 1
    return created, skipped


def _seed_faculties_and_departments(session: Session) -> tuple[int, int, int, int, dict[tuple[str, str], object]]:
    faculties_created = faculties_skipped = 0
    departments_created = departments_skipped = 0
    faculties = {}
    for name in SEED_FACULTIES:
        existing = academic_service.find_faculty(session, name)
        if existing is None:
            faculties[name] = academic_service.create_faculty(session, name)
            faculties_created += 1
        else:
            faculties[name] = existing
            faculties_skipped += 1

    departments: dict[tuple[str, str], object] = {}
    for faculty_name, department_name in SEED_DEPARTMENTS:
        faculty = faculties[faculty_name]
        existing = academic_service.find_department(session, faculty, department_name)
        if existing is None:
            department = academic_service.create_department(session, faculty, department_name)
            departments[(faculty_name, department_name)] = department
            departments_created += 1
        else:
            departments[(faculty_name, department_name)] = existing
            departments_skipped += 1
    return (
        faculties_created,
        faculties_skipped,
        departments_created,
        departments_skipped,
        departments,
    )


def _seed_courses(
    session: Session, departments: dict[tuple[str, str], object]
) -> tuple[int, int]:
    created = skipped = 0
    for code, title, _weight in SEED_COURSES:
        department = departments[SEED_COURSE_DEPARTMENTS[code]]
        requirement = SEED_COURSE_POWER[code]
        existing = course_service.find_course(session, code)
        if existing is not None:
            skipped += 1
            # Backfill the new scheduling information on previously seeded
            # courses only while it is still unset/default; never overwrite an
            # explicit administrator choice.
            updates = {}
            if existing.department_id is None:
                updates["department_id"] = department.id
            if (
                existing.power_requirement is PowerRequirement.NONE
                and requirement is not PowerRequirement.NONE
            ):
                updates["power_requirement"] = requirement
            if updates:
                course_service.update_course(session, existing, **updates)
            continue
        course_service.create_course(
            session,
            code,
            title,
            department_id=department.id,
            power_requirement=requirement,
        )
        created += 1
    return created, skipped


def _seed_halls(session: Session) -> tuple[int, int]:
    existing = {hall.hall_name: hall for hall in hall_service.list_halls(session)}
    created = skipped = 0
    for name, capacity in SEED_HALLS:
        status = SEED_HALL_POWER.get(name, PowerStatus.UNRELIABLE)
        if name in existing:
            skipped += 1
            hall = existing[name]
            if hall.default_power_status is PowerStatus.UNRELIABLE and status is not PowerStatus.UNRELIABLE:
                hall_service.update_hall(session, hall, default_power_status=status)
            continue
        hall_service.create_hall(
            session, name, capacity, default_power_status=status
        )
        created += 1
    return created, skipped


def _seed_power_overrides(session: Session) -> tuple[int, int]:
    created = skipped = 0
    halls = {hall.hall_name: hall for hall in hall_service.list_halls(session)}
    exam_days = exam_calendar.list_exam_days(session)
    for hall_name, day_index, period_number, status in SEED_POWER_OVERRIDES:
        hall = halls.get(hall_name)
        if hall is None or day_index >= len(exam_days):
            continue
        day = exam_days[day_index]
        period = next(
            (item for item in day.periods if item.period_number == period_number),
            None,
        )
        if period is None:
            continue
        if power_service.find_power_override(session, hall, period) is not None:
            skipped += 1
            continue
        power_service.set_hall_power_override(session, hall, period, status)
        created += 1
    return created, skipped


def _seed_invigilators(session: Session) -> tuple[int, int, int, int]:
    created = skipped = 0
    available_created = available_skipped = 0
    invigilators = []
    for staff_id, full_name in SEED_INVIGILATORS:
        existing = invigilator_service.find_invigilator(session, staff_id)
        if existing is not None:
            invigilators.append(existing)
            skipped += 1
            continue
        invigilators.append(invigilator_service.create_invigilator(session, staff_id, full_name))
        created += 1

    all_periods = [
        period
        for day in exam_calendar.list_exam_days(session)
        for period in sorted(day.periods, key=lambda item: item.period_number)
    ]
    existing_pairs = {
        (invigilator_id, period_id)
        for invigilator_id, period_id in session.execute(
            select(
                InvigilatorAvailability.invigilator_id,
                InvigilatorAvailability.exam_period_id,
            )
        ).all()
    }

    for inv_index, invigilator in enumerate(invigilators, start=1):
        for period_index, period in enumerate(all_periods, start=1):
            # Deterministic pattern: roughly five of every six periods are
            # available, so the availability page shows both states.
            if (inv_index + period_index) % 6 == 0:
                continue
            if (invigilator.id, period.id) in existing_pairs:
                available_skipped += 1
                continue
            session.add(
                InvigilatorAvailability(invigilator=invigilator, exam_period=period)
            )
            available_created += 1
    session.flush()
    return created, skipped, available_created, available_skipped


def _seed_exam_days(
    session: Session,
    dates: list[date],
    periods_per_day: int | None,
    settings: Settings | None,
) -> tuple[int, int, int]:
    existing = {day.exam_date for day in exam_calendar.list_exam_days(session)}
    created = skipped = periods_created = 0
    for exam_date in dates:
        if exam_date in existing:
            skipped += 1
            continue
        day = exam_calendar.create_exam_day(
            session,
            exam_date,
            periods_per_day=periods_per_day,
            settings=settings,
        )
        periods_created += len(day.periods)
        created += 1
    return created, skipped, periods_created


def _seed_enrolments(session: Session, plan: dict[str, list[str]]) -> tuple[int, int]:
    students = {student.student_id: student for student in student_service.list_students(session)}
    courses = {course.course_code: course for course in course_service.list_courses(session)}
    existing = {
        (student_id, course_id)
        for student_id, course_id in session.execute(
            select(StudentCourse.student_id, StudentCourse.course_id)
        ).all()
    }

    created = skipped = 0
    for student_id, course_codes in plan.items():
        student = students[student_id]
        for code in course_codes:
            course = courses[code]
            if (student.id, course.id) in existing:
                skipped += 1
                continue
            session.add(StudentCourse(student_id=student.id, course_id=course.id))
            existing.add((student.id, course.id))
            created += 1
    session.flush()
    return created, skipped


def seed_database(
    session: Session,
    *,
    start_date: date | None = None,
    exam_day_count: int = SEED_EXAM_DAY_COUNT,
    periods_per_day: int | None = None,
    include_weekends: bool = False,
    rng_seed: int = SEED_RANDOM_SEED,
    settings: Settings | None = None,
) -> SeedReport:
    """Insert the synthetic dataset, skipping rows that already exist.

    The function does not commit; the caller decides when the transaction ends.
    """
    start_date = start_date or default_start_date()

    students_created, students_skipped = _seed_students(session)
    (
        faculties_created,
        faculties_skipped,
        departments_created,
        departments_skipped,
        departments,
    ) = _seed_faculties_and_departments(session)
    courses_created, courses_skipped = _seed_courses(session, departments)
    halls_created, halls_skipped = _seed_halls(session)

    dates = exam_dates(start_date, exam_day_count, include_weekends=include_weekends)
    days_created, days_skipped, periods_created = _seed_exam_days(
        session, dates, periods_per_day, settings
    )

    (
        invigilators_created,
        invigilators_skipped,
        availability_created,
        availability_skipped,
    ) = _seed_invigilators(session)
    power_overrides_created, power_overrides_skipped = _seed_power_overrides(session)

    plan = build_enrolment_plan(random.Random(rng_seed))
    enrolments_created, enrolments_skipped = _seed_enrolments(session, plan)

    return SeedReport(
        students_created=students_created,
        students_skipped=students_skipped,
        courses_created=courses_created,
        courses_skipped=courses_skipped,
        halls_created=halls_created,
        halls_skipped=halls_skipped,
        exam_days_created=days_created,
        exam_days_skipped=days_skipped,
        exam_periods_created=periods_created,
        enrolments_created=enrolments_created,
        enrolments_skipped=enrolments_skipped,
        faculties_created=faculties_created,
        faculties_skipped=faculties_skipped,
        departments_created=departments_created,
        departments_skipped=departments_skipped,
        invigilators_created=invigilators_created,
        invigilators_skipped=invigilators_skipped,
        invigilator_availability_created=availability_created,
        invigilator_availability_skipped=availability_skipped,
        power_overrides_created=power_overrides_created,
        power_overrides_skipped=power_overrides_skipped,
    )
