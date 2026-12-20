#!/usr/bin/env python3
"""Delete the local development SQLite database.

Usage:
    python scripts/reset_db.py --yes

This is the documented way to start over: run it, then ``python scripts/init_db.py``
and ``python scripts/seed.py`` again. It refuses to run without --yes and only
ever deletes a SQLite *file*; it will not touch a server database.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.engine import make_url

from timetabling.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Delete the development database file.")
    parser.add_argument("--yes", action="store_true", help="confirm the deletion")
    args = parser.parse_args()

    url = make_url(get_settings().database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise SystemExit("Refusing to delete: this script only removes a SQLite database file.")

    if not args.yes:
        raise SystemExit(
            f"Refusing to delete {url.database} without --yes.\n"
            "Run: python scripts/reset_db.py --yes"
        )

    deleted = []
    for suffix in ("", "-wal", "-shm"):
        path = Path(f"{url.database}{suffix}")
        if path.exists():
            path.unlink()
            deleted.append(str(path))

    print("Deleted: " + (", ".join(deleted) if deleted else "(nothing - file did not exist)"))
    print("Recreate it with: python scripts/init_db.py && python scripts/seed.py")


if __name__ == "__main__":
    main()
