#!/usr/bin/env python3
"""Create or upgrade the database by applying every Alembic migration.

Usage:
    python scripts/init_db.py

This is the only supported way to create the tables. It guarantees that the
database matches ``migrations/versions`` rather than whatever a developer
happens to have in their models file.
"""

from __future__ import annotations

import sys
from pathlib import Path

# "python scripts/init_db.py" puts the scripts/ folder on sys.path[0].
# The project root must be importable for "import timetabling" to work.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alembic import command
from alembic.config import Config

from timetabling.config import PROJECT_ROOT, get_settings
from timetabling.db import ensure_database_directory


def main() -> None:
    settings = get_settings()
    ensure_database_directory(settings.database_url)

    alembic_config = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    # migrations/env.py reads this attribute first, so the URL comes from the
    # application configuration and not from the placeholder in alembic.ini.
    alembic_config.attributes["sqlalchemy_url"] = settings.database_url

    command.upgrade(alembic_config, "head")
    print(f"Database is up to date: {settings.database_url}")


if __name__ == "__main__":
    main()
