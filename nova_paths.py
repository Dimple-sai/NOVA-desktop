"""Application data locations for source and portable Windows builds."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = (
    Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "NOVA"
    if getattr(sys, "frozen", False) else ROOT / "recordings"
)
