"""Capture a short, explicit microphone dictation and transcribe it offline."""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import sounddevice as sd
from nova_whisper import load_whisper_model as WhisperModel
from nova_session import microphone_rate
from nova_audio_mix import resample_mono, amplify_quiet_speech


def main() -> None:
    parser = argparse.ArgumentParser(description="Transcribe a short microphone dictation")
    parser.add_argument("--device", type=int)
    parser.add_argument("--language", default=None)
    parser.add_argument("--duration", type=int, default=8)
    parser.add_argument("--model", default="small")
    parser.add_argument("--ui-protocol", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 2 <= args.duration <= 60:
        parser.error("--duration must be between 2 and 60 seconds")
    try:
        rate = microphone_rate(args.device)
        samples = sd.rec(args.duration * rate, samplerate=rate, channels=1,
                         dtype="float32", device=args.device, blocking=True).reshape(-1)
        samples = amplify_quiet_speech(resample_mono(samples, rate))
        model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=4)
        segments, _ = model.transcribe(samples, language=args.language, beam_size=1, vad_filter=True)
        text = " ".join(segment.text.strip() for segment in segments).strip()
        if not text:
            raise RuntimeError("No speech detected. Check the selected microphone and try again.")
        if args.ui_protocol:
            print("@NOVA_BEGIN", flush=True)
            print("@NOVA_TOKEN " + json.dumps("Dictation: " + text, ensure_ascii=False), flush=True)
            print("@NOVA_END", flush=True)
        else:
            print(text)
    except Exception as exc:
        message = f"Dictation failed: {exc}"
        if args.ui_protocol:
            print("@NOVA_ERROR " + json.dumps(message, ensure_ascii=False), flush=True)
        else:
            print(message, file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
