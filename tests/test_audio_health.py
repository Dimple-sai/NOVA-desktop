import unittest
from unittest.mock import patch

import numpy as np

from nova_audio_mix import resample_mono, amplify_quiet_speech
from nova_groq_stt import SpeechSegments
from nova_session import microphone_rate


class AudioHealthTests(unittest.TestCase):
    def test_stationary_background_does_not_keep_triggering(self):
        segments = SpeechSegments()
        background = np.full(1600, 0.00054, dtype=np.float32)
        for _ in range(30):
            segments.push(background)
        segments.flush()
        self.assertIsNone(segments.push(background))
        self.assertIsNone(segments.flush())
        segments.push(np.full(1600, 0.002, dtype=np.float32))
        self.assertIsNotNone(segments.flush())

    def test_quiet_microphone_is_amplified_without_clipping(self):
        quiet = np.full(1600, 0.0008, dtype=np.float32)
        boosted = amplify_quiet_speech(quiet)
        self.assertGreater(float(boosted[0]), float(quiet[0]) * 10)
        self.assertLessEqual(float(np.max(np.abs(boosted))), 0.95)
        np.testing.assert_array_equal(amplify_quiet_speech(np.zeros(1600)), np.zeros(1600))

    def test_very_quiet_speech_triggers_segmentation(self):
        segments = SpeechSegments()
        segments.push(np.full(1600, 0.0008, dtype=np.float32))
        result = None
        for _ in range(5):
            result = segments.push(np.zeros(1600, dtype=np.float32))
        self.assertIsNotNone(result)

    def test_resampling_preserves_duration_and_channels(self):
        source = np.full(4800, 0.25, dtype=np.float32)
        converted = resample_mono(source, 48000)
        self.assertEqual(len(converted), 1600)
        np.testing.assert_allclose(converted, 0.25)
        self.assertEqual(len(resample_mono([], 44100)), 0)

    def test_microphone_uses_native_rate_when_16k_is_unsupported(self):
        import sounddevice as sd
        with patch.object(sd, "check_input_settings", side_effect=[sd.PortAudioError("rate"), None]), \
             patch.object(sd, "query_devices", return_value={"default_samplerate": 48000}):
            self.assertEqual(microphone_rate(3), 48000)

    def test_quiet_speech_is_segmented_without_transcribing_silence(self):
        segments = SpeechSegments()
        silence = np.zeros(1600, dtype=np.float32)
        quiet = np.full(1600, 0.004, dtype=np.float32)
        self.assertIsNone(segments.push(silence))
        self.assertIsNone(segments.push(quiet))
        result = None
        for _ in range(5):
            result = segments.push(silence)
        self.assertIsNotNone(result)
        self.assertIsNone(segments.flush())
