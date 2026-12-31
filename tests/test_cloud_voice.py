import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from nova_cloud_voice import create_voice, valid_voice_id


class CloudVoiceTests(unittest.TestCase):
    def test_multipart_request(self):
        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / "sample.wav"
            sample.write_bytes(b"audio sample")
            with patch("nova_cloud_voice.api_key", return_value="test"), patch(
                "nova_cloud_voice.request_bytes", return_value=b'{"voice_id":"abc12345678"}'
            ) as request:
                self.assertEqual(create_voice("My voice", sample), "abc12345678")
                body = request.call_args.args[0].data
                self.assertIn(b'filename="sample.wav"', body)
                self.assertIn(b'name="files[]"', body)
                self.assertIn(b"\r\n\r\n", body)

    def test_voice_id_rejects_paths(self):
        with self.assertRaises(ValueError):
            valid_voice_id("../other")
