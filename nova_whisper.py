"""Load Whisper from a complete local snapshot and repair an empty model file."""

from pathlib import Path

from faster_whisper import WhisperModel
from faster_whisper.utils import _MODELS, download_model
from huggingface_hub import hf_hub_download


def load_whisper_model(model_name: str, **kwargs):
    try:
        return _load_whisper_model(model_name, **kwargs)
    except Exception as exc:
        if model_name != "small" or isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        print(f"Whisper Small could not load ({exc}). Trying Whisper Base.", flush=True)
        return _load_whisper_model("base", **kwargs)


def _load_whisper_model(model_name: str, **kwargs):
    local_path = Path(model_name).expanduser()
    if local_path.is_dir():
        snapshot = local_path
    else:
        try:
            snapshot = Path(download_model(model_name, local_files_only=True))
        except (OSError, ValueError):
            snapshot = None
        if snapshot is None or not all((snapshot / name).is_file() for name in ("config.json", "tokenizer.json", "model.bin")):
            snapshot = Path(download_model(model_name))

    model_file = snapshot / "model.bin"
    if not model_file.is_file() or model_file.stat().st_size == 0:
        repo_id = _MODELS.get(model_name, model_name if "/" in model_name else None)
        if local_path.is_dir() or not repo_id:
            raise RuntimeError(f"Whisper model.bin is missing or empty in {snapshot}.")
        try:
            hf_hub_download(repo_id, "model.bin", revision=snapshot.name, force_download=True)
        except Exception as exc:
            raise RuntimeError("Could not repair the Whisper model download. Check your internet connection and try again.") from exc
        if not model_file.is_file() or model_file.stat().st_size == 0:
            raise RuntimeError("Whisper model.bin is still empty. Check your internet connection and available disk space.")

    return WhisperModel(str(snapshot), local_files_only=True, **kwargs)
