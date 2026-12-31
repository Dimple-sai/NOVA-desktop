import unittest
import numpy as np
from nova_audio_mix import AudioMixer


class AudioMixerTests(unittest.TestCase):
    def test_combines_both_sources_without_doubling_duration(self):
        mixer = AudioMixer(block_frames=4)
        mixer.push("mic", np.full(4, 0.4))
        mixer.push("system", np.full(4, 0.5))
        np.testing.assert_allclose(mixer.next_block(), np.full(4, 0.63), atol=1e-6)
        self.assertIsNone(mixer.next_block())

    def test_one_source_and_pause(self):
        mixer = AudioMixer(block_frames=4)
        mixer.push("mic", [0.1, 0.2])
        self.assertIsNone(mixer.next_block())
        mixer.push("mic", [0.3, 0.4])
        np.testing.assert_allclose(mixer.next_block(), [0.1, 0.2, 0.3, 0.4])
        mixer.push("system", [1, 1, 1, 1])
        mixer.clear()
        self.assertIsNone(mixer.next_block())

    def test_buffer_is_bounded_and_clipped(self):
        mixer = AudioMixer(block_frames=4, max_blocks=2)
        mixer.push("mic", np.ones(100))
        mixer.push("system", np.ones(100))
        self.assertEqual(len(mixer.buffers["mic"]), 8)
        self.assertTrue(np.all(mixer.next_block() <= 1))
