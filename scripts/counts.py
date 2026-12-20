#!/usr/bin/env python3
"""Print the current database counts and per-course enrolment.

Usage:
    python scripts/counts.py

Useful for verifying that additions and deletions are reflected immediately.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timetabling.db import open_database, session_scope
from timetabling.report import format_enrollment_table, format_overview
from timetabling.services import statistics


def main() -> None:
    _engine, session_factory = open_database()

    with session_scope(session_factory) as session:
        overview = statistics.get_overview(session)
        per_course = statistics.enrollment_counts(session)
        empty = statistics.courses_without_enrollments(session)
        schedulable = statistics.schedulable_courses(session)

    print("Database counts")
    print(format_overview(overview))
    print("\nRegistered students per course")
    print(format_enrollment_table(per_course))
    print(
        f"\nEmpty courses kept in the database: "
        f"{', '.join(course.course_code for course in empty) or '(none)'}"
    )
    print(f"Courses eligible for scheduling: {len(schedulable)}")


if __name__ == "__main__":
    main()
