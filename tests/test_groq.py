import os
import unittest
from unittest.mock import patch
from nova_llm import GROQ_URL, active_provider, chat_ollama

class GroqTests(unittest.TestCase):
    def test_stream(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def __iter__(self):
                return iter([b'data: {"choices":[{"delta":{"content":"Hello"}}]}', b'data: [DONE]'])
        with patch.dict(os.environ, {"NOVA_AI_PROVIDER":"groq", "GROQ_API_KEY":"test-key", "NOVA_PRIVACY_MODE":"0"}), patch("nova_llm.privacy_mode_active", return_value=False), patch("nova_llm.urlopen", return_value=Response()) as request:
            tokens = []
            self.assertEqual(chat_ollama([], "local", tokens.append), "Hello")
            self.assertEqual(tokens, ["Hello"])
            self.assertEqual(request.call_args.args[0].full_url, GROQ_URL)
            self.assertEqual(request.call_args.args[0].get_header("Authorization"), "Bearer test-key")

    def test_privacy(self):
        with patch.dict(os.environ, {"NOVA_AI_PROVIDER":"groq", "GROQ_API_KEY":"test-key"}), patch("nova_llm.privacy_mode_active", return_value=True):
            self.assertEqual(active_provider(), "local")

    def test_missing_key(self):
        with patch.dict(os.environ, {"NOVA_AI_PROVIDER":"groq", "GROQ_API_KEY":""}), patch("nova_llm.privacy_mode_active", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "GROQ_API_KEY"):
                active_provider()

class GroqRequestSettingsTests(unittest.TestCase):
    def test_reasoning_budget_and_hidden_reasoning(self):
        import json
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def __iter__(self):
                return iter([b'data: {"choices":[{"delta":{"content":"OK"}}]}', b'data: [DONE]'])
        with patch.dict(os.environ, {"NOVA_AI_PROVIDER":"groq", "GROQ_API_KEY":"test-key", "NOVA_GROQ_MODEL":"openai/gpt-oss-20b"}), patch("nova_llm.privacy_mode_active", return_value=False), patch("nova_llm.reserve_groq_tokens"), patch("nova_llm.urlopen", return_value=Response()) as request:
            self.assertEqual(chat_ollama([], "local", max_tokens=220), "OK")
            payload = json.loads(request.call_args.args[0].data)
            self.assertEqual(payload["reasoning_effort"], "low")
            self.assertEqual(payload["reasoning_format"], "hidden")
            self.assertGreaterEqual(payload["max_tokens"], 512)

    def test_statement_skips_cloud_request(self):
        from nova_question_ai import analyze_speech_batch
        with patch("nova_question_ai.active_provider", return_value="groq"), patch("nova_question_ai.chat_ollama") as chat:
            self.assertIsNone(analyze_speech_batch("The meeting is at noon.", "", "local"))
            chat.assert_not_called()
