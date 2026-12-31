import unittest
from unittest.mock import patch

from nova_question_ai import analyze_speech_batch


class ContextualQuestionAnalysisTests(unittest.TestCase):
    def test_streams_answer_without_protocol_prefix(self):
        tokens = []

        def chat(messages, model, **kwargs):
            for token in ("ANS", "WER: A Python ", "list stores items in order."):
                kwargs["on_token"](token)
            return "ANSWER: A Python list stores items in order."

        with patch("nova_question_ai.chat_ollama", side_effect=chat):
            result = analyze_speech_batch("What is a Python list?", "", "local",
                                          on_answer_token=tokens.append)
        self.assertEqual(result, "A Python list stores items in order.")
        self.assertEqual("".join(tokens), result)

    def setUp(self):
        provider = patch("nova_question_ai.active_provider", return_value="local")
        provider.start()
        self.addCleanup(provider.stop)

    def test_every_new_transcript_batch_is_sent_with_context(self):
        with patch("nova_question_ai.chat_ollama", return_value="NO_ANSWER") as chat:
            result = analyze_speech_batch(
                "Today we reviewed the launch date.",
                "Earlier we discussed the project timeline.",
                "local-model",
            )
        self.assertIsNone(result)
        messages = chat.call_args.args[0]
        self.assertIn("say aloud naturally", messages[0]["content"])
        self.assertIn("first person", messages[0]["content"])
        self.assertIn("Today we reviewed the launch date.", messages[1]["content"])
        self.assertIn("Earlier we discussed the project timeline.", messages[1]["content"])

    def test_llm_answer_is_returned_without_the_protocol_prefix(self):
        with patch("nova_question_ai.chat_ollama", return_value="ANSWER: We should review the schedule."):
            result = analyze_speech_batch(
                "Could we review the schedule?", "The team discussed dates.", "local-model"
            )
        self.assertEqual(result, "We should review the schedule.")

    def test_statement_cannot_trigger_an_answer(self):
        with patch("nova_question_ai.chat_ollama", return_value="ANSWER: The meeting is at noon."):
            self.assertIsNone(analyze_speech_batch("The meeting is at noon.", "", "local-model"))

    def test_direct_request_is_accepted(self):
        with patch("nova_question_ai.chat_ollama", return_value="ANSWER: A list stores items in order."):
            self.assertEqual(analyze_speech_batch("Explain a Python list.", "", "local-model"),
                             "A list stores items in order.")

    def test_protocol_echo_is_never_displayed(self):
        with patch("nova_question_ai.chat_ollama", return_value=(
            "ANSWER: followed by a concise, useful response. NEW SPEECH TO ANALYZE:"
        )):
            self.assertIsNone(analyze_speech_batch("A short update.", "", "local-model"))

    def test_repeated_speech_is_not_an_answer(self):
        with patch("nova_question_ai.chat_ollama", return_value="ANSWER: What is a list?"):
            self.assertIsNone(analyze_speech_batch("What is a list?", "", "local-model"))

    def test_unstructured_model_output_is_not_shown_as_an_answer(self):
        with patch("nova_question_ai.chat_ollama", return_value="This sounds like a meeting update."):
            result = analyze_speech_batch("We finished the update.", "", "local-model")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
