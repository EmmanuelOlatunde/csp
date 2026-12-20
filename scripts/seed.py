#!/usr/bin/env python3
"""Insert the synthetic dataset, then print the resulting database counts.

Usage:
    python scripts/seed.py
    python scripts/seed.py --start-date 2026-01-05 --days 17
    python scripts/seed.py --periods-per-day 4

Running it twice is safe: existing rows are skipped, not duplicated.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timetabling.config import get_settings
from timetabling.db import open_database, session_scope
from timetabling.report import format_enrollment_table, format_overview
from timetabling.seed import SEED_EXAM_DAY_COUNT, seed_database
from timetabling.services import statistics


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed the timetabling database.")
    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=None,
        help="first examination date, YYYY-MM-DD (default: next Monday)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=SEED_EXAM_DAY_COUNT,
        help=f"number of examination days to create (default: {SEED_EXAM_DAY_COUNT})",
    )
    parser.add_argument(
        "--periods-per-day",
        type=int,
        default=None,
        help="periods per examination day (default: from settings, normally 3)",
    )
    parser.add_argument(
        "--include-weekends",
        action="store_true",
        help="also use Saturday and Sunday as examination days",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = get_settings()
    _engine, session_factory = open_database(settings)

    with session_scope(session_factory) as session:
        report = seed_database(
            session,
            start_date=args.start_date,
            exam_day_count=args.days,
            periods_per_day=args.periods_per_day,
            include_weekends=args.include_weekends,
            settings=settings,
        )
        overview = statistics.get_overview(session)
        per_course = statistics.enrollment_counts(session)
        schedulable = statistics.schedulable_courses(session)

    print("Seed run")
    print(f"  students created / skipped : {report.students_created} / {report.students_skipped}")
    print(f"  courses  created / skipped : {report.courses_created} / {report.courses_skipped}")
    print(f"  halls    created / skipped : {report.halls_created} / {report.halls_skipped}")
    print(
        f"  exam days created / skipped: {report.exam_days_created} / "
        f"{report.exam_days_skipped} (+{report.exam_periods_created} periods)"
    )
    print(
        f"  faculties created / skipped: {report.faculties_created} / "
        f"{report.faculties_skipped}"
    )
    print(
        f"  departments created / skipped: {report.departments_created} / "
        f"{report.departments_skipped}"
    )
    print(
        f"  invigilators created / skipped: {report.invigilators_created} / "
        f"{report.invigilators_skipped}"
    )
    print(
        f"  availability created / skipped: "
        f"{report.invigilator_availability_created} / "
        f"{report.invigilator_availability_skipped}"
    )
    print(
        f"  power overrides created / skipped: {report.power_overrides_created} / "
        f"{report.power_overrides_skipped}"
    )
    print(
        f"  enrolments created / skipped: {report.enrolments_created} / "
        f"{report.enrolments_skipped}"
    )

    print("\nDatabase counts (read live from the database)")
    print(format_overview(overview))

    print("\nRegistered students per course")
    print(format_enrollment_table(per_course))

    print(
        f"\nCourses passed to the future CSP engine: {len(schedulable)} "
        f"of {overview.total_courses} (courses with at least one student)"
    )


if __name__ == "__main__":
    main()
