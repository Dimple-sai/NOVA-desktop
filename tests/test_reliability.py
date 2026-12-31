import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import Mock
from nova_network import open_model_stream
from nova_transcript import remove_window_overlap


class ReliabilityTests(unittest.TestCase):
    def test_overlap_only_removes_matching_boundary(self):
        self.assertEqual(remove_window_overlap("How does memory work", "memory work in Python?"), "in Python?")
        self.assertEqual(remove_window_overlap("one question", "another question?"), "another question?")
        self.assertEqual(remove_window_overlap("What is this?", "What is this?"), "")

    def test_transient_open_retries(self):
        opener = Mock(side_effect=[URLError("offline"), object()])
        sleep = Mock()
        open_model_stream("request", opener, sleep=sleep)
        self.assertEqual(opener.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_auth_error_is_not_retried(self):
        opener = Mock(side_effect=HTTPError("url", 401, "unauthorized", {}, None))
        with self.assertRaises(HTTPError):
            open_model_stream("request", opener, sleep=Mock())
        self.assertEqual(opener.call_count, 1)

    def test_retry_exhaustion(self):
        opener = Mock(side_effect=URLError("offline"))
        with self.assertRaises(URLError):
            open_model_stream("request", opener, sleep=Mock())
        self.assertEqual(opener.call_count, 3)
