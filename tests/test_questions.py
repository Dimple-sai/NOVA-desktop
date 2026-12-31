import unittest

from nova_questions import is_complete_question, is_duplicate_question, is_question_fragment, normalize_question


class QuestionDetectionTests(unittest.TestCase):
    def test_waits_for_complete_question(self):
        self.assertFalse(is_complete_question("What is"))
        self.assertFalse(is_complete_question("What is the"))
        self.assertTrue(is_complete_question("What is photosynthesis?"))
        self.assertTrue(is_complete_question("How do plants make food?"))
        self.assertTrue(is_complete_question("What do you think"))
        self.assertTrue(is_question_fragment("What is the"))
        self.assertFalse(is_question_fragment("What is photosynthesis?"))

    def test_normalization_and_duplicate_detection(self):
        self.assertEqual(normalize_question("What's this?"), "what's this")
        self.assertTrue(is_duplicate_question("What is photosynthesis?", ["What is photosynthesis"] ))
        self.assertFalse(is_duplicate_question("What is a neuron?", ["What is photosynthesis?"]))


if __name__ == "__main__":
    unittest.main()
