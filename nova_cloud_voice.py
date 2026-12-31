"""Optional ElevenLabs voice integration. Requests are made only on user action."""
import json
import os
import re
import secrets
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from nova_paths import DATA_DIR
from nova_llm import privacy_mode_active

CONFIG = DATA_DIR / "voice.json"
BASE = "https://api.elevenlabs.io/v1"


def api_key():
    if privacy_mode_active():
        raise ValueError("Privacy Mode permits local speech only")
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise ValueError("Set ELEVENLABS_API_KEY in the local .env file first")
    return key


def valid_voice_id(value):
    if not re.fullmatch(r"[A-Za-z0-9]{8,80}", value):
        raise ValueError("Enter a valid ElevenLabs voice ID")
    return value


def saved_voice():
    try:
        return valid_voice_id(json.loads(CONFIG.read_text(encoding="utf-8"))["voice_id"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def save_voice(value):
    value = valid_voice_id(value.strip())
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({"voice_id": value}), encoding="utf-8")


def request_bytes(request):
    try:
        with urlopen(request, timeout=45) as response:
            data = response.read(20 * 1024 * 1024 + 1)
            if len(data) > 20 * 1024 * 1024:
                raise ValueError("Voice response is too large")
            return data
    except HTTPError as exc:
        raise RuntimeError(f"ElevenLabs returned HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError("Could not reach ElevenLabs") from exc


def create_voice(name, path):
    key = api_key()
    path = Path(path)
    if path.suffix.lower() not in {".wav", ".mp3", ".m4a", ".ogg", ".flac"}:
        raise ValueError("Choose an audio sample")
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("Audio sample must be at most 20 MB")
    boundary = "nova" + secrets.token_hex(16)
    def field(key, value):
        return (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n").encode()
    body = field("name", name[:80])
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files[]\"; "
             f"filename=\"sample{path.suffix.lower()}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
    body += path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = Request(BASE + "/voices/add", data=body, method="POST",
                  headers={"xi-api-key": key, "Content-Type": "multipart/form-data; boundary=" + boundary})
    result = json.loads(request_bytes(req))
    if result.get("requires_verification"):
        raise ValueError("Complete voice verification in ElevenLabs before using this voice")
    return valid_voice_id(result["voice_id"])


def synthesize(text, voice):
    key = api_key()
    voice = valid_voice_id(voice)
    req = Request(BASE + "/text-to-speech/" + voice + "?output_format=pcm_16000",
                  data=json.dumps({"text": text[:6000], "model_id": "eleven_multilingual_v2"}).encode(),
                  method="POST", headers={"xi-api-key": key, "Content-Type": "application/json"})
    return request_bytes(req)
