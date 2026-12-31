import tempfile
import unittest
import zipfile
from pathlib import Path

from nova_profiles import (
    build_profile_context,
    build_profile_instructions,
    build_screenshot_instructions,
    extract_document,
    get_profile,
    list_profiles,
    save_profile,
)


class ProfileTests(unittest.TestCase):
    def test_profile_round_trip_and_update(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "profiles.sqlite3"
            profile_id = save_profile({"name": "Interview", "purpose": "interview practice",
                                       "language": "en", "supporting_documents": ["notes.txt"]}, database)
            loaded = get_profile(profile_id, database)
            self.assertEqual(loaded["supporting_documents"], ["notes.txt"])
            loaded["instructions"] = "Be concise"
            save_profile(loaded, database)
            self.assertEqual(get_profile(profile_id, database)["instructions"], "Be concise")
            self.assertEqual(len(list_profiles(database)), 1)

    def test_document_text_and_docx_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text_path = root / "resume.txt"
            text_path.write_text("Python engineer", encoding="utf-8")
            self.assertEqual(extract_document(text_path), "Python engineer")
            docx_path = root / "sample.docx"
            with zipfile.ZipFile(docx_path, "w") as archive:
                archive.writestr("word/document.xml", '<document xmlns="x"><t>Built</t><t>systems</t></document>')
            self.assertEqual(extract_document(docx_path), "Built systems")

    def test_profile_context_includes_documents_and_screenshot_instructions(self):
        with tempfile.TemporaryDirectory() as directory:
            document = Path(directory) / "resume.md"
            document.write_text("Worked with Python", encoding="utf-8")
            profile = {"purpose": "interview practice", "language": "en", "resume_path": str(document),
                       "job_description": "Backend role", "supporting_documents": [],
                       "instructions": "Use concise examples", "screenshot_instructions": "Explain code"}
            context = build_profile_context(profile)
            self.assertIn("Worked with Python", context)
            self.assertIn("Backend role", context)
            self.assertEqual(build_profile_instructions(profile), "Use concise examples")
            self.assertEqual(build_screenshot_instructions(profile), "Explain code")


if __name__ == "__main__":
    unittest.main()
