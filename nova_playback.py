"""Play an encrypted NOVA session audio archive locally."""
import argparse
import json
import sys
import threading
import sounddevice as sd
from nova_audio_archive import RATE, read_audio_chunks
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", type=Path, required=True)
    args = parser.parse_args()
    stop = threading.Event()
    def listen():
        for line in sys.stdin:
            if line.strip() == "/quit":
                stop.set()
                return
    threading.Thread(target=listen, daemon=True).start()
    try:
        with sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16") as stream:
            for chunk in read_audio_chunks(args.file):
                if stop.is_set():
                    break
                # Small writes make stopping responsive.
                for i in range(0, len(chunk), RATE // 5 * 2):
                    if stop.is_set():
                        break
                    stream.write(chunk[i:i + RATE // 5 * 2])
    except Exception as exc:
        print("@NOVA_ERROR " + json.dumps("Playback failed: " + str(exc)), flush=True)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
