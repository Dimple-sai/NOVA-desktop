"""Groq transcription and speech segmentation for continuous audio capture."""
import io
import json
import os
import time
from collections import deque
from email.utils import parsedate_to_datetime
import uuid
import wave
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import numpy as np

GROQ_TRANSCRIPTION_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
SAMPLE_RATE = 16000


class SpeechSegments:
    """Collect speech until a pause or a maximum length, retaining a short lead-in."""

    def __init__(self, silence_seconds=0.5, max_seconds=8.0):
        self.parts = []
        self.lead = []
        self.frames = 0
        self.silence = 0
        self.noise_floor = 0.00015
        self.level_history = deque(maxlen=20)
        self.silence_frames = int(silence_seconds * SAMPLE_RATE)
        self.max_frames = int(max_seconds * SAMPLE_RATE)

    def push(self, block):
        block = np.asarray(block, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(block * block))) if len(block) else 0.0
        self.level_history.append(rms)
        if len(self.level_history) >= 5:
            # Estimate background from the quieter blocks, including during speech.
            floor = float(np.percentile(self.level_history, 20))
            self.noise_floor = 0.85 * self.noise_floor + 0.15 * floor
        threshold = max(0.0004, min(0.004, self.noise_floor * 1.7))
        voiced = rms >= threshold
        if not self.parts:
            if not voiced:
                self.lead = (self.lead + [block])[-3:]
                return None
            self.parts = self.lead + [block]
            self.frames = sum(len(part) for part in self.parts)
            self.lead = []
        else:
            self.parts.append(block)
            self.frames += len(block)
        self.silence = 0 if voiced else self.silence + len(block)
        if self.silence >= self.silence_frames or self.frames >= self.max_frames:
            return self.flush()
        return None

    def flush(self):
        result = np.concatenate(self.parts) if self.parts else None
        self.parts, self.lead = [], []
        self.frames = self.silence = 0
        return result


class GroqRateLimitError(RuntimeError):
    def __init__(self, seconds, notify=True):
        self.notify = notify
        super().__init__(f"Groq audio rate limit reached. Pausing requests for about {seconds:.0f}s. "
                         "Check your Groq project limits if this persists.")


def retry_delay(value, fallback):
    try:
        return max(1.0, float(value))
    except (TypeError, ValueError):
        try:
            return max(1.0, parsedate_to_datetime(value).timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return fallback


class GroqTranscriber:
    def __init__(self, api_key, stop_event=None):
        self.api_key = api_key
        self.stop_event = stop_event
        self.next_request = 0.0
        self.rate_hits = 0
        self.limit_reported = False

    def transcribe(self, samples, language=None, **_kwargs):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(SAMPLE_RATE)
            wav.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
        boundary = "nova-" + uuid.uuid4().hex
        fields = {"model": "whisper-large-v3-turbo", "response_format": "json"}
        if language:
            fields["language"] = language
        body = bytearray()
        for name, value in fields.items():
            body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="speech.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode())
        body.extend(audio.getvalue())
        body.extend(f"\r\n--{boundary}--\r\n".encode())
        request = Request(GROQ_TRANSCRIPTION_URL, data=bytes(body), headers={
            "Authorization": "Bearer " + self.api_key,
            "Content-Type": "multipart/form-data; boundary=" + boundary,
            "User-Agent": "NOVA/1.0",
        }, method="POST")
        for attempt in range(3):
            remaining = self.next_request - time.monotonic()
            if remaining > 0:
                notify = not self.limit_reported
                self.limit_reported = True
                raise GroqRateLimitError(remaining, notify)
            try:
                with urlopen(request, timeout=60) as response:
                    text = json.load(response).get("text", "").strip()
                self.rate_hits = 0
                self.limit_reported = False
                break
            except HTTPError as exc:
                if exc.code != 429:
                    raise RuntimeError(f"Groq transcription returned HTTP {exc.code}. Check your API configuration.") from exc
                self.rate_hits += 1
                delay = retry_delay(exc.headers.get("Retry-After") if exc.headers else None,
                                    min(60.0, 2.0 ** min(self.rate_hits, 6)))
                self.next_request = time.monotonic() + delay
                if attempt < 2 and delay <= 8:
                    stopped = self.stop_event.wait(delay) if self.stop_event else False
                    if self.stop_event is None:
                        time.sleep(delay)
                    if stopped:
                        raise GroqRateLimitError(delay, False) from exc
                    continue
                self.limit_reported = True
                raise GroqRateLimitError(delay) from exc
            except URLError as exc:
                raise RuntimeError(f"Cannot reach Groq transcription: {exc.reason}") from exc
        return ([SimpleNamespace(text=text)] if text else []), None


def groq_stt_key():
    from nova_llm import privacy_mode_active
    if privacy_mode_active():
        return ""
    return os.environ.get("GROQ_API_KEY", "").strip()
