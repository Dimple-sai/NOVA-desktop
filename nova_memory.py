"""Explicitly selected archived meeting summaries for session context."""
import sqlite3
from contextlib import closing
from pathlib import Path
from nova_paths import DATA_DIR
from nova_privacy import decrypt_bytes

DATABASE = DATA_DIR / "nova_memory.sqlite3"


def list_archived_sessions(database: Path = DATABASE) -> list[tuple[int, str]]:
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone():
            return []
        return connection.execute("SELECT id, created_at FROM sessions ORDER BY id DESC LIMIT 100").fetchall()


def read_session_summary(session_id: int, database: Path = DATABASE) -> str:
    if not database.is_file():
        raise ValueError("No archived meetings are available")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT summary FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not row:
        raise ValueError("Archived meeting was not found")
    return decrypt_bytes(str(row[0]).encode("utf-8")).decode("utf-8")[:3000]
