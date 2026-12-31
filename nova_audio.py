"""Phase 1: capture microphone audio in small real-time blocks and save a WAV."""

from __future__ import annotations

import argparse
import queue
import sys
import wave
from datetime import datetime
from pathlib import Path

import sounddevice as sd


SAMPLE_RATE = 16_000
CHANNELS = 1
BLOCK_MS = 100
BLOCK_FRAMES = SAMPLE_RATE * BLOCK_MS // 1_000


def list_input_devices() -> None:
    """Print microphones and other available audio input devices."""
    for index, device in enumerate(sd.query_devices()):
        if device["max_input_channels"] > 0:
            print(f"{index}: {device['name']} ({device['max_input_channels']} input channels)")


def capture(output: Path, device: int | None = None) -> None:
    """Capture mono 16 kHz audio until Ctrl+C and write 16-bit PCM WAV."""
    blocks: queue.Queue[bytes] = queue.Queue(maxsize=100)

    def on_audio(indata, frames, timing, status) -> None:
        if status:
            print(f"Audio warning: {status}", file=sys.stderr)
        # SoundDevice supplies float samples in roughly [-1, 1]. Convert to
        # signed 16-bit PCM here, keeping disk I/O out of the audio callback.
        pcm = (indata[:, 0].clip(-1, 1) * 32767).astype("<i2").tobytes()
        try:
            blocks.put_nowait(pcm)
        except queue.Full:
            print("Audio buffer full; dropping a block", file=sys.stderr)

    output.parent.mkdir(parents=True, exist_ok=True)
    print(f"Recording microphone to {output}. Press Ctrl+C to stop.")
    try:
        with wave.open(str(output), "wb") as wav:
            wav.setnchannels(CHANNELS)
            wav.setsampwidth(2)
            wav.setframerate(SAMPLE_RATE)
            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                blocksize=BLOCK_FRAMES,
                device=device,
                channels=CHANNELS,
                dtype="float32",
                callback=on_audio,
            ):
                while True:
                    wav.writeframes(blocks.get())
    except KeyboardInterrupt:
        print(f"\nSaved recording: {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description="NOVA AI microphone capture (Phase 1)")
    parser.add_argument("--list-devices", action="store_true", help="list input devices and exit")
    parser.add_argument("--device", type=int, help="input device index from --list-devices")
    parser.add_argument("--output", type=Path, help="output WAV path")
    args = parser.parse_args()

    if args.list_devices:
        list_input_devices()
        return
    output = args.output or Path("recordings") / f"mic-{datetime.now():%Y%m%d-%H%M%S}.wav"
    capture(output, args.device)


if __name__ == "__main__":
    main()
