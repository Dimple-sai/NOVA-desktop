import unittest

from nova_transcript import append_transcript_window


class TranscriptStitchingTests(unittest.TestCase):
    def test_stitches_unfinished_sentence_and_extends_timestamp(self):
        lines = []
        first, merged = append_transcript_window(lines, "What is the", 0, 3)
        self.assertFalse(merged)
        second, merged = append_transcript_window(lines, "capital of France?", 3, 6)
        self.assertTrue(merged)
        self.assertEqual(len(lines), 1)
        self.assertIn("What is the capital of France?", second)
        self.assertTrue(second.startswith("[000.0s–006.0s]"))

    def test_keeps_complete_sentences_in_separate_lines(self):
        lines = ["[000.0s–003.0s] Hello there."]
        _, merged = append_transcript_window(lines, "How are you?", 3, 6)
        self.assertFalse(merged)
        self.assertEqual(len(lines), 2)


if __name__ == "__main__":
    unittest.main()
