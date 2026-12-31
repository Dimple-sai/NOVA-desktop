"""Live microphone transcription in short windows with Faster Whisper."""

from __future__ import annotations

import argparse
import queue
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import sounddevice as sd
from nova_whisper import load_whisper_model as WhisperModel
from nova_privacy import load_settings as load_privacy_settings, redact_transcript, write_protected_text


SAMPLE_RATE = 16_000
CHANNELS = 1
BLOCK_MS = 100
WINDOW_SECONDS = 5
BLOCK_FRAMES = SAMPLE_RATE * BLOCK_MS // 1_000


def main() -> None:
    parser = argparse.ArgumentParser(description="Live NOVA microphone transcription")
    parser.add_argument("--device", type=int, help="microphone index from nova_audio.py --list-devices")
    parser.add_argument("--model", default="base", help="Whisper model (default: base, multilingual)")
    parser.add_argument("--language", default=None, help="language code such as en or hi; auto-detect by default")
    parser.add_argument("--threads", type=int, default=4, help="CPU threads (default: 4)")
    parser.add_argument("--output", type=Path, help="also save recognized windows; encrypted in Privacy Mode")
    args = parser.parse_args()
    privacy = load_privacy_settings()
    privacy_mode = bool(privacy["privacy_mode"])
    if args.threads < 1:
        parser.error("--threads must be at least 1")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if privacy_mode:
            write_protected_text(args.output, "")
        else:
            args.output.write_text("", encoding="utf-8")

    print(f"Loading {args.model} on CPU (int8). The first run downloads the model if needed.")
    model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=args.threads)
    audio_blocks: queue.Queue[np.ndarray] = queue.Queue(maxsize=100)
    dropped_blocks = 0

    def on_audio(indata, frames, timing, status) -> None:
        nonlocal dropped_blocks
        if status:
            print(f"Microphone warning: {status}", file=sys.stderr)
        try:
            audio_blocks.put_nowait(indata[:, 0].copy())
        except queue.Full:
            dropped_blocks += 1

    window: list[np.ndarray] = []
    buffered_frames = 0
    window_frames = SAMPLE_RATE * WINDOW_SECONDS
    elapsed_seconds = 0.0
    transcript_lines: list[str] = []

    def transcribe_window(samples: np.ndarray) -> None:
        nonlocal elapsed_seconds
        start = elapsed_seconds
        elapsed_seconds += len(samples) / SAMPLE_RATE
        segments, info = model.transcribe(
            samples,
            language=args.language,
            beam_size=1,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        if privacy_mode and privacy["redact_transcript"]:
            text = redact_transcript(text)
        if text:
            end = elapsed_seconds
            line = f"[{timedelta(seconds=int(start))}–{timedelta(seconds=int(end))}] {text}"
            print(line, flush=True)
            transcript_lines.append(line)
            if args.output:
                if privacy_mode:
                    write_protected_text(args.output, "\n".join(transcript_lines) + "\n")
                else:
                    with args.output.open("a", encoding="utf-8") as transcript_file:
                        transcript_file.write(line + "\n")
        else:
            print(f"[{timedelta(seconds=int(start))}–{timedelta(seconds=int(elapsed_seconds))}] (no speech)", flush=True)

    print(f"Listening on microphone device {args.device if args.device is not None else 'default'}.")
    print(f"Speak naturally; NOVA transcribes about every {WINDOW_SECONDS} seconds. Press Ctrl+C to stop.")
    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            blocksize=BLOCK_FRAMES,
            device=args.device,
            channels=CHANNELS,
            dtype="float32",
            callback=on_audio,
        ):
            while True:
                try:
                    block = audio_blocks.get(timeout=0.5)
                except queue.Empty:
                    continue
                window.append(block)
                buffered_frames += len(block)
                if buffered_frames >= window_frames:
                    samples = np.concatenate(window)[:window_frames]
                    window.clear()
                    buffered_frames = 0
                    transcribe_window(samples)
    except KeyboardInterrupt:
        print("\nStopping live transcription.")

    # Process any queued audio and the final partial window after capture stops.
    while True:
        try:
            block = audio_blocks.get_nowait()
        except queue.Empty:
            break
        window.append(block)
        buffered_frames += len(block)
    if buffered_frames >= SAMPLE_RATE:
        transcribe_window(np.concatenate(window))
    if dropped_blocks:
        print(f"Warning: dropped {dropped_blocks} audio blocks while transcription was busy.")
    if args.output:
        print(f"Transcript saved to {args.output}")


if __name__ == "__main__":
    main()
