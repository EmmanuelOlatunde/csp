"""ORM models: one class per database table.

Design notes
------------
* SQLAlchemy 2.0 declarative style (``Mapped[...]`` + ``mapped_column``), so a
  Python type hint describes both the Python value and the SQL column type.
* Every foreign key declares an ``ondelete`` policy. SQLite only honours it
  because ``timetabling/db.py`` enables ``PRAGMA foreign_keys=ON``.
* Three "history" foreign keys use ``RESTRICT``:
  ``exam_schedules.course_id``, ``exam_schedules.hall_id`` and
  ``exam_schedules.exam_period_id``. A timetable that was already generated
  must not lose rows because an administrator deleted a course, a hall or an
  examination day. The service layer turns that database rule into a friendly
  error message; the database stays the final safety net.
* Constraints are the single source of truth for the rules they encode:
  a duplicate registration or an invalid course code cannot exist in the
  database even if some future code path forgets to check.
"""

from __future__ import annotations

from datetime import date, datetime, time
from enum import Enum as PyEnum

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class TimetableStatus(PyEnum):
    """Lifecycle of one timetable generation attempt."""

    PENDING = "pending"
    SUCCESSFUL = "successful"
    FAILED = "failed"


class PowerStatus(PyEnum):
    """Electricity condition of a hall, or of a hall in a specific period."""

    RELIABLE = "reliable"
    UNRELIABLE = "unreliable"
    BACKUP = "backup"
    NONE = "none"


class PowerRequirement(PyEnum):
    """How much electricity a course's examination needs."""

    NONE = "none"
    ANY_POWER = "any_power"
    RELIABLE_POWER = "reliable_power"


def _enum_column(enum_cls, name: str):
    """Shared storage for small value enums: VARCHAR plus a CHECK constraint."""
    return Enum(
        enum_cls,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda cls: [member.value for member in cls],
        name=name,
    )


# ---------------------------------------------------------------------------
# Faculties and departments
# ---------------------------------------------------------------------------
class Faculty(Base):
    """An academic faculty that owns departments."""

    __tablename__ = "faculties"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    departments: Mapped[list["Department"]] = relationship(
        back_populates="faculty",
        passive_deletes=True,
        order_by="Department.name",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Faculty {self.name}>"


class Department(Base):
    """A department inside a faculty. Courses are assigned explicitly."""

    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    faculty_id: Mapped[int] = mapped_column(
        ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    faculty: Mapped["Faculty"] = relationship(back_populates="departments")
    courses: Mapped[list["Course"]] = relationship(
        back_populates="department",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("faculty_id", "name"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Department {self.name}>"


# ---------------------------------------------------------------------------
# People and courses
# ---------------------------------------------------------------------------
class Student(Base):
    """A candidate who sits examinations. Synthetic data only - no real people."""

    __tablename__ = "students"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The business identifier shown to users, e.g. "STU0042". Unique at DB level.
    student_id: Mapped[str] = mapped_column(String(20), nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    # Deleting a student removes their registrations (see StudentCourse) but
    # never the courses themselves: this cascade stops at the join table.
    enrollments: Mapped[list["StudentCourse"]] = relationship(
        back_populates="student",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return f"<Student {self.student_id}>"


class Course(Base):
    """A course that may be examined."""

    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_code: Mapped[str] = mapped_column(String(10), nullable=False, unique=True, index=True)
    course_title: Mapped[str] = mapped_column(String(200), nullable=False)
    # Middle digit of the numeric part of the code: CSC312 -> 1, CSC302 -> 0.
    # Computed in timetabling/domain.py; never typed in by a user.
    middle_digit: Mapped[int] = mapped_column(Integer, nullable=False)
    # Departments are assigned explicitly by an administrator; they are never
    # derived from the course code.
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    power_requirement: Mapped[PowerRequirement] = mapped_column(
        _enum_column(PowerRequirement, "power_requirement"),
        nullable=False,
        default=PowerRequirement.NONE,
        server_default=PowerRequirement.NONE.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    department: Mapped["Department | None"] = relationship(back_populates="courses")
    enrollments: Mapped[list["StudentCourse"]] = relationship(
        back_populates="course",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # passive_deletes=True: let the database RESTRICT rule decide. Without it
    # SQLAlchemy would try to set course_id = NULL and produce a confusing error.
    exam_schedules: Mapped[list["ExamSchedule"]] = relationship(
        back_populates="course",
        passive_deletes=True,
    )

    __table_args__ = (
        # The only middle digits the scheduling rules know about are 0 and 1.
        CheckConstraint("middle_digit IN (0, 1)", name="middle_digit_allowed"),
        # Mirrors the Python validator in timetabling/domain.py: three uppercase
        # letters followed by three digits. GLOB is a SQLite feature; replace
        # with a regex check if this project ever moves to PostgreSQL.
        CheckConstraint(
            "course_code GLOB '[A-Z][A-Z][A-Z][0-9][0-9][0-9]'",
            name="course_code_format",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Course {self.course_code}>"


class StudentCourse(Base):
    """Registration of one student in one course (the many-to-many join table).

    Modelled as a class instead of a plain association table because it has
    its own column (``registered_at``) and its own uniqueness rule.
    """

    __tablename__ = "student_courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    student: Mapped["Student"] = relationship(back_populates="enrollments")
    course: Mapped["Course"] = relationship(back_populates="enrollments")

    __table_args__ = (
        # A student cannot register twice for the same course.
        UniqueConstraint("student_id", "course_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<StudentCourse student={self.student_id} course={self.course_id}>"


# ---------------------------------------------------------------------------
# Physical resources
# ---------------------------------------------------------------------------
class Hall(Base):
    """An examination hall with a fixed seat capacity."""

    __tablename__ = "halls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hall_name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    default_power_status: Mapped[PowerStatus] = mapped_column(
        _enum_column(PowerStatus, "power_status"),
        nullable=False,
        default=PowerStatus.UNRELIABLE,
        server_default=PowerStatus.UNRELIABLE.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    exam_schedules: Mapped[list["ExamSchedule"]] = relationship(
        back_populates="hall",
        passive_deletes=True,
    )
    power_availability: Mapped[list["HallPowerAvailability"]] = relationship(
        back_populates="hall",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (CheckConstraint("capacity > 0", name="capacity_positive"),)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Hall {self.hall_name} capacity={self.capacity}>"


class HallPowerAvailability(Base):
    """A period-specific power override for one hall.

    When no row exists for a hall/period pair, the hall's
    ``default_power_status`` applies.
    """

    __tablename__ = "hall_power_availability"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hall_id: Mapped[int] = mapped_column(
        ForeignKey("halls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exam_period_id: Mapped[int] = mapped_column(
        ForeignKey("exam_periods.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[PowerStatus] = mapped_column(
        _enum_column(PowerStatus, "power_status"), nullable=False
    )

    hall: Mapped["Hall"] = relationship(back_populates="power_availability")
    exam_period: Mapped["ExamPeriod"] = relationship(back_populates="power_availability")

    __table_args__ = (
        UniqueConstraint("hall_id", "exam_period_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<HallPowerAvailability hall={self.hall_id} "
            f"period={self.exam_period_id} {self.status.value}>"
        )


# ---------------------------------------------------------------------------
# Invigilators
# ---------------------------------------------------------------------------
class Invigilator(Base):
    """A staff member who may supervise examinations."""

    __tablename__ = "invigilators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    staff_id: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    availability: Mapped[list["InvigilatorAvailability"]] = relationship(
        back_populates="invigilator",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    assignments: Mapped[list["ExamInvigilator"]] = relationship(
        back_populates="invigilator",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Invigilator {self.staff_id} {self.full_name!r}>"


class InvigilatorAvailability(Base):
    """Explicit availability: an existing row means the invigilator is available.

    No row for an (invigilator, period) pair means unavailable.
    """

    __tablename__ = "invigilator_availability"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invigilator_id: Mapped[int] = mapped_column(
        ForeignKey("invigilators.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exam_period_id: Mapped[int] = mapped_column(
        ForeignKey("exam_periods.id", ondelete="CASCADE"), nullable=False, index=True
    )

    invigilator: Mapped["Invigilator"] = relationship(back_populates="availability")
    exam_period: Mapped["ExamPeriod"] = relationship(back_populates="invigilator_availability")

    __table_args__ = (
        UniqueConstraint("invigilator_id", "exam_period_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<InvigilatorAvailability invigilator={self.invigilator_id} "
            f"period={self.exam_period_id}>"
        )


# ---------------------------------------------------------------------------
# Examination calendar
# ---------------------------------------------------------------------------
class ExamDay(Base):
    """One calendar day on which examinations may be held."""

    __tablename__ = "exam_days"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exam_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    # Deleting a day deletes its periods - but only if no period is already
    # used by a timetable (see the RESTRICT policy on ExamSchedule).
    periods: Mapped[list["ExamPeriod"]] = relationship(
        back_populates="exam_day",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ExamPeriod.period_number",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ExamDay {self.exam_date}>"


class ExamPeriod(Base):
    """One time slot inside an examination day (e.g. 09:00-11:00).

    The number of periods per day is data, not a schema rule: the initial seed
    creates three, but an administrator may configure four or two later.
    """

    __tablename__ = "exam_periods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exam_day_id: Mapped[int] = mapped_column(
        ForeignKey("exam_days.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period_number: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)

    exam_day: Mapped["ExamDay"] = relationship(back_populates="periods")
    exam_schedules: Mapped[list["ExamSchedule"]] = relationship(
        back_populates="exam_period",
        passive_deletes=True,
    )
    invigilator_availability: Mapped[list["InvigilatorAvailability"]] = relationship(
        back_populates="exam_period",
        passive_deletes=True,
    )
    power_availability: Mapped[list["HallPowerAvailability"]] = relationship(
        back_populates="exam_period",
        passive_deletes=True,
    )

    __table_args__ = (
        # No two periods may share a number on the same day.
        UniqueConstraint("exam_day_id", "period_number"),
        CheckConstraint("end_time > start_time", name="end_after_start"),
        CheckConstraint("period_number > 0", name="period_number_positive"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<ExamPeriod day={self.exam_day_id} "
            f"#{self.period_number} {self.start_time}-{self.end_time}>"
        )


# ---------------------------------------------------------------------------
# Timetable output
# ---------------------------------------------------------------------------
class TimetableRun(Base):
    """One attempt at generating a timetable.

    Keeping runs separate means a failed or experimental generation never
    overwrites a successful timetable, and history stays auditable.
    """

    __tablename__ = "timetable_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[TimetableStatus] = mapped_column(
        # native_enum=False stores a VARCHAR plus a CHECK constraint, which is
        # exactly what SQLite needs. values_callable stores "pending", not
        # "PENDING", so the database matches the documented status names.
        Enum(
            TimetableStatus,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
            name="timetable_status",
        ),
        nullable=False,
        default=TimetableStatus.PENDING,
        server_default=TimetableStatus.PENDING.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    schedules: Mapped[list["ExamSchedule"]] = relationship(
        back_populates="timetable_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TimetableRun {self.id} {self.name!r} {self.status.value}>"


class ExamSchedule(Base):
    """One decision: course X is examined in period P in hall H for run R.

    This table is the output of the future CSP engine. It is not the engine:
    nothing here decides *which* combination is valid.
    """

    __tablename__ = "exam_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timetable_run_id: Mapped[int] = mapped_column(
        ForeignKey("timetable_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # RESTRICT: an existing timetable protects the course, hall and period it
    # references from deletion.
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    exam_period_id: Mapped[int] = mapped_column(
        ForeignKey("exam_periods.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    hall_id: Mapped[int] = mapped_column(
        ForeignKey("halls.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    timetable_run: Mapped["TimetableRun"] = relationship(back_populates="schedules")
    course: Mapped["Course"] = relationship(back_populates="exam_schedules")
    exam_period: Mapped["ExamPeriod"] = relationship(back_populates="exam_schedules")
    hall: Mapped["Hall"] = relationship(back_populates="exam_schedules")
    invigilator_assignments: Mapped[list["ExamInvigilator"]] = relationship(
        back_populates="exam_schedule",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        # A course appears at most once in a given run.
        UniqueConstraint("timetable_run_id", "course_id"),
        # A hall hosts at most one examination per period per run.
        UniqueConstraint("timetable_run_id", "hall_id", "exam_period_id"),
        # Parent key for the assignment table's composite foreign key, so an
        # assignment cannot disagree with its schedule's run or period.
        UniqueConstraint("id", "timetable_run_id", "exam_period_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<ExamSchedule run={self.timetable_run_id} course={self.course_id} "
            f"period={self.exam_period_id} hall={self.hall_id}>"
        )


class ExamInvigilator(Base):
    """Assigns one invigilator to one examination in a timetable run.

    Several rows may point at the same ``exam_schedule_id`` (multiple
    invigilators per examination). The unique constraints reject duplicate
    assignment and simultaneous supervision of two exams in the same run.
    """

    __tablename__ = "exam_invigilators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exam_schedule_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    invigilator_id: Mapped[int] = mapped_column(
        ForeignKey("invigilators.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    timetable_run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    exam_period_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)

    exam_schedule: Mapped["ExamSchedule"] = relationship(
        back_populates="invigilator_assignments"
    )
    invigilator: Mapped["Invigilator"] = relationship(back_populates="assignments")

    __table_args__ = (
        ForeignKeyConstraint(
            ["exam_schedule_id", "timetable_run_id", "exam_period_id"],
            [
                "exam_schedules.id",
                "exam_schedules.timetable_run_id",
                "exam_schedules.exam_period_id",
            ],
            ondelete="CASCADE",
        ),
        # Same invigilator cannot be listed twice for one examination.
        UniqueConstraint("exam_schedule_id", "invigilator_id"),
        # Same invigilator cannot supervise two examinations in one period of
        # the same timetable run.
        UniqueConstraint("timetable_run_id", "invigilator_id", "exam_period_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<ExamInvigilator schedule={self.exam_schedule_id} "
            f"invigilator={self.invigilator_id}>"
        )
