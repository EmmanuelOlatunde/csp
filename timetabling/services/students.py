"""Student operations.

The functions never commit. The caller owns the transaction (see
``timetabling.db.session_scope``), so a script or test can group several
changes into one atomic unit.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain import DuplicateEnrollmentError, DuplicateRecordError, RegistrationNotFoundError
from ..models import Course, Student, StudentCourse


def create_student(session: Session, student_id: str) -> Student:
    """Create a student, rejecting a duplicate business identifier."""
    student_id = student_id.strip()
    if not student_id:
        raise ValueError("student_id cannot be empty.")

    if session.scalar(select(Student).where(Student.student_id == student_id)) is not None:
        raise DuplicateRecordError(f"Student {student_id!r} already exists.")

    student = Student(student_id=student_id)
    session.add(student)
    session.flush()  # assigns the primary key without ending the transaction
    return student


def find_student(session: Session, student_id: str) -> Student | None:
    return session.scalar(select(Student).where(Student.student_id == student_id))


def list_students(session: Session) -> list[Student]:
    return list(session.scalars(select(Student).order_by(Student.student_id)))


def search_students(session: Session, query: str) -> list[Student]:
    """Case-insensitive partial match on the student ID; empty query lists all."""
    term = query.strip()
    statement = select(Student).order_by(Student.student_id)
    if term:
        statement = statement.where(Student.student_id.ilike(f"%{term}%"))
    return list(session.scalars(statement))


def update_student(session: Session, student: Student, student_id: str) -> Student:
    """Rename a student's business identifier.

    The surrogate ``id`` never changes, so registrations and any timetable
    history that references this student stay attached.
    """
    new_id = student_id.strip()
    if not new_id:
        raise ValueError("student_id cannot be empty.")

    if new_id != student.student_id:
        duplicate = session.scalar(select(Student).where(Student.student_id == new_id))
        if duplicate is not None and duplicate.id != student.id:
            raise DuplicateRecordError(f"Student {new_id!r} already exists.")
        student.student_id = new_id

    session.flush()
    return student


def enroll_student(session: Session, student: Student, course: Course) -> StudentCourse:
    """Register a student for a course.

    Two layers protect this rule:
    * this friendly check, which gives a readable error, and
    * ``uq_student_courses_student_id_course_id`` in SQLite, which still holds
      if two processes race each other.
    """
    already_enrolled = session.scalar(
        select(StudentCourse).where(
            StudentCourse.student_id == student.id,
            StudentCourse.course_id == course.id,
        )
    )
    if already_enrolled is not None:
        raise DuplicateEnrollmentError(
            f"Student {student.student_id!r} is already registered for {course.course_code!r}."
        )

    enrollment = StudentCourse(student=student, course=course)
    session.add(enrollment)
    session.flush()
    return enrollment


def courses_for_student(session: Session, student: Student) -> list[Course]:
    """The student's registered courses, ordered by code."""
    statement = (
        select(Course)
        .join(StudentCourse, StudentCourse.course_id == Course.id)
        .where(StudentCourse.student_id == student.id)
        .order_by(Course.course_code)
    )
    return list(session.scalars(statement))


def unenroll_student(session: Session, student: Student, course: Course) -> None:
    """Remove one registration. The student and the course are kept."""
    enrollment = session.scalar(
        select(StudentCourse).where(
            StudentCourse.student_id == student.id,
            StudentCourse.course_id == course.id,
        )
    )
    if enrollment is None:
        raise RegistrationNotFoundError(
            f"Student {student.student_id!r} is not registered for {course.course_code!r}."
        )

    session.delete(enrollment)
    session.flush()


def delete_student(session: Session, student: Student) -> None:
    """Delete a student and their registrations, keeping the courses intact.

    The registrations disappear through ``ON DELETE CASCADE`` on
    ``student_courses.student_id`` (and through the ORM cascade, so it also
    works if foreign-key enforcement is ever disabled).
    """
    session.delete(student)
    session.flush()
