import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import nova_productivity


class ProductivityTests(unittest.TestCase):
    def test_cv_request_includes_uploaded_document_and_job_description(self):
        with tempfile.TemporaryDirectory() as directory:
            resume = Path(directory) / "resume.txt"
            resume.write_text("Built Python services", encoding="utf-8")
            argv = ["nova_productivity.py", "cv", "--prompt", "Review", "--document", str(resume),
                    "--job-description", "Backend role", "--ui-protocol"]
            captured = {}

            def fake_chat(messages, model, on_token=None, max_tokens=240):
                captured["messages"] = messages
                captured["model"] = model
                on_token("Review complete")
                return "Review complete"

            output = io.StringIO()
            with patch.object(sys, "argv", argv), patch.object(nova_productivity, "chat_ollama", fake_chat), \
                 contextlib.redirect_stdout(output):
                nova_productivity.main()
            self.assertIn("Built Python services", captured["messages"][1]["content"])
            self.assertIn("Backend role", captured["messages"][1]["content"])
            self.assertIn("@NOVA_TOKEN", output.getvalue())
            self.assertIn("@NOVA_END", output.getvalue())


if __name__ == "__main__":
    unittest.main()
