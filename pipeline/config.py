"""Central configuration and binary discovery for the 1-Prompt Educational Video Pipeline."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

WORKSPACE_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = WORKSPACE_DIR / "models"
ASSETS_DIR = WORKSPACE_DIR / "assets"
PROJECTS_DIR = WORKSPACE_DIR / "projects"
CREDENTIALS_DIR = WORKSPACE_DIR / "credentials"

# Video specification: 9:16 Vertical HD @ True 60 FPS (YouTube Shorts / TikTok / Reels up to 180s)
VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
VIDEO_FPS = 60

# Default target languages for automatic translated YouTube subtitle (.srt) tracks
DEFAULT_SUBTITLE_LANGUAGES = {
    "es": "Spanish",
    "pt": "Portuguese",
    "fr": "French",
    "de": "German",
    "id": "Indonesian",
    "hi": "Hindi",
    "ja": "Japanese",
    "th": "Thai",
}


def find_ffmpeg() -> str:
    """Locate ffmpeg.exe on PATH or in WinGet local packages."""
    path_bin = shutil.which("ffmpeg")
    if path_bin:
        return path_bin

    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if local_appdata:
        winget_dir = Path(local_appdata) / "Microsoft" / "WinGet" / "Packages"
        if winget_dir.exists():
            matches = list(winget_dir.rglob("ffmpeg.exe"))
            if matches:
                return str(matches[0])

        winget_links = Path(local_appdata) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
        if winget_links.exists():
            return str(winget_links)

    raise FileNotFoundError(
        "ffmpeg.exe not found. Install via: winget install --id Gyan.FFmpeg.Essentials --scope user"
    )


def find_ffprobe() -> str:
    """Locate ffprobe.exe next to ffmpeg.exe or on PATH."""
    path_bin = shutil.which("ffprobe")
    if path_bin:
        return path_bin

    ffmpeg_path = Path(find_ffmpeg())
    candidate = ffmpeg_path.with_name("ffprobe.exe")
    if candidate.exists():
        return str(candidate)

    raise FileNotFoundError("ffprobe.exe not found alongside ffmpeg.exe.")

