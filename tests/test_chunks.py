import unittest
from nova_chunks import transcript_chunks


class ChunkTests(unittest.TestCase):
    def test_preserves_all_words_in_order(self):
        source = "alpha beta\ngamma delta epsilon zeta"
        chunks = transcript_chunks(source, 12)
        self.assertEqual(" ".join(" ".join(chunks).split()), " ".join(source.split()))
        self.assertTrue(all(len(chunk) <= 12 for chunk in chunks))

    def test_rejects_invalid_limit(self):
        with self.assertRaises(ValueError):
            transcript_chunks("text", 0)
