"""Small formatting helpers for the command-line scripts.

Presentation only: no database access, no business rules. Keeping it separate
means the services stay focused on data and the scripts stay short.
"""

from __future__ import annotations

from .services.statistics import CourseEnrollment, DatabaseOverview


def format_overview(overview: DatabaseOverview) -> str:
    rows = [
        ("Students", overview.total_students),
        ("Courses", overview.total_courses),
        ("  courses with registered students", overview.courses_with_enrollments),
        ("  courses without registered students", overview.courses_without_enrollments),
        ("Halls", overview.total_halls),
        ("Examination days", overview.total_exam_days),
        ("Examination periods", overview.total_exam_periods),
        ("Student-course registrations", overview.total_enrollments),
    ]
    width = max(len(label) for label, _ in rows)
    return "\n".join(f"  {label:<{width}}  {value:>6}" for label, value in rows)


def format_enrollment_table(rows: list[CourseEnrollment]) -> str:
    if not rows:
        return "  (no courses)"

    code_width = max(len("CODE"), max(len(row.course.course_code) for row in rows))
    lines = [f"  {'CODE':<{code_width}}  {'STUDENTS':>8}  MIDDLE  TITLE"]
    for row in rows:
        lines.append(
            f"  {row.course.course_code:<{code_width}}  {row.student_count:>8}  "
            f"{row.course.middle_digit:^6}  {row.course.course_title}"
        )
    return "\n".join(lines)
