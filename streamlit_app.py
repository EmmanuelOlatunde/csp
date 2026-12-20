"""Streamlit entry point for the University Examination Timetabling System.

Run with::

    streamlit run streamlit_app.py

The pages talk only to ``timetabling.services``. SQL lives in the service
layer and the database file is the single source of truth.
"""

from __future__ import annotations

import streamlit as st

from timetabling.ui.common import page_header
from timetabling.ui.db import database_is_ready
from timetabling.ui.pages import (
    calendar,
    courses,
    dashboard,
    halls,
    invigilator_availability,
    invigilators,
    power_availability,
    registrations,
    students,
    timetables,
)

st.set_page_config(
    page_title="Examination Timetabling",
    layout="wide",
)

PAGES = {
    "Dashboard": dashboard.render,
    "Students": students.render,
    "Courses": courses.render,
    "Course Registrations": registrations.render,
    "Examination Halls": halls.render,
    "Examination Calendar": calendar.render,
    "Invigilators": invigilators.render,
    "Invigilator Availability": invigilator_availability.render,
    "Power Availability": power_availability.render,
    "Timetables": timetables.render,
}


def main() -> None:
    st.sidebar.title("Timetabling")
    st.sidebar.caption("University examination data management")
    choice = st.sidebar.radio("Navigation", list(PAGES), key="nav_page")
    st.sidebar.divider()
    st.sidebar.caption("All figures are read live from the SQLite database.")

    if not database_is_ready():
        page_header("Database not initialised", "Create and seed the database, then reload.")
        st.code(
            "python scripts/init_db.py\npython scripts/seed.py",
            language="bash",
        )
        st.stop()

    PAGES[choice]()


main()
