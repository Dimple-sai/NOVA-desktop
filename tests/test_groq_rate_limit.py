import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import numpy as np
from nova_groq_stt import GroqTranscriber, GroqRateLimitError, retry_delay


class GroqRateLimitTests(unittest.TestCase):
    def test_cooldown_suppresses_requests_and_repeated_messages(self):
        error = HTTPError("https://example.com", 429, "limited", {"Retry-After": "60"}, None)
        transcriber = GroqTranscriber("test-key")
        with patch("nova_groq_stt.urlopen", side_effect=error) as request:
            with self.assertRaises(GroqRateLimitError) as first:
                transcriber.transcribe(np.zeros(1600))
            self.assertTrue(first.exception.notify)
            with self.assertRaises(GroqRateLimitError) as second:
                transcriber.transcribe(np.zeros(1600))
            self.assertFalse(second.exception.notify)
            self.assertEqual(request.call_count, 1)

    def test_retry_after_and_non_rate_error(self):
        self.assertEqual(retry_delay("5", 2), 5)
        self.assertEqual(retry_delay(None, 2), 2)
        error = HTTPError("https://example.com", 401, "unauthorized", {}, None)
        with patch("nova_groq_stt.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
                GroqTranscriber("test-key").transcribe(np.zeros(1600))
