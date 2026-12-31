import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import nova_session


class FakeInputStream:
    def __init__(self, **kwargs):
        self.callback = kwargs["callback"]
        self.blocksize = kwargs["blocksize"]
        self.channels = kwargs["channels"]

    def start(self):
        # Feed a synthetic three-second audio window through the real callback/queue.
        for _ in range(30):
            samples = np.zeros((self.blocksize, self.channels), dtype=np.float32)
            self.callback(samples, self.blocksize, None, None)

    def stop(self):
        pass

    def close(self):
        pass


class FakeWhisper:
    def __init__(self, *args, **kwargs):
        pass

    def transcribe(self, samples, **kwargs):
        return [SimpleNamespace(text="What is photosynthesis?")], SimpleNamespace()


class SessionWorkflowTests(unittest.TestCase):
    def test_audio_to_transcript_to_streamed_answer_and_shutdown(self):
        with tempfile.TemporaryDirectory() as directory:
            transcript_path = Path(directory) / "session.txt"
            argv = ["nova_session.py", "--source", "mic", "--response-mode", "automatic",
                    "--profile-id", "7", "--ui-protocol", "--stt-provider", "local", "--window-seconds", "3",
                    "--transcript-output", str(transcript_path)]
            profile = {"purpose": "learning", "language": "en", "resume_path": "",
                       "job_description": "", "supporting_documents": [],
                       "instructions": "Be concise", "screenshot_instructions": ""}
            captured_messages = []
            analyzed_speech = []

            def fake_analysis(new_speech, context, model, profile_context, profile_instructions, history,
                              on_answer_token=None):
                analyzed_speech.append(new_speech)
                captured_messages.append([{
                    "role": "system",
                    "content": "Analyze new speech with user preferences: " + profile_instructions,
                }])
                return "Plants use light to make sugars."

            output = io.StringIO()
            with patch.object(sys, "argv", argv), \
                 patch.object(nova_session, "WhisperModel", FakeWhisper), \
                 patch.object(nova_session, "microphone_rate", return_value=16000), \
                 patch.object(nova_session.sd, "InputStream", FakeInputStream), \
                 patch.object(nova_session, "get_profile", return_value=profile), \
                 patch.object(nova_session, "analyze_speech_batch", side_effect=fake_analysis), \
                 patch("builtins.input", side_effect=["/quit"]), \
                 contextlib.redirect_stdout(output):
                nova_session.main()

            transcript = transcript_path.read_text(encoding="utf-8")
            self.assertIn("What is photosynthesis?", transcript)
            self.assertTrue(any("What is photosynthesis?" in batch for batch in analyzed_speech))
            self.assertIn("@NOVA_TRANSCRIPT", output.getvalue())
            self.assertIn("@NOVA_TOKEN", output.getvalue())
            self.assertTrue(any("Be concise" in message["content"]
                                for call in captured_messages for message in call
                                if message["role"] == "system"))


if __name__ == "__main__":
    unittest.main()
