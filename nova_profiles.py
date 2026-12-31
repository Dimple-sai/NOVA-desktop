"""Local reusable profiles and document context for NOVA sessions."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

from nova_privacy import ENCRYPTED_PREFIX, decrypt_bytes, encrypt_bytes, load_settings


ROOT = Path(__file__).resolve().parent
from nova_paths import DATA_DIR

DEFAULT_DATABASE = DATA_DIR / "nova_memory.sqlite3"
PROFILE_FIELDS = (
    "name",
    "purpose",
    "language",
    "resume_path",
    "job_description",
    "supporting_documents",
    "instructions",
    "screenshot_instructions",
)
MAX_CONTEXT_CHARS = 8_000


def connect_database(database_path: Path = DEFAULT_DATABASE) -> sqlite3.Connection:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute(
        """CREATE TABLE IF NOT EXISTS profiles (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               name TEXT NOT NULL,
               purpose TEXT NOT NULL,
               language TEXT NOT NULL,
               resume_path TEXT NOT NULL DEFAULT '',
               job_description TEXT NOT NULL DEFAULT '',
               supporting_documents TEXT NOT NULL DEFAULT '[]',
               instructions TEXT NOT NULL DEFAULT '',
               screenshot_instructions TEXT NOT NULL DEFAULT '',
               created_at TEXT NOT NULL,
               updated_at TEXT NOT NULL
           )"""
    )
    connection.commit()
    return connection


@contextmanager
def _database(database_path: Path):
    connection = connect_database(database_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _row_to_profile(row: sqlite3.Row) -> dict:
    profile = dict(row)
    for field in PROFILE_FIELDS:
        value = profile.get(field)
        if isinstance(value, str) and value.startswith(ENCRYPTED_PREFIX.decode("ascii")):
            profile[field] = decrypt_bytes(value.encode("ascii")).decode("utf-8")
    try:
        profile["supporting_documents"] = json.loads(profile["supporting_documents"])
    except (TypeError, json.JSONDecodeError):
        profile["supporting_documents"] = []
    return profile


def list_profiles(database_path: Path = DEFAULT_DATABASE) -> list[dict]:
    with _database(database_path) as connection:
        rows = connection.execute("SELECT * FROM profiles ORDER BY name COLLATE NOCASE, id").fetchall()
    profiles = [_row_to_profile(row) for row in rows]
    return sorted(profiles, key=lambda profile: (str(profile.get("name", "")).casefold(), profile.get("id", 0)))


def get_profile(profile_id: int, database_path: Path = DEFAULT_DATABASE) -> dict | None:
    with _database(database_path) as connection:
        row = connection.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    return _row_to_profile(row) if row else None


def save_profile(profile: dict, database_path: Path = DEFAULT_DATABASE) -> int:
    values = {field: profile.get(field, "") for field in PROFILE_FIELDS}
    values["name"] = str(values["name"]).strip()
    if not values["name"]:
        raise ValueError("Profile name is required")
    values["purpose"] = str(values["purpose"] or "custom")
    values["language"] = str(values["language"] or "auto")
    values["resume_path"] = str(values["resume_path"] or "")
    values["job_description"] = str(values["job_description"] or "").strip()
    values["instructions"] = str(values["instructions"] or "").strip()
    values["screenshot_instructions"] = str(values["screenshot_instructions"] or "").strip()
    values["supporting_documents"] = json.dumps(
        [str(Path(path)) for path in values["supporting_documents"] if str(path).strip()],
        ensure_ascii=False,
    )
    if load_settings()["privacy_mode"]:
        values = {field: encrypt_bytes(values[field].encode("utf-8")).decode("ascii") for field in PROFILE_FIELDS}
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    profile_id = profile.get("id")
    with _database(database_path) as connection:
        if profile_id:
            connection.execute(
                """UPDATE profiles SET name = ?, purpose = ?, language = ?, resume_path = ?,
                   job_description = ?, supporting_documents = ?, instructions = ?,
                   screenshot_instructions = ?, updated_at = ? WHERE id = ?""",
                (*[values[field] for field in PROFILE_FIELDS[:5]], values["supporting_documents"],
                 values["instructions"], values["screenshot_instructions"], now, int(profile_id)),
            )
            if connection.execute("SELECT changes()").fetchone()[0] == 0:
                raise ValueError(f"Profile {profile_id} no longer exists")
            return int(profile_id)
        cursor = connection.execute(
            """INSERT INTO profiles
               (name, purpose, language, resume_path, job_description, supporting_documents,
                instructions, screenshot_instructions, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (*[values[field] for field in PROFILE_FIELDS[:5]], values["supporting_documents"],
             values["instructions"], values["screenshot_instructions"], now, now),
        )
        return int(cursor.lastrowid)


def protect_existing_profiles(database_path: Path = DEFAULT_DATABASE) -> int:
    """Encrypt previously saved profile fields when Privacy Mode is enabled."""
    with _database(database_path) as connection:
        connection.execute("PRAGMA secure_delete=ON")
        rows = connection.execute("SELECT * FROM profiles").fetchall()
        updates = []
        for row in rows:
            values = dict(row)
            encrypted = []
            changed = False
            for field in PROFILE_FIELDS:
                value = str(values[field] or "")
                if not value.startswith(ENCRYPTED_PREFIX.decode("ascii")):
                    value = encrypt_bytes(value.encode("utf-8")).decode("ascii")
                    changed = True
                encrypted.append(value)
            if changed:
                updates.append((*encrypted, values["id"]))
        connection.executemany(
            """UPDATE profiles SET name=?, purpose=?, language=?, resume_path=?, job_description=?,
               supporting_documents=?, instructions=?, screenshot_instructions=? WHERE id=?""",
            updates,
        )
        connection.commit()
        connection.execute("VACUUM")
        return len(updates)


def extract_document(path: Path) -> str:
    """Extract readable text from plain text, PDF, and DOCX documents."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Document not found: {path}")
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".rst", ".csv"}:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    if suffix == ".docx":
        with zipfile.ZipFile(path) as archive:
            xml_bytes = archive.read("word/document.xml")
        root = ElementTree.fromstring(xml_bytes)
        texts = [element.text or "" for element in root.iter() if element.tag.endswith("}t")]
        return " ".join(texts).strip()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("PDF extraction needs pypdf. Install project requirements first.") from exc
        reader = PdfReader(str(path))
        return "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    raise ValueError(f"Unsupported document type: {suffix or '(no extension)'}")


def build_profile_context(profile: dict | None, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    if not profile:
        return ""
    sections: list[str] = []
    remaining = [max(0, max_chars)]

    def add_section(title: str, text: str, limit: int = 5000) -> None:
        text = text.strip()
        header = f"{title}:\n"
        if not text or remaining[0] < len(header):
            return
        section = header + text[:min(limit, remaining[0] - len(header))]
        sections.append(section)
        remaining[0] -= len(section) + 2

    add_section("Profile purpose", f"{profile.get('purpose', 'custom')}; preferred language: {profile.get('language', 'auto')}")
    add_section("Job description", str(profile.get("job_description", "")), 2500)
    add_section("Resume", _read_profile_document(profile.get("resume_path", "")), 3000)
    for index, document in enumerate(profile.get("supporting_documents", []), start=1):
        add_section(f"Supporting document {index}", _read_profile_document(document), 1000)
    return "\n\n".join(sections)


def build_profile_instructions(profile: dict | None) -> str:
    return str((profile or {}).get("instructions", "")).strip()[:1000]


def build_screenshot_instructions(profile: dict | None) -> str:
    if not profile:
        return ""
    return str(profile.get("screenshot_instructions", "")).strip()


def _read_profile_document(value: str | Path) -> str:
    if not str(value or "").strip():
        return ""
    try:
        return extract_document(Path(value))
    except (OSError, ValueError, RuntimeError) as exc:
        return f"[Could not extract {value}: {exc}]"
