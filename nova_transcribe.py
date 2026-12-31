"""Phase 3 starter: transcribe a captured WAV locally with Faster Whisper."""

from __future__ import annotations

import argparse
from pathlib import Path

from nova_whisper import load_whisper_model as WhisperModel
from nova_privacy import load_settings as load_privacy_settings, redact_transcript, write_protected_text


def main() -> None:
    parser = argparse.ArgumentParser(description="Transcribe a WAV locally with Faster Whisper")
    parser.add_argument("audio", type=Path, help="WAV recording created by NOVA audio capture")
    parser.add_argument("--model", default="base", help="Whisper model (default: base, multilingual)")
    parser.add_argument("--language", default=None, help="language code such as en or hi; auto-detect by default")
    parser.add_argument("--threads", type=int, default=4, help="CPU threads (default: 4)")
    parser.add_argument("--output", type=Path, help="save transcript; encrypted while Privacy Mode is enabled")
    parser.add_argument("--no-vad", action="store_true", help="disable voice activity filtering for diagnosis")
    args = parser.parse_args()
    privacy = load_privacy_settings()
    privacy_mode = bool(privacy["privacy_mode"])

    if not args.audio.is_file():
        parser.error(f"audio file not found: {args.audio}")
    if args.threads < 1:
        parser.error("--threads must be at least 1")

    print(f"Loading {args.model} on CPU (int8). First run downloads the model; later runs use the local cache.")
    model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=args.threads)
    segments, info = model.transcribe(
        str(args.audio),
        language=args.language,
        beam_size=1,
        vad_filter=not args.no_vad,
        vad_parameters={"min_silence_duration_ms": 500},
    )

    print(f"Detected language: {info.language} ({info.language_probability:.0%})\n")
    transcript_lines: list[str] = []
    for segment in segments:
        recognized = segment.text.strip()
        if privacy_mode and privacy["redact_transcript"]:
            recognized = redact_transcript(recognized)
        line = f"[{segment.start:6.2f}–{segment.end:6.2f}] {recognized}"
        print(line)
        transcript_lines.append(line)

    if not transcript_lines:
        print("No speech segments detected. Try a recording with clear spoken words.")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(transcript_lines) + "\n"
        if privacy_mode:
            write_protected_text(args.output, content)
        else:
            args.output.write_text(content, encoding="utf-8")
        print(f"\nTranscript saved to {args.output}")


if __name__ == "__main__":
    main()
