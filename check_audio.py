"""Check local capture levels without saving or uploading audio."""
import argparse
import json
import threading
import time

import numpy as np
import pyaudiowpatch as pyaudio
import sounddevice as sd

from nova_audio_mix import resample_mono
from nova_session import find_loopback_device, microphone_rate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=4)
    parser.add_argument("--mic-device", type=int)
    parser.add_argument("--system-device", type=int)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 30:
        parser.error("--seconds must be between 1 and 30")
    stats = {source: {"blocks": 0, "frames": 0, "energy": 0.0, "peak": 0.0}
             for source in ("microphone", "system")}
    errors = []
    lock = threading.Lock()
    stop = threading.Event()

    def measure(source, samples):
        samples = np.asarray(samples, dtype=np.float64).reshape(-1)
        if not len(samples):
            return
        with lock:
            entry = stats[source]
            entry["blocks"] += 1
            entry["frames"] += len(samples)
            entry["energy"] += float(np.dot(samples, samples))
            entry["peak"] = max(entry["peak"], float(np.max(np.abs(samples))))

    def mic_callback(data, frames, timing, status):
        if status:
            errors.append(f"Microphone status: {status}")
        measure("microphone", resample_mono(data[:, 0], rate))

    mic = audio = stream = thread = None
    try:
        try:
            rate = microphone_rate(args.mic_device)
            mic = sd.InputStream(device=args.mic_device, samplerate=rate, channels=1,
                                 dtype="float32", blocksize=rate // 10, callback=mic_callback)
            mic.start()
        except Exception as exc:
            errors.append(f"Microphone: {exc}")
        try:
            audio = pyaudio.PyAudio()
            device = find_loopback_device(audio, args.system_device)
            channels = min(2, int(device["maxInputChannels"]))
            rate_system = int(device["defaultSampleRate"])
            frames = rate_system // 10
            stream = audio.open(format=pyaudio.paInt16, channels=channels, rate=rate_system,
                                input=True, input_device_index=int(device["index"]),
                                frames_per_buffer=frames)

            def capture():
                while not stop.is_set():
                    try:
                        raw = stream.read(frames, exception_on_overflow=False)
                        pcm = np.frombuffer(raw, dtype=np.int16).reshape(-1, channels)
                        measure("system", resample_mono(pcm.mean(axis=1) / 32768, rate_system))
                    except Exception as exc:
                        if not stop.is_set():
                            errors.append(f"System capture: {exc}")
                        return

            thread = threading.Thread(target=capture, daemon=True)
            thread.start()
        except Exception as exc:
            errors.append(f"System audio: {exc}")
        time.sleep(args.seconds)
    finally:
        stop.set()
        if mic is not None:
            mic.close()
        if stream is not None:
            stream.stop_stream()
            if thread:
                thread.join(timeout=2)
            stream.close()
        if audio is not None:
            audio.terminate()
    for entry in stats.values():
        entry["rms"] = round((entry.pop("energy") / max(1, entry["frames"])) ** 0.5, 5)
        entry["peak"] = round(entry["peak"], 5)
    print(json.dumps({"sources": stats, "errors": errors}, indent=2))
    return int(bool(errors) or any(not entry["blocks"] for entry in stats.values()))


if __name__ == "__main__":
    raise SystemExit(main())
