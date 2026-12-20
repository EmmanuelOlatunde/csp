"""Course operations, including the course-code validation rule."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain import DuplicateRecordError, HistoricalRecordError, parse_course_code
from ..models import Course, Department, ExamSchedule, PowerRequirement
from .power import coerce_power_requirement

_UNSET = object()


def _validate_department(session: Session, department_id: int | None) -> int | None:
    if department_id is None:
        return None
    department = session.get(Department, department_id)
    if department is None:
        raise ValueError(f"Department {department_id!r} does not exist.")
    return department.id


def create_course(
    session: Session,
    course_code: str,
    course_title: str,
    *,
    department_id: int | None = None,
    power_requirement: PowerRequirement | str = PowerRequirement.NONE,
) -> Course:
    """Validate the code, derive the middle digit, then insert the course.

    ``middle_digit`` is never passed in by the caller: it is always derived
    from the validated code, so the column cannot drift away from the code.
    The department is an explicit selection, never inferred from the code.
    """
    code, middle_digit = parse_course_code(course_code)
    title = course_title.strip()
    if not title:
        raise ValueError("course_title cannot be empty.")
    department_id = _validate_department(session, department_id)
    requirement = coerce_power_requirement(power_requirement)

    if session.scalar(select(Course).where(Course.course_code == code)) is not None:
        raise DuplicateRecordError(f"Course {code!r} already exists.")

    course = Course(
        course_code=code,
        course_title=title,
        middle_digit=middle_digit,
        department_id=department_id,
        power_requirement=requirement,
    )
    session.add(course)
    session.flush()
    return course


def find_course(session: Session, course_code: str) -> Course | None:
    code, _ = parse_course_code(course_code)
    return session.scalar(select(Course).where(Course.course_code == code))


def list_courses(session: Session) -> list[Course]:
    return list(session.scalars(select(Course).order_by(Course.course_code)))


def search_courses(session: Session, query: str) -> list[Course]:
    """Case-insensitive partial match on code or title; empty query lists all."""
    term = query.strip()
    statement = select(Course).order_by(Course.course_code)
    if term:
        pattern = f"%{term}%"
        statement = statement.where(
            Course.course_code.ilike(pattern) | Course.course_title.ilike(pattern)
        )
    return list(session.scalars(statement))


def update_course(
    session: Session,
    course: Course,
    *,
    course_code: str | None = None,
    course_title: str | None = None,
    department_id: int | None | object = _UNSET,
    power_requirement: PowerRequirement | str | None = None,
) -> Course:
    """Edit a course title, code, department and power requirement.

    * The title, department and power requirement can always be changed.
    * The code can only change while the course is not part of a saved
      timetable. The middle digit is derived from the new code, so allowing
      the change afterwards would silently alter the meaning of history.
    * Pass ``department_id=None`` explicitly to clear a department; omitting
      the argument leaves the current department unchanged.
    """
    new_title: str | None = None
    new_code: str | None = None
    new_middle_digit: int | None = None
    new_department_id: int | None = None
    new_requirement: PowerRequirement | None = None

    if course_title is not None:
        title = course_title.strip()
        if not title:
            raise ValueError("course_title cannot be empty.")
        new_title = title

    if course_code is not None:
        code, middle_digit = parse_course_code(course_code)
        if code != course.course_code:
            schedule_count = _schedule_count(session, course)
            if schedule_count:
                raise HistoricalRecordError(
                    f"Course {course.course_code!r} appears in {schedule_count} saved exam "
                    "schedule(s), so its code cannot change. The title can still be edited."
                )
            duplicate = session.scalar(select(Course).where(Course.course_code == code))
            if duplicate is not None and duplicate.id != course.id:
                raise DuplicateRecordError(f"Course {code!r} already exists.")
            new_code = code
            new_middle_digit = middle_digit

    if department_id is not _UNSET:
        new_department_id = _validate_department(session, department_id)  # type: ignore[arg-type]

    if power_requirement is not None:
        new_requirement = coerce_power_requirement(power_requirement)

    if new_title is not None:
        course.course_title = new_title
    if new_code is not None:
        course.course_code = new_code
        course.middle_digit = new_middle_digit
    if department_id is not _UNSET:
        course.department_id = new_department_id
    if new_requirement is not None:
        course.power_requirement = new_requirement

    session.flush()
    return course


def _schedule_count(session: Session, course: Course) -> int:
    return (
        session.scalar(
            select(func.count()).select_from(ExamSchedule).where(ExamSchedule.course_id == course.id)
        )
        or 0
    )


def delete_course(session: Session, course: Course) -> None:
    """Delete a course and its registrations, unless it is in a timetable.

    * No timetable history  -> registrations are removed (cascade) and the
      course row is deleted. This is the administrator's explicit decision.
    * Timetable history exists -> ``HistoricalRecordError``. The generated
      timetable is not silently destroyed; delete the timetable run first.

    The database enforces the same rule with ``ON DELETE RESTRICT`` on
    ``exam_schedules.course_id``; this check only produces a clearer message.
    """
    schedule_count = _schedule_count(session, course)
    if schedule_count:
        raise HistoricalRecordError(
            f"Course {course.course_code!r} appears in {schedule_count} saved exam "
            "schedule(s). Delete the affected timetable run first."
        )

    session.delete(course)
    session.flush()
