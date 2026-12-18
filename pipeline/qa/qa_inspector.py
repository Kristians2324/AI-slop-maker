"""Automated Self-Check / QA Gate: FFprobe spec verification + 3x3 Visual Contact Sheet extraction."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from pipeline.config import VIDEO_HEIGHT, VIDEO_WIDTH, find_ffmpeg, find_ffprobe

_SUBPROC_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def run_automated_qa(
    video_path: Path,
    contact_sheet_path: Path,
    min_duration_sec: float = 55.0,
    max_duration_sec: float = 180.0,
) -> dict:
    """
    Verify video stream specs, audio presence, duration range (60-180s educational Shorts spec),
    non-black frames, and generate a 3x3 visual inspection contact sheet for multimodal agent review.
    """
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe()

    if not video_path.exists():
        raise FileNotFoundError(f"Master video missing: {video_path}")

    probe_res = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(video_path),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
        creationflags=_SUBPROC_FLAGS,
    )
    info = json.loads(probe_res.stdout)
    streams = info.get("streams", [])
    fmt = info.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration", 0.0))
    width = int(v_stream.get("width", 0)) if v_stream else 0
    height = int(v_stream.get("height", 0)) if v_stream else 0
    r_fps_raw = v_stream.get("r_frame_rate", "0/1") if v_stream else "0/1"
    num_f, den_f = (int(x) for x in r_fps_raw.split("/")) if "/" in r_fps_raw else (int(float(r_fps_raw)), 1)
    actual_fps = round(num_f / max(den_f, 1), 2)
    size_mb = round(video_path.stat().st_size / (1024 * 1024), 2)

    checks = {
        "has_video_stream": v_stream is not None,
        "has_audio_stream": a_stream is not None,
        "resolution_expected": (width == VIDEO_WIDTH and height == VIDEO_HEIGHT) or (width == VIDEO_HEIGHT and height == VIDEO_WIDTH),
        "width": width,
        "height": height,
        "fps": actual_fps,
        "smooth_60fps": actual_fps >= 59.0,
        "duration_in_range": (min_duration_sec <= duration <= max_duration_sec),
        "duration_sec": round(duration, 2),
        "file_size_mb": size_mb,
    }

    # Extract 9 evenly spaced frames across the timeline into a 3x3 contact sheet
    frames_dir = contact_sheet_path.parent / "_qa_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    contact_sheet_path.parent.mkdir(parents=True, exist_ok=True)

    cell_w, cell_h = (640, 360) if width > height else (360, 640)
    sheet = Image.new("RGB", (cell_w * 3, cell_h * 3), (12, 14, 20))
    draw = ImageDraw.Draw(sheet)

    non_black_frames = 0
    for idx in range(9):
        ts = max(0.3, min(duration - 0.3, duration * ((idx + 0.5) / 9.0)))
        f_path = frames_dir / f"qa_{idx:02d}.jpg"
        subprocess.run(
            [
                ffmpeg,
                "-nostdin",
                "-y",
                "-ss",
                f"{ts:.2f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-q:v",
                "3",
                str(f_path),
            ],
            stdin=subprocess.DEVNULL,
            check=True,
            capture_output=True,
            creationflags=_SUBPROC_FLAGS,
        )
        tile = Image.open(f_path).convert("RGB").resize((cell_w, cell_h), Image.Resampling.LANCZOS)
        # Check mean brightness to catch accidental black renders
        small = tile.resize((32, 32))
        pixels = list(small.getdata())
        avg_luma = sum((p[0] + p[1] + p[2]) / 3.0 for p in pixels) / len(pixels)
        if avg_luma > 8.0:
            non_black_frames += 1

        col = idx % 3
        row = idx // 3
        sheet.paste(tile, (col * cell_w, row * cell_h))
        draw.rectangle(
            [col * cell_w + 8, row * cell_h + 8, col * cell_w + 115, row * cell_h + 38],
            fill=(0, 0, 0),
        )
        draw.text((col * cell_w + 16, row * cell_h + 15), f"t = {ts:.1f}s", fill=(255, 230, 100))

    sheet.save(contact_sheet_path, "JPEG", quality=90)
    checks["all_frames_visible"] = non_black_frames == 9
    checks["passed"] = all(
        [
            checks["has_video_stream"],
            checks["has_audio_stream"],
            checks["resolution_expected"],
            checks["smooth_60fps"],
            checks["duration_in_range"],
            checks["all_frames_visible"],
        ]
    )
    checks["contact_sheet"] = str(contact_sheet_path)
    return checks
