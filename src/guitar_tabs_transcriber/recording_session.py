import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path


def reserve_session_name(export_directory: Path) -> str:
    """Allocate a number shared by every app instance using this export directory."""
    export_directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(export_directory / ".recording-sessions.sqlite3")) as database:
        with database:
            database.execute("""
                CREATE TABLE IF NOT EXISTS recording_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL
                )
            """)
            started_at = datetime.now().astimezone()
            reservation = database.execute(
                "INSERT INTO recording_sessions (started_at) VALUES (?)",
                (started_at.isoformat(timespec="seconds"),),
            )

    return f"Session_{reservation.lastrowid:04d}_record_{started_at:%Y-%m-%d_%H-%M-%S}"
