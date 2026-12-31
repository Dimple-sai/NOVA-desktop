"""Privacy controls, protected local transcript storage, and retention helpers."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import json
import os
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parent
from nova_paths import DATA_DIR

RECORDINGS_DIR = DATA_DIR
SETTINGS_FILE = (Path(os.environ.get("APPDATA", Path.home() / ".config")) / "NOVA" / "privacy.json")
ENCRYPTED_PREFIX = b"NOVA-ENCRYPTED-1\n"
INNER_PREFIX = b"NOVA-LOCAL-BLOB-1\0"
WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

DEFAULT_SETTINGS = {
    "privacy_mode": False,
    "redact_transcript": True,
    "exclude_from_capture": True,
    "retention_days": 30,
}

REDACTION_PATTERNS = (
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE), "[EMAIL REDACTED]"),
    (re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)(?!\w)"), "[PHONE REDACTED]"),
    (re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9._~+/=-]{16,})\b", re.IGNORECASE), "[SECRET REDACTED]"),
)


def load_settings(path: Path = SETTINGS_FILE) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            settings.update({key: saved[key] for key in DEFAULT_SETTINGS if key in saved})
    except (OSError, json.JSONDecodeError):
        pass
    settings["privacy_mode"] = bool(settings["privacy_mode"])
    settings["redact_transcript"] = bool(settings["redact_transcript"])
    settings["exclude_from_capture"] = bool(settings["exclude_from_capture"])
    try:
        settings["retention_days"] = max(1, min(3650, int(settings["retention_days"])))
    except (TypeError, ValueError):
        settings["retention_days"] = DEFAULT_SETTINGS["retention_days"]
    return settings


def save_settings(settings: dict, path: Path = SETTINGS_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {key: settings.get(key, value) for key, value in DEFAULT_SETTINGS.items()}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    temporary.replace(path)


def redact_transcript(text: str) -> str:
    """Mask common direct identifiers and credential-like strings in transcript text."""
    for pattern, replacement in REDACTION_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _dpapi_transform(data: bytes, protect: bool) -> bytes:
    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    input_buffer = ctypes.create_string_buffer(data, len(data))
    input_blob = DataBlob(len(data), ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output_blob = DataBlob()
    crypt32 = ctypes.WinDLL("Crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("Kernel32", use_last_error=True)
    blob_pointer = ctypes.POINTER(DataBlob)
    crypt32.CryptProtectData.argtypes = [blob_pointer, ctypes.c_wchar_p, blob_pointer, ctypes.c_void_p,
                                         ctypes.c_void_p, ctypes.c_uint32, blob_pointer]
    crypt32.CryptProtectData.restype = ctypes.c_int
    crypt32.CryptUnprotectData.argtypes = [blob_pointer, ctypes.c_void_p, blob_pointer, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_uint32, blob_pointer]
    crypt32.CryptUnprotectData.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(input_blob), "NOVA local transcript", None, None, None,
            0x1, ctypes.byref(output_blob),
        )
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(input_blob), None, None, None, None, 0x1, ctypes.byref(output_blob),
        )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)


def _portable_key() -> bytes:
    """Load a per-user AES key on platforms without Windows DPAPI."""
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise RuntimeError("Encrypted storage on this operating system requires cryptography; install requirements.txt") from exc
    key_path = SETTINGS_FILE.parent / "storage.key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        key = key_path.read_bytes()
    except FileNotFoundError:
        key = Fernet.generate_key()
        try:
            with key_path.open("xb") as target:
                target.write(key)
        except FileExistsError:
            key = key_path.read_bytes()
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    return key


def encrypt_bytes(plaintext: bytes) -> bytes:
    plaintext = INNER_PREFIX + plaintext
    if sys.platform == "win32":
        try:
            encrypted = b"D" + _dpapi_transform(plaintext, protect=True)
        except OSError:
            # Some managed Windows environments do not load a DPAPI user profile.
            encrypted = b"F" + _fernet().encrypt(plaintext)
    else:
        encrypted = b"F" + _fernet().encrypt(plaintext)
    return ENCRYPTED_PREFIX + base64.b64encode(encrypted)


def _fernet():
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise RuntimeError("Encrypted storage requires cryptography; install requirements.txt") from exc
    return Fernet(_portable_key())


def decrypt_bytes(ciphertext: bytes) -> bytes:
    if not ciphertext.startswith(ENCRYPTED_PREFIX):
        return ciphertext
    try:
        encrypted = base64.b64decode(ciphertext[len(ENCRYPTED_PREFIX):], validate=True)
    except ValueError as exc:
        raise ValueError("Encrypted NOVA data is damaged") from exc
    if not encrypted:
        raise ValueError("Encrypted NOVA data is empty")
    if encrypted[:1] == b"D" and sys.platform == "win32":
        plaintext = _dpapi_transform(encrypted[1:], protect=False)
    elif encrypted[:1] == b"F":
        try:
            plaintext = _fernet().decrypt(encrypted[1:])
        except Exception as exc:
            if exc.__class__.__name__ == "InvalidToken":
                raise ValueError("Encrypted NOVA data cannot be unlocked with this user key") from exc
            raise
    else:
        raise RuntimeError("This encrypted NOVA file was protected on a different operating system or user account")
    if not plaintext.startswith(INNER_PREFIX):
        raise ValueError("Encrypted NOVA data has an unsupported or damaged payload")
    return plaintext[len(INNER_PREFIX):]


def write_protected_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = encrypt_bytes(text.encode("utf-8"))
    fd, temporary_name = tempfile.mkstemp(prefix=".nova-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())
        Path(temporary_name).replace(path)
    except Exception:
        try:
            Path(temporary_name).unlink()
        except OSError:
            pass
        raise


def read_protected_text(path: Path) -> str:
    return decrypt_bytes(Path(path).read_bytes()).decode("utf-8")


def read_text(path: Path) -> str:
    """Read a NOVA text artifact transparently, whether encrypted or legacy plaintext."""
    return read_protected_text(path)


def is_encrypted_file(path: Path) -> bool:
    try:
        with Path(path).open("rb") as source:
            return source.read(len(ENCRYPTED_PREFIX)) == ENCRYPTED_PREFIX
    except OSError:
        return False


def capture_exclusion_supported() -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Windows capture exclusion is unavailable on this operating system."
    version = sys.getwindowsversion()
    if (version.major, version.build) < (10, 19041):
        return False, "Capture exclusion requires Windows 10 version 2004 or newer."
    return True, "Uses the documented Windows SetWindowDisplayAffinity API (WDA_EXCLUDEFROMCAPTURE)."


def set_window_capture_excluded(hwnd: int, excluded: bool) -> tuple[bool, str]:
    supported, explanation = capture_exclusion_supported()
    if not supported:
        return False, explanation
    try:
        user32 = ctypes.WinDLL("User32", use_last_error=True)
        set_affinity = user32.SetWindowDisplayAffinity
        set_affinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        set_affinity.restype = wintypes.BOOL
        ok = set_affinity(wintypes.HWND(hwnd), WDA_EXCLUDEFROMCAPTURE if excluded else WDA_NONE)
        if not ok:
            return False, f"Windows refused capture exclusion (error {ctypes.get_last_error()})."
        return True, explanation
    except (AttributeError, OSError) as exc:
        return False, f"Windows capture exclusion could not be enabled: {exc}"


def cleanup_old_artifacts(recordings_dir: Path = RECORDINGS_DIR, retention_days: int = 30, now: datetime | None = None) -> list[Path]:
    """Expire NOVA transcripts, screenshots, generated notes, and captured audio."""
    cutoff = (now or datetime.now().astimezone()) - timedelta(days=max(1, retention_days))
    patterns = (
        "session.txt", "session.enc", "latest-screen.png", "mic-*.wav", "system-*.wav",
        "meeting-audio-*.nva", "speech-*.wav", "speech.wav", "sample.wav", "system.wav", "live-transcript.txt",
    )
    candidates = {path for pattern in patterns for path in recordings_dir.glob(pattern)}
    candidates.update((recordings_dir / "notes").glob("meeting-*.md"))
    candidates.update((recordings_dir / "notes").glob("meeting-*.md.enc"))
    removed: list[Path] = []
    for path in candidates:
        try:
            if datetime.fromtimestamp(path.stat().st_mtime).astimezone() < cutoff:
                path.unlink()
                removed.append(path)
        except OSError:
            continue
    archive = recordings_dir / "nova_memory.sqlite3"
    if archive.is_file():
        database = None
        try:
            database = sqlite3.connect(archive)
            exists = database.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'"
            ).fetchone()
            if exists:
                expired = []
                for session_id, created_at in database.execute("SELECT id, created_at FROM sessions"):
                    try:
                        if datetime.fromisoformat(created_at).astimezone() < cutoff:
                            expired.append((session_id,))
                    except (TypeError, ValueError):
                        continue
                if expired:
                    database.execute("PRAGMA secure_delete=ON")
                    database.executemany("DELETE FROM sessions WHERE id=?", expired)
                    database.commit()
                    database.execute("VACUUM")
        except (OSError, sqlite3.Error):
            pass
        finally:
            if database is not None:
                database.close()
    return removed



