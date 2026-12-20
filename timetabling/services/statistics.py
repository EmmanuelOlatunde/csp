"""Query functions used by the scripts, the tests and the future CSP engine.

Every count is a SQL aggregate computed at call time. Nothing is cached in a
Python variable or stored as a "total" column, so adding or deleting a row is
immediately visible. The database is the single source of truth.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    Course,
    ExamDay,
    ExamPeriod,
    ExamSchedule,
    Hall,
    Student,
    StudentCourse,
)


@dataclass(frozen=True)
class CourseEnrollment:
    """One row of the "students per course" report."""

    course: Course
    student_count: int


@dataclass(frozen=True)
class StudentRegistration:
    """One row of the "courses per student" report."""

    student: Student
    course_count: int


@dataclass(frozen=True)
class DatabaseOverview:
    """All headline counts, read from the database in one go."""

    total_students: int
    total_courses: int
    courses_with_enrollments: int
    courses_without_enrollments: int
    total_halls: int
    total_exam_days: int
    total_exam_periods: int
    total_enrollments: int


def count_students(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Student)) or 0


def count_courses(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Course)) or 0


def count_halls(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Hall)) or 0


def count_exam_days(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ExamDay)) or 0


def count_exam_periods(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ExamPeriod)) or 0


def count_enrollments(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(StudentCourse)) or 0


def count_courses_with_enrollments(session: Session) -> int:
    """Courses that appear at least once in student_courses."""
    return session.scalar(select(func.count(func.distinct(StudentCourse.course_id)))) or 0


def count_courses_without_enrollments(session: Session) -> int:
    """Courses nobody registered for.

    Uses ``NOT EXISTS`` in SQL, so it stays correct even if a course is
    created and read in the same transaction.
    """
    statement = select(func.count()).select_from(Course).where(~Course.enrollments.any())
    return session.scalar(statement) or 0


def enrollment_counts(session: Session) -> list[CourseEnrollment]:
    """Number of registered students for every course, including zero."""
    statement = (
        select(Course, func.count(StudentCourse.id).label("student_count"))
        .outerjoin(StudentCourse, StudentCourse.course_id == Course.id)
        .group_by(Course.id)
        .order_by(Course.course_code)
    )
    return [
        CourseEnrollment(course=course, student_count=student_count)
        for course, student_count in session.execute(statement).all()
    ]


def enrollment_count_for_course(session: Session, course: Course) -> int:
    statement = (
        select(func.count()).select_from(StudentCourse).where(StudentCourse.course_id == course.id)
    )
    return session.scalar(statement) or 0


def registration_counts(session: Session) -> list[StudentRegistration]:
    """Number of registered courses for every student, including zero."""
    statement = (
        select(Student, func.count(StudentCourse.id).label("course_count"))
        .outerjoin(StudentCourse, StudentCourse.student_id == Student.id)
        .group_by(Student.id)
        .order_by(Student.student_id)
    )
    return [
        StudentRegistration(student=student, course_count=course_count)
        for student, course_count in session.execute(statement).all()
    ]


def registration_count_for_student(session: Session, student: Student) -> int:
    statement = (
        select(func.count())
        .select_from(StudentCourse)
        .where(StudentCourse.student_id == student.id)
    )
    return session.scalar(statement) or 0


def schedule_count_for_course(session: Session, course: Course) -> int:
    """How many saved exam schedules reference this course."""
    return (
        session.scalar(
            select(func.count()).select_from(ExamSchedule).where(ExamSchedule.course_id == course.id)
        )
        or 0
    )


def schedule_count_for_hall(session: Session, hall: Hall) -> int:
    """How many saved exam schedules reference this hall."""
    return (
        session.scalar(
            select(func.count()).select_from(ExamSchedule).where(ExamSchedule.hall_id == hall.id)
        )
        or 0
    )


def schedule_count_for_period(session: Session, period: ExamPeriod) -> int:
    """How many saved exam schedules reference this period."""
    return (
        session.scalar(
            select(func.count())
            .select_from(ExamSchedule)
            .where(ExamSchedule.exam_period_id == period.id)
        )
        or 0
    )


def courses_without_enrollments(session: Session) -> list[Course]:
    """Empty courses, kept in the database until an administrator deletes them."""
    statement = select(Course).where(~Course.enrollments.any()).order_by(Course.course_code)
    return list(session.scalars(statement))


def schedulable_courses(session: Session) -> list[Course]:
    """The course inclusion rule: only courses with at least one student.

    This is the list that must be handed to the future CSP engine. Empty
    courses are excluded here but are *not* deleted.
    """
    statement = select(Course).where(Course.enrollments.any()).order_by(Course.course_code)
    return list(session.scalars(statement))


def get_overview(session: Session) -> DatabaseOverview:
    """One call that returns every headline number."""
    return DatabaseOverview(
        total_students=count_students(session),
        total_courses=count_courses(session),
        courses_with_enrollments=count_courses_with_enrollments(session),
        courses_without_enrollments=count_courses_without_enrollments(session),
        total_halls=count_halls(session),
        total_exam_days=count_exam_days(session),
        total_exam_periods=count_exam_periods(session),
        total_enrollments=count_enrollments(session),
    )
