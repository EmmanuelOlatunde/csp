"""Streamlit user interface for the timetabling system.

Layout:

    ui/db.py        cached engine/session handling for Streamlit
    ui/common.py    messages, error translation, confirmation helper
    ui/pages/       one module per sidebar page

Pages never contain SQL or business rules. They call the existing functions
in ``timetabling.services`` and let the database stay the source of truth.
"""
