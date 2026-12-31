import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from nova_memory import list_archived_sessions, read_session_summary


class MemoryTests(unittest.TestCase):
    def test_explicit_archive_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "archive.sqlite3"
            self.assertEqual(list_archived_sessions(database), [])
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute("CREATE TABLE sessions(id INTEGER, created_at TEXT, summary TEXT)")
                conn.execute("INSERT INTO sessions VALUES(1, 'today', 'Decision made')")
            self.assertEqual(list_archived_sessions(database), [(1, "today")])
            self.assertEqual(read_session_summary(1, database), "Decision made")
            with self.assertRaises(ValueError):
                read_session_summary(2, database)
