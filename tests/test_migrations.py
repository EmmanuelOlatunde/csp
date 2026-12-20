"""The Alembic migration must create the same schema as the ORM models."""

from __future__ import annotations

from datetime import date

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from timetabling.config import PROJECT_ROOT
from timetabling.db import build_engine, build_session_factory
from timetabling.seed import seed_database
from timetabling.services import statistics

EXPECTED_TABLES = {
    "students",
    "courses",
    "student_courses",
    "halls",
    "exam_days",
    "exam_periods",
    "timetable_runs",
    "exam_schedules",
    "faculties",
    "departments",
    "invigilators",
    "invigilator_availability",
    "hall_power_availability",
    "exam_invigilators",
}


def _alembic_config(database_url: str) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.attributes["sqlalchemy_url"] = database_url
    return config


def test_alembic_upgrade_creates_the_full_schema_and_seed_works(tmp_path):
    database_url = f"sqlite+pysqlite:///{tmp_path / 'migrated.db'}"
    config = _alembic_config(database_url)

    command.upgrade(config, "head")

    engine = build_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES <= tables
        assert "alembic_version" in tables

        # Models and migration agree: Alembic reports no pending schema diff.
        command.check(config)

        factory = build_session_factory(engine)
        with factory() as session:
            seed_database(session, start_date=date(2026, 1, 5))
            session.commit()
            assert statistics.count_students(session) == 100
            assert statistics.count_courses(session) == 20
            assert statistics.count_halls(session) == 5
            assert statistics.count_exam_days(session) == 17
            assert statistics.count_exam_periods(session) == 51
    finally:
        engine.dispose()


def test_upgrade_from_seeded_0001_preserves_rows_and_backfills_defaults(tmp_path):
    """Rebuilding courses/exam_schedules must not cascade-delete saved data."""
    database_url = f"sqlite+pysqlite:///{tmp_path / 'upgrade.db'}"
    config = _alembic_config(database_url)

    command.upgrade(config, "0001_initial_schema")

    engine = build_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO students (id, student_id) VALUES "
                    "(1, 'STU0001'), (2, 'STU0002')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO courses (id, course_code, course_title, middle_digit) "
                    "VALUES (1, 'CSC301', 'Data Structures', 1), "
                    "(2, 'CSC302', 'Architecture', 0)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO halls (id, hall_name, capacity) VALUES "
                    "(1, 'Main Auditorium', 400)"
                )
            )
            connection.execute(
                text("INSERT INTO exam_days (id, exam_date) VALUES (1, '2026-01-05')")
            )
            connection.execute(
                text(
                    "INSERT INTO exam_periods (id, exam_day_id, period_number, start_time, end_time) "
                    "VALUES (1, 1, 1, '09:00:00', '11:00:00'), "
                    "(2, 1, 2, '12:00:00', '14:00:00')"
                )
            )
            connection.execute(
                text("INSERT INTO timetable_runs (id, name) VALUES (1, 'Legacy run')")
            )
            connection.execute(
                text(
                    "INSERT INTO exam_schedules "
                    "(id, timetable_run_id, course_id, exam_period_id, hall_id) VALUES "
                    "(1, 1, 1, 1, 1), (2, 1, 2, 2, 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO student_courses (student_id, course_id) VALUES "
                    "(1, 1), (1, 2), (2, 1)"
                )
            )

        command.upgrade(config, "head")

        with engine.connect() as connection:
            counts = {
                table: connection.execute(
                    text(f"SELECT COUNT(*) FROM {table}")
                ).scalar_one()
                for table in (
                    "students",
                    "courses",
                    "student_courses",
                    "halls",
                    "exam_days",
                    "exam_periods",
                    "timetable_runs",
                    "exam_schedules",
                )
            }
            assert counts == {
                "students": 2,
                "courses": 2,
                "student_courses": 3,
                "halls": 1,
                "exam_days": 1,
                "exam_periods": 2,
                "timetable_runs": 1,
                "exam_schedules": 2,
            }
            assert connection.execute(
                text(
                    "SELECT COUNT(*) FROM courses WHERE department_id IS NULL "
                    "AND power_requirement = 'none'"
                )
            ).scalar_one() == 2
            assert connection.execute(
                text(
                    "SELECT COUNT(*) FROM halls WHERE default_power_status = 'unreliable'"
                )
            ).scalar_one() == 1
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
            assert connection.execute(text("PRAGMA integrity_check")).scalar_one() == "ok"

        command.check(config)
    finally:
        engine.dispose()
