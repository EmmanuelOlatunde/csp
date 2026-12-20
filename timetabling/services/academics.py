"""Faculties and departments.

Departments are explicit data used by future soft constraints (for example,
spreading examinations across departments). They are never inferred from a
course code; an administrator or the seed explicitly assigns each course.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..domain import DuplicateRecordError
from ..models import Department, Faculty


def create_faculty(session: Session, name: str) -> Faculty:
    name = name.strip()
    if not name:
        raise ValueError("Faculty name cannot be empty.")
    if session.scalar(select(Faculty).where(Faculty.name == name)) is not None:
        raise DuplicateRecordError(f"Faculty {name!r} already exists.")

    faculty = Faculty(name=name)
    session.add(faculty)
    session.flush()
    return faculty


def find_faculty(session: Session, name: str) -> Faculty | None:
    return session.scalar(select(Faculty).where(Faculty.name == name.strip()))


def list_faculties(session: Session) -> list[Faculty]:
    return list(session.scalars(select(Faculty).order_by(Faculty.name)))


def create_department(session: Session, faculty: Faculty, name: str) -> Department:
    name = name.strip()
    if not name:
        raise ValueError("Department name cannot be empty.")
    duplicate = session.scalar(
        select(Department).where(
            Department.faculty_id == faculty.id,
            Department.name == name,
        )
    )
    if duplicate is not None:
        raise DuplicateRecordError(
            f"Department {name!r} already exists in {faculty.name!r}."
        )

    department = Department(faculty=faculty, name=name)
    session.add(department)
    session.flush()
    return department


def find_department(session: Session, faculty: Faculty, name: str) -> Department | None:
    return session.scalar(
        select(Department).where(
            Department.faculty_id == faculty.id,
            Department.name == name.strip(),
        )
    )


def list_departments(session: Session) -> list[Department]:
    """All departments with their faculty pre-loaded, ordered for display."""
    statement = (
        select(Department)
        .options(selectinload(Department.faculty))
        .order_by(Department.name)
    )
    departments = list(session.scalars(statement))
    return sorted(departments, key=lambda dept: (dept.faculty.name, dept.name))
