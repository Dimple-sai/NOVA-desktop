import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from nova_audio_archive import AudioArchiveWriter, read_audio_chunks, MAGIC
from nova_feast import parse_model, compare_one


class NewToolsTests(unittest.TestCase):
    def test_encrypted_audio_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "meeting.nva"
            samples = np.linspace(-1, 1, 1000, dtype=np.float32)
            writer = AudioArchiveWriter(path)
            writer.write(samples)
            writer.close()
            data = path.read_bytes()
            self.assertTrue(data.startswith(MAGIC))
            pcm = np.frombuffer(b"".join(read_audio_chunks(path)), dtype="<i2")
            np.testing.assert_array_equal(pcm, (samples * 32767).astype("<i2"))

    def test_model_names_and_privacy(self):
        self.assertEqual(parse_model("local:qwen2.5:1.5b"), ("local", "qwen2.5:1.5b"))
        with self.assertRaises(ValueError):
            parse_model("unknown:model")
        with patch("nova_feast.privacy_mode_active", return_value=True), patch("nova_feast.chat_openrouter") as cloud:
            with self.assertRaises(ValueError):
                compare_one("openrouter:example", "hello")
            cloud.assert_not_called()

    def test_selected_local_model(self):
        with patch("nova_feast.chat_local", return_value="answer") as local:
            self.assertEqual(compare_one("local:test", "hello"), "answer")
            self.assertEqual(local.call_args.args[1], "test")
