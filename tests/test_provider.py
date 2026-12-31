import os
import unittest
from unittest.mock import patch

from nova_llm import OLLAMA_URL, active_provider, chat_ollama


class ProviderSelectionTests(unittest.TestCase):
    def test_local_choice_overrides_configured_cloud_key(self):
        with patch.dict(os.environ, {"NOVA_AI_PROVIDER": "local", "OPENROUTER_API_KEY": "configured"}):
            self.assertEqual(active_provider(), "local")

    def test_privacy_mode_forces_local_provider_even_with_cloud_key(self):
        with patch.dict(os.environ, {
            "NOVA_PRIVACY_MODE": "1",
            "NOVA_AI_PROVIDER": "openrouter",
            "OPENROUTER_API_KEY": "test-only-key",
        }):
            self.assertEqual(active_provider(), "local")

    def test_privacy_mode_sends_chat_to_local_ollama(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def __iter__(self):
                return iter([b'{"message":{"content":"local response"}}'])

        with patch.dict(os.environ, {
            "NOVA_PRIVACY_MODE": "true",
            "NOVA_AI_PROVIDER": "openrouter",
            "OPENROUTER_API_KEY": "test-only-key",
        }), patch("nova_llm.urlopen", return_value=Response()) as request:
            result = chat_ollama([{"role": "user", "content": "private prompt"}], "local-model")
        self.assertEqual(result, "local response")
        self.assertEqual(request.call_args.args[0].full_url, OLLAMA_URL)

    def test_cloud_choice_requires_key(self):
        with patch.dict(os.environ, {"NOVA_AI_PROVIDER": "openrouter"}):
            os.environ.pop("OPENROUTER_API_KEY", None)
            with self.assertRaisesRegex(RuntimeError, "not configured"):
                active_provider()


if __name__ == "__main__":
    unittest.main()
