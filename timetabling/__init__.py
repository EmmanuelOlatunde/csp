"""University Examination and Lecture Hall Timetabling System.

This package currently contains the data foundation only:

    config.py   configuration (database URL, period defaults)
    db.py       engine, session factory, declarative Base
    models.py   the eight database tables
    domain.py   pure business rules (course code validation, errors)
    services/   queries and safe mutations
    seed.py     deterministic synthetic dataset
    report.py   human-readable summaries for the scripts

The CSP solver and the user interface are deliberately not implemented yet.
"""

__version__ = "0.1.0"
