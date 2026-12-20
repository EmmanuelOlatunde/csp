"""Application configuration.

All configurable values live here so no other module has to know where a
value comes from. Nothing in this file is a permanent limit: the database is
the source of truth for how many students, courses, halls or days exist.

Override with environment variables (no code change needed):

    TIMETABLING_DATABASE_URL   full SQLAlchemy URL, e.g.
                               sqlite+pysqlite:////tmp/demo.db
    TIMETABLING_DB_PATH        path of the SQLite file (used when the URL
                               above is not set)
    TIMETABLING_PERIODS_PER_DAY  default number of periods created for a new
                               examination day
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path

# Project root = the folder that contains this package.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "timetabling.db"


@dataclass(frozen=True)
class Settings:
    """A single, immutable configuration object.

    ``frozen=True`` means a Settings instance cannot be mutated after it is
    created, so no part of the program can quietly change the database URL.
    """

    database_url: str
    default_periods_per_day: int = 3
    first_period_start: time = time(9, 0)
    period_duration_minutes: int = 120
    period_gap_minutes: int = 60


def get_settings() -> Settings:
    """Build Settings from environment variables, falling back to defaults."""
    database_url = os.getenv("TIMETABLING_DATABASE_URL")
    if not database_url:
        db_path = Path(os.getenv("TIMETABLING_DB_PATH", str(DEFAULT_DB_PATH))).expanduser()
        # .resolve() makes a relative path absolute, which SQLite needs for a
        # file URL (sqlite+pysqlite:///relative/path is easy to misread).
        database_url = f"sqlite+pysqlite:///{db_path.resolve()}"

    return Settings(
        database_url=database_url,
        default_periods_per_day=int(os.getenv("TIMETABLING_PERIODS_PER_DAY", "3")),
    )
