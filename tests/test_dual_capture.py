import sys
import time
import unittest
import io
from contextlib import redirect_stdout
from unittest.mock import patch
import numpy as np
import nova_session


class DualCaptureTests(unittest.TestCase):
    def test_dual_sources_are_transcribed_separately(self):
        seen = []

        class Mic:
            def __init__(self, **kwargs):
                self.callback = kwargs["callback"]

            def start(self):
                for _ in range(12):
                    self.callback(np.full((1600, 1), 0.05, dtype=np.float32), 1600, None, None)

            def stop(self):
                pass

            def close(self):
                pass

        class Loopback:
            def is_active(self):
                return True

            def read(self, frames, **kwargs):
                time.sleep(0.02)
                return np.full(frames, 6553, dtype=np.int16).tobytes()

            def stop_stream(self):
                pass

            def close(self):
                pass

        class Audio:
            def open(self, **kwargs):
                return Loopback()

            def terminate(self):
                pass

        class Whisper:
            def __init__(self, *args, **kwargs):
                pass

            def transcribe(self, samples, **kwargs):
                from types import SimpleNamespace
                value = float(np.mean(samples))
                seen.append(value)
                return [SimpleNamespace(text="Hello microphone." if value < 0.1 else "Hello system.")], None

        def finish(_prompt):
            time.sleep(0.5)
            return "/quit"

        device = {"index": 1, "maxInputChannels": 1, "defaultSampleRate": 16000, "name": "Test"}
        output = io.StringIO()
        with patch.object(sys, "argv", ["session", "--source", "both", "--stt-provider", "local",
                                        "--window-seconds", "1", "--ui-protocol"]), \
             patch.object(nova_session, "WhisperModel", Whisper), \
             patch.object(nova_session, "microphone_rate", return_value=16000), \
             patch.object(nova_session.sd, "InputStream", Mic), \
             patch.object(nova_session.pyaudio, "PyAudio", Audio), \
             patch.object(nova_session, "find_loopback_device", return_value=device), \
             patch("builtins.input", side_effect=finish), redirect_stdout(output):
            nova_session.main()
        self.assertTrue(any(abs(x - 0.05) < 0.001 for x in seen), seen)
        self.assertTrue(any(abs(x - 0.2) < 0.001 for x in seen), seen)
        self.assertIn("Microphone: Hello microphone.", output.getvalue())
        self.assertIn("System: Hello system.", output.getvalue())

    def test_opens_and_closes_both_streams(self):
        events = []

        class Mic:
            def __init__(self, **kwargs):
                self.callback = kwargs["callback"]
                events.append("mic-open")

            def start(self):
                self.callback(np.full((1600, 1), 0.1, dtype=np.float32), 1600, None, None)

            def stop(self):
                events.append("mic-stop")

            def close(self):
                pass

        class Loopback:
            def is_active(self):
                return True

            def read(self, frames, **kwargs):
                time.sleep(0.02)
                return np.zeros(frames, dtype=np.int16).tobytes()

            def stop_stream(self):
                events.append("system-stop")

            def close(self):
                pass

        class Audio:
            def open(self, **kwargs):
                events.append("system-open")
                return Loopback()

            def terminate(self):
                pass

        class Whisper:
            def __init__(self, *args, **kwargs):
                pass

            def transcribe(self, *args, **kwargs):
                return [], None

        def quit_after_capture(_prompt):
            time.sleep(0.25)
            return "/quit"

        device = {"index": 1, "maxInputChannels": 1, "defaultSampleRate": 16000, "name": "Test"}
        with patch.object(sys, "argv", ["session", "--source", "both", "--stt-provider", "local"]), \
             patch.object(nova_session, "WhisperModel", Whisper), \
             patch.object(nova_session, "microphone_rate", return_value=16000), \
             patch.object(nova_session.sd, "InputStream", Mic), \
             patch.object(nova_session.pyaudio, "PyAudio", Audio), \
             patch.object(nova_session, "find_loopback_device", return_value=device), \
             patch("builtins.input", side_effect=quit_after_capture):
            nova_session.main()
        self.assertCountEqual(events, ["mic-open", "system-open", "mic-stop", "system-stop"])
