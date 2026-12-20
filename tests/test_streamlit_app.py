"""Smoke tests for the Streamlit pages using Streamlit's AppTest harness.

Each test drives the real page scripts against a private copy of the seeded
database, so no browser is needed and the development database is untouched.
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest
import streamlit as st
from sqlalchemy import select, text
from streamlit.testing.v1 import AppTest

from timetabling.db import build_engine, build_session_factory
from timetabling.models import (
    Course,
    ExamDay,
    ExamPeriod,
    Hall,
    Invigilator,
    PowerRequirement,
    PowerStatus,
)
from timetabling.services import timetable_runs

APP_PATH = Path(__file__).resolve().parent.parent / "streamlit_app.py"


@pytest.fixture()
def ui_database(seeded_template, tmp_path, monkeypatch):
    """A private copy of the seeded database and its path."""
    db_path = tmp_path / "ui.db"
    shutil.copyfile(seeded_template, db_path)
    monkeypatch.setenv("TIMETABLING_DB_PATH", str(db_path))
    st.cache_resource.clear()
    yield db_path
    st.cache_resource.clear()


@pytest.fixture()
def app(ui_database):
    return AppTest.from_file(str(APP_PATH), default_timeout=30).run()


def test_dashboard_renders_live_counts(app):
    assert not app.exception
    assert app.title[0].value == "Dashboard"

    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Students"] == "100"
    assert metrics["Courses"] == "20"
    assert metrics["Courses with registrations"] == "18"
    assert metrics["Courses without registrations"] == "2"
    assert metrics["Student-course registrations"] == "547"
    assert metrics["Examination halls"] == "5"
    assert metrics["Examination days"] == "17"
    assert metrics["Examination periods"] == "51"


def test_every_sidebar_page_renders_without_error(app):
    expected_titles = {
        "Dashboard": "Dashboard",
        "Students": "Students",
        "Courses": "Courses",
        "Course Registrations": "Course Registrations",
        "Examination Halls": "Examination Halls",
        "Examination Calendar": "Examination Calendar",
        "Invigilators": "Invigilators",
        "Invigilator Availability": "Invigilator Availability",
        "Power Availability": "Power Availability",
        "Timetables": "Timetables",
    }
    for page_name, title in expected_titles.items():
        app.sidebar.radio[0].set_value(page_name).run()
        assert not app.exception, f"{page_name} raised {app.exception}"
        assert app.title[0].value == title


def test_courses_page_flags_courses_without_registrations(app):
    app.sidebar.radio[0].set_value("Courses").run()
    assert not app.exception
    table = app.dataframe[0].value
    status_by_code = dict(zip(table["Code"], table["Status"]))
    assert "NO REGISTRATIONS" in status_by_code["CSC318"]
    assert "NO REGISTRATIONS" in status_by_code["EEE314"]
    assert status_by_code["CSC301"] == "Active"


def test_adding_a_student_updates_the_dashboard(app):
    app.sidebar.radio[0].set_value("Students").run()
    assert not app.exception

    app.text_input[0].set_value("STU9001")
    app.button(key="FormSubmitter:add_student-Add student").click().run()
    assert not app.exception
    assert any("STU9001" in message.value for message in app.success)

    app.sidebar.radio[0].set_value("Dashboard").run()
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Students"] == "101"


def test_registering_courses_prevents_duplicates_and_updates_counts(app):
    app.sidebar.radio[0].set_value("Course Registrations").run()
    assert not app.exception

    # The student already has registrations; available courses exclude them.
    registered_table = app.dataframe[0].value
    already_registered = set(registered_table["Code"])
    assert already_registered

    # Registering an empty course (CSC318) succeeds and updates the counts.
    app.multiselect[0].select("CSC318").run()
    app.button(key="register_button").click().run()
    assert not app.exception
    assert any("CSC318" in message.value for message in app.success)

    app.sidebar.radio[0].set_value("Courses").run()
    table = app.dataframe[0].value
    student_counts = dict(zip(table["Code"], table["Registered students"]))
    assert student_counts["CSC318"] == 1


def test_adding_an_exam_day_with_different_period_count(app):
    app.sidebar.radio[0].set_value("Examination Calendar").run()
    assert not app.exception

    app.date_input[0].set_value(date(2026, 3, 2))
    app.number_input[0].set_value(4)  # periods for the new day
    app.button(key="FormSubmitter:add_exam_day-Add examination day").click().run()
    assert not app.exception
    assert any("2026-03-02" in message.value for message in app.success)

    app.sidebar.radio[0].set_value("Dashboard").run()
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Examination days"] == "18"
    assert metrics["Examination periods"] == "55"


def test_deleting_a_student_requires_confirmation(app):
    app.sidebar.radio[0].set_value("Students").run()
    app.selectbox(key="student_manage").set_value("STU0001").run()

    # First click only asks for confirmation.
    app.button(key="request_delete_student").click().run()
    assert not app.exception
    assert any("STU0001" in message.value for message in app.warning)

    app.button(key="confirm_student_delete_cancel").click().run()
    assert not app.exception
    assert not app.warning
    assert app.selectbox(key="student_manage").value == "STU0001"

    app.button(key="request_delete_student").click().run()
    app.button(key="confirm_student_delete_confirm").click().run()
    assert not app.exception
    assert any("STU0001 deleted" in message.value for message in app.success)

    app.sidebar.radio[0].set_value("Dashboard").run()
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Students"] == "99"


def test_history_protection_error_is_shown_on_calendar_page(app, ui_database):
    """Deleting a day used by a saved timetable shows a readable error, not a crash."""
    engine = build_engine(f"sqlite+pysqlite:///{ui_database}")
    factory = build_session_factory(engine)
    with factory() as session:
        course = session.scalar(select(Course).where(Course.course_code == "CSC301"))
        hall = session.scalar(select(Hall).order_by(Hall.hall_name))
        day = session.scalar(select(ExamDay).where(ExamDay.exam_date == date(2026, 1, 5)))
        period = session.scalar(
            select(ExamPeriod).where(
                ExamPeriod.exam_day_id == day.id, ExamPeriod.period_number == 1
            )
        )
        run = timetable_runs.create_timetable_run(session, "ui history run")
        timetable_runs.record_exam_schedule(session, run, course, period, hall)
        session.commit()
    engine.dispose()

    app.sidebar.radio[0].set_value("Examination Calendar").run()
    assert not app.exception
    app.selectbox(key="calendar_manage_day").set_value("2026-01-05").run()

    app.button(key="request_delete_day").click().run()
    assert not app.exception
    assert any("2026-01-05" in message.value for message in app.warning)

    app.button(key="confirm_day_delete_confirm").click().run()
    assert not app.exception
    assert any(
        "Delete the affected timetable run first" in message.value for message in app.error
    )


def _scalar(ui_database, sql: str, **params):
    engine = build_engine(f"sqlite+pysqlite:///{ui_database}")
    try:
        with engine.connect() as connection:
            return connection.execute(text(sql), params).scalar_one()
    finally:
        engine.dispose()


def test_invigilator_page_adds_edits_searches_and_deletes(app, ui_database):
    app.sidebar.radio[0].set_value("Invigilators").run()
    assert not app.exception

    app.text_input(key="add_invigilator_staff_id").set_value("INV900")
    app.text_input(key="add_invigilator_full_name").set_value("Test Invigilator")
    app.button(key="FormSubmitter:add_invigilator-Add invigilator").click().run()
    assert not app.exception
    assert any("INV900 created" in message.value for message in app.success)

    app.text_input(key="invigilator_search").set_value("INV900").run()
    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["Staff ID"]) == ["INV900"]
    assert list(table["Full name"]) == ["Test Invigilator"]

    invigilator_pk = _scalar(
        ui_database,
        "SELECT id FROM invigilators WHERE staff_id = 'INV900'",
    )
    app.text_input(key=f"edit_full_name_{invigilator_pk}").set_value("Renamed Person")
    app.button(
        key=f"FormSubmitter:edit_invigilator_{invigilator_pk}-Save changes"
    ).click().run()
    assert not app.exception
    assert any("INV900 updated" in message.value for message in app.success)
    table = app.dataframe[0].value
    assert list(table["Full name"]) == ["Renamed Person"]

    app.button(key="request_delete_invigilator").click().run()
    assert not app.exception
    assert any("INV900" in message.value for message in app.warning)
    app.button(key="confirm_invigilator_delete_cancel").click().run()
    assert not app.warning
    app.button(key="request_delete_invigilator").click().run()
    app.button(key="confirm_invigilator_delete_confirm").click().run()
    assert not app.exception
    assert any("INV900 deleted" in message.value for message in app.success)
    assert _scalar(
        ui_database, "SELECT COUNT(*) FROM invigilators WHERE staff_id = 'INV900'"
    ) == 0


def test_invigilator_availability_page_saves_explicit_periods(app, ui_database):
    app.sidebar.radio[0].set_value("Invigilator Availability").run()
    assert not app.exception

    invigilator_pk = _scalar(
        ui_database, "SELECT id FROM invigilators WHERE staff_id = 'INV001'"
    )
    day_pk = _scalar(
        ui_database, "SELECT id FROM exam_days WHERE exam_date = '2026-01-05'"
    )
    multiselect_key = f"availability_periods_{invigilator_pk}_{day_pk}"

    app.multiselect(key=multiselect_key).set_value([])
    app.button(key="save_availability").click().run()
    assert not app.exception
    assert any("0 available period(s)" in message.value for message in app.success)

    day_rows = app.dataframe[0].value
    first_day = day_rows[day_rows["Date"] == "2026-01-05"]
    assert set(first_day["Availability"]) == {"Unavailable"}

    app.multiselect(key=multiselect_key).set_value([1, 3])
    app.button(key="save_availability").click().run()
    assert not app.exception
    assert any("2 available period(s)" in message.value for message in app.success)

    day_rows = app.dataframe[0].value
    first_day = day_rows[day_rows["Date"] == "2026-01-05"]
    availability = dict(zip(first_day["Period"], first_day["Availability"]))
    assert availability == {1: "Available", 2: "Unavailable", 3: "Available"}


def test_power_availability_page_sets_default_override_and_clears(app, ui_database):
    app.sidebar.radio[0].set_value("Power Availability").run()
    assert not app.exception

    hall_pk = _scalar(
        ui_database, "SELECT id FROM halls WHERE hall_name = 'Examination Hall 1'"
    )
    day_pk = _scalar(
        ui_database, "SELECT id FROM exam_days WHERE exam_date = '2026-01-05'"
    )
    period_pk = _scalar(
        ui_database,
        "SELECT id FROM exam_periods WHERE exam_day_id = :day_id AND period_number = 2",
        day_id=day_pk,
    )

    app.selectbox(key=f"power_default_{hall_pk}").set_value(PowerStatus.NONE)
    app.button(
        key=f"FormSubmitter:edit_hall_power_{hall_pk}-Save default status"
    ).click().run()
    assert not app.exception
    assert any(
        "default power status set to none" in message.value for message in app.success
    )

    app.selectbox(key=f"power_period_{day_pk}").set_value(2).run()
    app.selectbox(key=f"power_override_status_{hall_pk}_{period_pk}").set_value(
        PowerStatus.RELIABLE
    )
    app.button(key="save_power_override").click().run()
    assert not app.exception
    assert any("power override set to reliable" in message.value for message in app.success)

    table = app.dataframe[0].value
    row = table[
        (table["Date"] == "2026-01-05") & (table["Period"] == 2)
    ].iloc[0]
    assert row["Effective power"] == "reliable"
    assert row["Source"] == "Period override"

    app.button(key="clear_power_override").click().run()
    assert not app.exception
    assert any("Power override cleared" in message.value for message in app.success)
    table = app.dataframe[0].value
    row = table[
        (table["Date"] == "2026-01-05") & (table["Period"] == 2)
    ].iloc[0]
    assert row["Effective power"] == "none"
    assert row["Source"] == "Hall default"


def test_courses_page_edits_department_and_power_requirement(app, ui_database):
    app.sidebar.radio[0].set_value("Courses").run()
    assert not app.exception
    course_pk = _scalar(
        ui_database, "SELECT id FROM courses WHERE course_code = 'CSC301'"
    )

    app.selectbox(key=f"edit_course_department_{course_pk}").set_value(
        "Faculty of Engineering / Electrical and Electronic Engineering"
    )
    app.selectbox(key=f"edit_course_power_{course_pk}").set_value(
        PowerRequirement.RELIABLE_POWER
    )
    app.button(
        key=f"FormSubmitter:edit_course_{course_pk}-Save changes"
    ).click().run()
    assert not app.exception
    assert any("CSC301 updated" in message.value for message in app.success)

    table = app.dataframe[0].value
    row = table[table["Code"] == "CSC301"].iloc[0]
    assert row["Department"] == (
        "Faculty of Engineering / Electrical and Electronic Engineering"
    )
    assert row["Power requirement"] == "Reliable power"


def test_halls_page_adds_hall_with_default_power_status(app):
    app.sidebar.radio[0].set_value("Examination Halls").run()
    assert not app.exception

    app.text_input(key="add_hall_name").set_value("Power Hall")
    app.number_input(key="add_hall_capacity").set_value(75)
    app.selectbox(key="add_hall_power").set_value(PowerStatus.RELIABLE)
    app.button(key="FormSubmitter:add_hall-Add hall").click().run()
    assert not app.exception
    assert any("Power Hall created" in message.value for message in app.success)

    table = app.dataframe[0].value
    row = table[table["Hall"] == "Power Hall"].iloc[0]
    assert row["Capacity"] == 75
    assert row["Default power status"] == "Reliable"


def test_invigilator_page_shows_history_protection_error(app, ui_database):
    engine = build_engine(f"sqlite+pysqlite:///{ui_database}")
    factory = build_session_factory(engine)
    with factory() as session:
        invigilator = session.scalar(
            select(Invigilator).where(Invigilator.staff_id == "INV001")
        )
        course = session.scalar(select(Course).where(Course.course_code == "CSC301"))
        hall = session.scalar(select(Hall).order_by(Hall.hall_name))
        day = session.scalar(select(ExamDay).where(ExamDay.exam_date == date(2026, 1, 5)))
        period = session.scalar(
            select(ExamPeriod).where(
                ExamPeriod.exam_day_id == day.id, ExamPeriod.period_number == 1
            )
        )
        run = timetable_runs.create_timetable_run(session, "ui invigilator history run")
        schedule = timetable_runs.record_exam_schedule(session, run, course, period, hall)
        from timetabling.services import invigilators as invigilator_service

        invigilator_service.assign_invigilator(session, schedule, invigilator)
        session.commit()
    engine.dispose()

    app.sidebar.radio[0].set_value("Invigilators").run()
    assert not app.exception
    app.text_input(key="invigilator_search").set_value("INV001").run()
    app.button(key="request_delete_invigilator").click().run()
    app.button(key="confirm_invigilator_delete_confirm").click().run()
    assert not app.exception
    assert any(
        "Delete the affected timetable run first" in message.value for message in app.error
    )


def _create_saved_run(ui_database, name: str) -> int:
    engine = build_engine(f"sqlite+pysqlite:///{ui_database}")
    factory = build_session_factory(engine)
    try:
        with factory() as session:
            outcome = timetable_runs.generate_timetable(session, name)
            session.commit()
            assert outcome.run is not None
            return outcome.run.id
    finally:
        engine.dispose()


def _create_empty_saved_run(ui_database, name: str) -> int:
    engine = build_engine(f"sqlite+pysqlite:///{ui_database}")
    factory = build_session_factory(engine)
    try:
        with factory() as session:
            run = timetable_runs.create_timetable_run(session, name)
            session.commit()
            return run.id
    finally:
        engine.dispose()


def test_timetables_page_renders_and_handles_no_saved_runs(app):
    assert app.sidebar.radio[0].options[-1] == "Timetables"
    app.sidebar.radio[0].set_value("Timetables").run()

    assert not app.exception
    assert app.title[0].value == "Timetables"
    assert app.text_input(key="timetable_run_name").value == ""
    assert app.radio(key="timetable_method").options == [
        "Backtracking Search",
        "Optimised Search",
    ]
    assert not app.number_input
    assert any("No saved timetable runs" in message.value for message in app.info)


def test_timetables_page_backtracking_generation_saves_and_displays(
    app, ui_database
):
    app.sidebar.radio[0].set_value("Timetables").run()
    app.text_input(key="timetable_run_name").set_value("UI backtracking run")
    app.button(key="generate_timetable_button").click().run()

    assert not app.exception
    assert any(
        "UI backtracking run" in message.value for message in app.success
    )
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Scheduled courses"] == "18"
    assert metrics["Nodes visited"] == "18"
    assert metrics["Backtracks"] == "0"
    assert "Total soft score" not in metrics

    table = app.dataframe[0].value
    assert len(table) == 18
    assert list(table.columns) == [
        "Exam date",
        "Period",
        "Start",
        "End",
        "Course code",
        "Course title",
        "Hall",
        "Invigilator staff ID",
        "Invigilator name",
    ]
    assert "CSC301" in set(table["Course code"])
    assert (table["Invigilator staff ID"] != "-").all()
    assert (table["Invigilator name"] != "-").all()
    assert _scalar(
        ui_database, "SELECT COUNT(*) FROM timetable_runs"
    ) == 1
    assert _scalar(
        ui_database,
        "SELECT status FROM timetable_runs WHERE name = 'UI backtracking run'",
    ) == "successful"


def test_timetables_page_optimised_generation_displays_soft_scores(
    app, ui_database
):
    app.sidebar.radio[0].set_value("Timetables").run()
    app.text_input(key="timetable_run_name").set_value("UI optimised run")
    app.radio(key="timetable_method").set_value("Optimised Search").run()

    assert not app.exception
    budget_input = app.number_input(key="timetable_max_extra_nodes")
    assert budget_input.value == 10_000
    budget_input.set_value(100)
    app.button(key="generate_timetable_button").click().run()

    assert not app.exception
    assert any("UI optimised run" in message.value for message in app.success)
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Scheduled courses"] == "18"
    for label in (
        "Break penalty",
        "Department penalty",
        "Daily penalty",
        "Total soft score",
        "Solutions evaluated",
        "Optimisation limit reached",
    ):
        assert label in metrics
        assert metrics[label] != ""
    assert metrics["Optimisation limit reached"] in {"Yes", "No"}
    assert len(app.dataframe[0].value) == 18
    assert _scalar(
        ui_database,
        "SELECT status FROM timetable_runs WHERE name = 'UI optimised run'",
    ) == "successful"


def test_timetables_page_selects_existing_saved_run_and_handles_empty_run(
    app, ui_database
):
    full_run_id = _create_saved_run(ui_database, "Saved full run")
    empty_run_id = _create_empty_saved_run(ui_database, "Saved empty run")

    app.sidebar.radio[0].set_value("Timetables").run()
    assert not app.exception
    selector = app.selectbox(key="timetable_selected_run")
    assert selector.value == full_run_id
    assert len(app.dataframe[0].value) == 18

    app.selectbox(key="timetable_selected_run").set_value(empty_run_id).run()
    assert not app.exception
    assert app.selectbox(key="timetable_selected_run").value == empty_run_id
    assert any(
        "This timetable run has no saved schedules" in message.value
        for message in app.info
    )
    assert not app.dataframe

    app.selectbox(key="timetable_selected_run").set_value(full_run_id).run()
    assert not app.exception
    table = app.dataframe[0].value
    assert len(table) == 18
    assert (table["Invigilator staff ID"] != "-").all()


def test_timetables_page_failed_generation_shows_error_without_saving(
    app, ui_database
):
    engine = build_engine(f"sqlite+pysqlite:///{ui_database}")
    try:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM invigilator_availability"))
    finally:
        engine.dispose()

    app.sidebar.radio[0].set_value("Timetables").run()
    app.text_input(key="timetable_run_name").set_value("Failed UI run")
    app.button(key="generate_timetable_button").click().run()

    assert not app.exception
    assert any("Generation failed" in message.value for message in app.error)
    assert any("No solution" in message.value for message in app.error)
    metrics = {metric.label: metric.value for metric in app.metric}
    assert "Nodes visited" in metrics
    assert "Backtracks" in metrics
    assert _scalar(
        ui_database, "SELECT COUNT(*) FROM timetable_runs"
    ) == 0
    assert _scalar(
        ui_database, "SELECT COUNT(*) FROM exam_schedules"
    ) == 0
