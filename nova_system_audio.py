"""Phase 2: record Windows speaker/headphone output through WASAPI loopback."""

from __future__ import annotations

import argparse
import array
import sys
import time
import wave
from datetime import datetime
from pathlib import Path

import pyaudiowpatch as pyaudio


CHUNK_MS = 100


def loopback_devices(audio: pyaudio.PyAudio) -> list[dict]:
    return list(audio.get_loopback_device_info_generator())


def list_devices(audio: pyaudio.PyAudio) -> None:
    devices = loopback_devices(audio)
    if not devices:
        print("No WASAPI loopback devices found.", file=sys.stderr)
        return
    for device in devices:
        print(
            f"{device['index']}: {device['name']} "
            f"({device['maxInputChannels']} channels, "
            f"{int(device['defaultSampleRate'])} Hz)"
        )


def select_device(audio: pyaudio.PyAudio, index: int | None) -> dict:
    devices = loopback_devices(audio)
    if index is not None:
        for device in devices:
            if int(device["index"]) == index:
                return device
        raise ValueError(f"Device {index} is not a WASAPI loopback device. Run with --list-devices.")

    try:
        default = audio.get_default_wasapi_loopback()
    except (OSError, IOError):
        default = None
    if default:
        return default
    raise RuntimeError("No default WASAPI loopback device found. Run with --list-devices.")


def capture(output: Path, device_index: int | None = None, duration: float | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with pyaudio.PyAudio() as audio:
        device = select_device(audio, device_index)
        channels = min(int(device["maxInputChannels"]), 2)
        rate = int(device["defaultSampleRate"])
        frames_per_block = max(1, rate * CHUNK_MS // 1_000)

        print(f"Recording system audio from {device['name']} to {output}.")
        if duration is None:
            print("Play audio through this output, then press Ctrl+C to stop.")
        else:
            print(f"Play audio through this output now; capture ends in {duration:g} seconds.")
        stream = audio.open(
            format=pyaudio.paInt16,
            channels=channels,
            rate=rate,
            input=True,
            input_device_index=int(device["index"]),
            frames_per_buffer=frames_per_block,
        )
        chunks_read = 0
        frames_read = 0
        peak_sample = 0
        try:
            with wave.open(str(output), "wb") as wav:
                wav.setnchannels(channels)
                wav.setsampwidth(audio.get_sample_size(pyaudio.paInt16))
                wav.setframerate(rate)
                deadline = time.monotonic() + duration if duration is not None else None
                while deadline is None or time.monotonic() < deadline:
                    data = stream.read(frames_per_block, exception_on_overflow=False)
                    chunks_read += 1
                    frames_read += frames_per_block
                    pcm = array.array("h")
                    pcm.frombytes(data)
                    if pcm:
                        peak_sample = max(peak_sample, max(map(abs, pcm)))
                    wav.writeframes(data)
        except KeyboardInterrupt:
            print()
        finally:
            stream.stop_stream()
            stream.close()
            print(f"Saved recording: {output}")
            seconds = frames_read / rate
            print(
                f"Audio blocks read: {chunks_read}, received: {seconds:.1f}s, "
                f"peak level: {peak_sample}/32768"
            )
            if peak_sample < 100:
                print(
                    "No audible signal detected. Check Windows Settings > System > Sound > Output, "
                    "then record from the matching loopback device while audio is playing."
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="NOVA AI system audio capture (Phase 2)")
    parser.add_argument("--list-devices", action="store_true", help="list WASAPI loopback devices")
    parser.add_argument("--device", type=int, help="loopback device index from --list-devices")
    parser.add_argument("--output", type=Path, help="output WAV path")
    parser.add_argument("--duration", type=float, help="stop automatically after this many seconds")
    args = parser.parse_args()
    if args.duration is not None and args.duration <= 0:
        parser.error("--duration must be greater than zero")

    with pyaudio.PyAudio() as audio:
        if args.list_devices:
            list_devices(audio)
            return

    output = args.output or Path("recordings") / f"system-{datetime.now():%Y%m%d-%H%M%S}.wav"
    capture(output, args.device, args.duration)


if __name__ == "__main__":
    main()
