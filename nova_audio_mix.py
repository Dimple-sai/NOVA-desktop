"""Combine independently captured microphone and loopback audio at 16 kHz."""
import threading
import numpy as np


def resample_mono(samples, source_rate, target_rate=16000):
    """Convert one capture block to the transcription sample rate."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not len(samples) or source_rate == target_rate:
        return samples.copy()
    count = max(1, round(len(samples) * target_rate / source_rate))
    positions = np.arange(count, dtype=np.float64) * source_rate / target_rate
    return np.interp(positions, np.arange(len(samples)), samples).astype(np.float32)


def amplify_quiet_speech(samples):
    """Raise quiet microphone audio for recognition with bounded gain and headroom."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not len(samples):
        return samples.copy()
    rms = float(np.sqrt(np.mean(samples * samples)))
    peak = float(np.max(np.abs(samples)))
    if rms < 0.00005 or peak == 0:
        return samples.copy()
    gain = min(60.0, max(1.0, 0.035 / rms), 0.95 / peak)
    return (samples * gain).astype(np.float32)


class AudioMixer:
    def __init__(self, block_frames=1600, max_blocks=5):
        self.block_frames = block_frames
        self.capacity = block_frames * max_blocks
        self.buffers = {"mic": np.empty(0, dtype=np.float32), "system": np.empty(0, dtype=np.float32)}
        self.lock = threading.Lock()

    def push(self, source, samples):
        samples = np.asarray(samples, dtype=np.float32).reshape(-1)
        with self.lock:
            self.buffers[source] = np.concatenate((self.buffers[source], samples))[-self.capacity:]

    def next_block(self):
        with self.lock:
            ready = [key for key, value in self.buffers.items() if len(value) >= self.block_frames]
            if not ready:
                return None
            result = np.zeros(self.block_frames, dtype=np.float32)
            for key in ready:
                result += self.buffers[key][:self.block_frames]
                self.buffers[key] = self.buffers[key][self.block_frames:]
        # Leave headroom when both speakers are active.
        if len(ready) > 1:
            result *= 0.7
        return np.clip(result, -1, 1)

    def clear(self):
        with self.lock:
            for key in self.buffers:
                self.buffers[key] = np.empty(0, dtype=np.float32)
