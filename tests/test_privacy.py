import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from nova_privacy import (
    ENCRYPTED_PREFIX,
    cleanup_old_artifacts,
    decrypt_bytes,
    encrypt_bytes,
    load_settings,
    read_protected_text,
    redact_transcript,
    save_settings,
    write_protected_text,
)


class PrivacyTests(unittest.TestCase):
    def test_transcript_redaction_masks_common_identifiers_and_secrets(self):
        text = "mail ana@example.com, phone +1 (415) 555-0134, key sk-abcdefghijklmnopqrstuvwxyz"
        redacted = redact_transcript(text)
        self.assertNotIn("ana@example.com", redacted)
        self.assertNotIn("415", redacted)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz", redacted)
        self.assertIn("[EMAIL REDACTED]", redacted)
        self.assertIn("[PHONE REDACTED]", redacted)

    def test_encrypted_file_round_trip_and_legacy_plaintext_read(self):
        # Mock the OS cryptographic boundary; tests verify file framing and app behavior.
        transform = lambda data, protect: data[::-1]
        with tempfile.TemporaryDirectory() as directory, patch("nova_privacy._dpapi_transform", side_effect=transform):
            protected = Path(directory) / "session.enc"
            write_protected_text(protected, "private transcript")
            self.assertTrue(protected.read_bytes().startswith(ENCRYPTED_PREFIX))
            self.assertNotIn(b"private transcript", protected.read_bytes())
            self.assertEqual(read_protected_text(protected), "private transcript")
            self.assertEqual(decrypt_bytes(encrypt_bytes(b"")), b"")
            legacy = Path(directory) / "session.txt"
            legacy.write_text("older transcript", encoding="utf-8")
            self.assertEqual(read_protected_text(legacy), "older transcript")

    def test_aes_encryption_fallback_works_when_windows_user_key_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            settings_file = Path(directory) / "privacy.json"
            with patch("nova_privacy.SETTINGS_FILE", settings_file), patch(
                "nova_privacy._dpapi_transform", side_effect=OSError("profile key unavailable")
            ):
                encrypted = encrypt_bytes(b"private payload")
                self.assertTrue(encrypted.startswith(ENCRYPTED_PREFIX))
                self.assertEqual(decrypt_bytes(encrypted), b"private payload")

    def test_profile_fields_are_encrypted_and_transparently_read(self):
        from nova_profiles import get_profile, save_profile

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database_path = root / "profiles.sqlite3"
            with patch("nova_privacy.SETTINGS_FILE", root / "privacy.json"), patch(
                "nova_profiles.load_settings", return_value={"privacy_mode": True}
            ), patch("nova_privacy._dpapi_transform", side_effect=OSError("profile key unavailable")):
                profile_id = save_profile({
                    "name": "Sensitive interview profile",
                    "purpose": "interview",
                    "language": "en",
                    "resume_path": "C:/private/resume.txt",
                    "job_description": "Confidential employer description",
                    "supporting_documents": [],
                    "instructions": "Keep the answer concise",
                    "screenshot_instructions": "Read the code",
                }, database_path)
                database = sqlite3.connect(database_path)
                try:
                    raw = " ".join(str(value) for value in database.execute(
                        "SELECT name, job_description FROM profiles WHERE id=?", (profile_id,)
                    ).fetchone())
                finally:
                    database.close()
                self.assertNotIn("Confidential employer", raw)
                self.assertEqual(get_profile(profile_id, database_path)["job_description"], "Confidential employer description")

    def test_settings_round_trip_and_retention_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings_file = root / "privacy.json"
            save_settings({"privacy_mode": True, "redact_transcript": False, "retention_days": 5}, settings_file)
            settings = load_settings(settings_file)
            self.assertTrue(settings["privacy_mode"])
            self.assertFalse(settings["redact_transcript"])
            self.assertEqual(settings["retention_days"], 5)
            old_file = root / "session.txt"
            old_file.write_text("old", encoding="utf-8")
            timestamp = (datetime.now().astimezone() - timedelta(days=8)).timestamp()
            import os
            os.utime(old_file, (timestamp, timestamp))
            archive = root / "nova_memory.sqlite3"
            database = sqlite3.connect(archive)
            database.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL)")
            database.executemany("INSERT INTO sessions VALUES (?, ?)", [
                (1, (datetime.now().astimezone() - timedelta(days=8)).isoformat()),
                (2, datetime.now().astimezone().isoformat()),
            ])
            database.commit()
            database.close()
            removed = cleanup_old_artifacts(root, retention_days=5)
            self.assertIn(old_file, removed)
            self.assertFalse(old_file.exists())
            database = sqlite3.connect(archive)
            try:
                self.assertEqual(database.execute("SELECT id FROM sessions").fetchall(), [(2,)])
            finally:
                database.close()

    def test_capture_api_is_reported_unsupported_off_windows(self):
        with patch("nova_privacy.sys.platform", "darwin"):
            from nova_privacy import capture_exclusion_supported
            supported, explanation = capture_exclusion_supported()
        self.assertFalse(supported)
        self.assertIn("unavailable", explanation)

    def test_windows_capture_api_uses_documented_exclude_flag(self):
        from types import SimpleNamespace
        from nova_privacy import WDA_EXCLUDEFROMCAPTURE, set_window_capture_excluded

        class FakeFunction:
            def __init__(self):
                self.argtypes = None
                self.restype = None
                self.arguments = None

            def __call__(self, hwnd, affinity):
                self.arguments = (hwnd, affinity)
                return 1

        function = FakeFunction()
        fake_user32 = SimpleNamespace(SetWindowDisplayAffinity=function)
        with patch("nova_privacy.sys.platform", "win32"), \
             patch("nova_privacy.sys.getwindowsversion", return_value=SimpleNamespace(major=10, build=22631), create=True), \
             patch("nova_privacy.ctypes.WinDLL", return_value=fake_user32, create=True):
            success, _ = set_window_capture_excluded(1234, True)
        self.assertTrue(success)
        self.assertEqual(function.arguments[1], WDA_EXCLUDEFROMCAPTURE)


if __name__ == "__main__":
    unittest.main()
