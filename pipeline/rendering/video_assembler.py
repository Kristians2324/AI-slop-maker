"""FFmpeg GPU Video Assembler, Audio Loudness Mixer (-14 LUFS), and Documentary Thumbnail Generator."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import List

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from pipeline.config import VIDEO_FPS, VIDEO_HEIGHT, VIDEO_WIDTH, find_ffmpeg, find_ffprobe

_SUBPROC_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape Windows drive colons and backslashes for FFmpeg libass subtitles/ass filter."""
    posix = path.resolve().as_posix()
    return posix.replace(":", r"\:").replace("'", r"\'")


def normalize_beat_clip(
    input_clip: Path,
    target_duration: float,
    output_clip: Path,
    badge_text: str = "",
    aspect: str = "9:16",
) -> Path:
    """
    Conform a rendered clip to 1080x1920 (9:16) or 1920x1080 (16:9) @ 60fps
    and stretch/trim cleanly to match the exact voiceover beat duration.
    Uses a zero-re-encode fast path when the raw 60 FPS beat clip already matches specs!
    """
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe()
    out_w, out_h = (1920, 1080) if aspect == "16:9" else (VIDEO_WIDTH, VIDEO_HEIGHT)
    src_mtime = round(input_clip.stat().st_mtime, 3)
    expected_meta = {
        "src_mtime": src_mtime,
        "target_duration": round(target_duration, 3),
        "aspect": aspect,
        "badge_text": badge_text,
    }

    # Probe source video stream & duration in one lightweight JSON call
    probe = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,profile,width,height,r_frame_rate,time_base:format=duration",
            "-of",
            "json",
            str(input_clip),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
        creationflags=_SUBPROC_FLAGS,
    )
    info = json.loads(probe.stdout or "{}")
    v_stream = (info.get("streams") or [{}])[0]
    src_dur = float((info.get("format") or {}).get("duration") or target_duration)
    src_w = int(v_stream.get("width") or 0)
    src_h = int(v_stream.get("height") or 0)
    r_fps = str(v_stream.get("r_frame_rate") or "0/1")
    num_f, den_f = (int(x) for x in r_fps.split("/")) if "/" in r_fps else (int(float(r_fps or 0)), 1)
    src_fps = num_f / max(den_f, 1)

    # Zero-re-encode fast path: clip is already exact resolution, 60 FPS H.264 High, unified timescale, and exact duration!
    if (
        not badge_text
        and v_stream.get("codec_name") == "h264"
        and v_stream.get("profile") == "High"
        and v_stream.get("time_base") == "1/15360"
        and src_w == out_w
        and src_h == out_h
        and 59.5 <= src_fps <= 60.5
        and abs(src_dur - target_duration) <= 0.04
    ):
        return input_clip

    output_clip.parent.mkdir(parents=True, exist_ok=True)
    meta_path = output_clip.with_suffix(".meta.json")
    if output_clip.exists() and output_clip.stat().st_size > 8192 and meta_path.exists():
        try:
            if json.loads(meta_path.read_text(encoding="utf-8")) == expected_meta:
                return output_clip
        except Exception:
            pass

    pts_factor = max(0.25, min(4.0, target_duration / max(src_dur, 0.1)))

    # Smooth 60 FPS output: preserve 1:1 native 60 FPS frames when clip already matches target duration!
    vf_parts = []
    if abs(pts_factor - 1.0) > 0.015:
        vf_parts.append(f"setpts={pts_factor:.5f}*PTS")
    vf_parts.extend([
        f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase",
        f"crop={out_w}:{out_h}",
        f"fps={VIDEO_FPS}",
    ])

    if badge_text:
        safe_badge = badge_text.replace(":", r"\:").replace("'", "")
        vf_parts.append(
            f"drawtext=font='Segoe UI Semibold':text='{safe_badge}':fontcolor=0xE6F4FF:fontsize=36:"
            f"box=1:boxcolor=0x0A121ECC:boxborderw=18:x=(w-text_w)/2:y=125:"
            f"enable='between(t,0.15,{max(0.5, target_duration - 0.15):.2f})'"
        )

    vf = ",".join(vf_parts)
    tmp_out = output_clip.with_suffix(".tmp.mp4")
    for enc_args in (
        ["-c:v", "h264_nvenc", "-preset", "p4", "-profile:v", "high", "-cq", "18"],
        ["-c:v", "libx264", "-preset", "fast", "-profile:v", "high", "-crf", "18"],
    ):
        cmd = [
            ffmpeg, "-nostdin", "-y", "-i", str(input_clip), "-t", f"{target_duration:.3f}",
            "-vf", vf, "-an", *enc_args, "-video_track_timescale", "15360", "-pix_fmt", "yuv420p", str(tmp_out),
        ]
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, creationflags=_SUBPROC_FLAGS)
        if res.returncode == 0 and tmp_out.exists():
            tmp_out.replace(output_clip)
            meta_path.write_text(json.dumps(expected_meta), encoding="utf-8")
            return output_clip
    raise RuntimeError(f"Failed to conform clip {input_clip.name}")


def assemble_master_video(
    beat_clips: List[Path],
    voiceover_wav: Path,
    bgm_wav: Path,
    captions_ass: Path,
    output_mp4: Path,
    sfx_wav: Path | None = None,
) -> Path:
    """
    Concatenate conformed visual beats, mix voiceover + ducked ambient score normalized to -14 LUFS,
    and burn in dynamic viral .ASS captions using NVIDIA NVENC (or libx264 fallback).
    """
    ffmpeg = find_ffmpeg()
    work_dir = output_mp4.parent / "_build"
    work_dir.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    # 1. Build FFmpeg concat manifest directly (streams straight into final NVENC pass — 0 intermediate GB disk copy!)
    concat_txt = work_dir / "concat_list.txt"
    concat_lines = [f"file '{c.resolve().as_posix()}'" for c in beat_clips]
    concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    # 2. Mix narration + subtle ambient score + optional documentary foley SFX & loudness-normalize to -14 LUFS
    mixed_audio = work_dir / "master_audio.m4a"
    if sfx_wav and sfx_wav.exists():
        audio_filter = (
            "[0:a]aresample=44100,pan=stereo|c0=c0|c1=c0,volume=1.06[vo];"
            "[1:a]aresample=44100,volume=0.13[bgm];"
            "[2:a]aresample=44100,volume=0.56[sfx];"
            "[vo][bgm][sfx]amix=inputs=3:duration=first:dropout_transition=2,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
        audio_inputs = ["-i", str(voiceover_wav), "-i", str(bgm_wav), "-i", str(sfx_wav)]
    else:
        audio_filter = (
            "[0:a]aresample=44100,pan=stereo|c0=c0|c1=c0,volume=1.05[vo];"
            "[1:a]aresample=44100,volume=0.14[bgm];"
            "[vo][bgm]amix=inputs=2:duration=first:dropout_transition=2,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
        audio_inputs = ["-i", str(voiceover_wav), "-i", str(bgm_wav)]

    print("[Master Progress] 10%|Mixing voiceover, music & SFX (-14 LUFS)...", flush=True)
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-y",
            *audio_inputs,
            "-filter_complex",
            audio_filter,
            "-map",
            "[aout]",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(mixed_audio),
        ],
        stdin=subprocess.DEVNULL,
        check=True,
        capture_output=True,
        creationflags=_SUBPROC_FLAGS,
    )

    # 3. Single-pass Vignette + dynamic .ASS captions + sleek top golden retention progress bar -> 60 FPS MP4
    ffprobe = find_ffprobe()
    dur_probe = subprocess.run(
        [
            ffprobe, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(mixed_audio),
        ],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, creationflags=_SUBPROC_FLAGS,
    )
    total_dur = max(1.0, float(dur_probe.stdout.strip() or 60.0))

    escaped_ass = _escape_ffmpeg_filter_path(captions_ass)
    vf_burn = (
        f"vignette=PI/8,"
        f"drawbox=x=0:y=0:w='iw*min(1,t/{total_dur:.2f})':h=8:color=0xFFD54FCC@0.92:t=fill,"
        f"ass='{escaped_ass}'"
    )

    tmp_master = output_mp4.with_suffix(".tmp.mp4")
    err_log_path = work_dir / "ffmpeg_master.err.log"
    last_stderr = ""
    # Try RTX 5080 hardware encoder (h264_nvenc) first, fallback cleanly to libx264, streaming live progress!
    for encoder_args in (
        ["-c:v", "h264_nvenc", "-preset", "p5", "-profile:v", "high", "-cq", "19", "-b:v", "8M"],
        ["-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-crf", "18"],
    ):
        cmd = [
            ffmpeg,
            "-nostdin",
            "-nostats",
            "-loglevel",
            "error",
            "-y",
            "-progress",
            "pipe:1",
            "-stats_period",
            "0.75",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-i",
            str(mixed_audio),
            "-vf",
            vf_burn,
            *encoder_args,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-shortest",
            "-movflags",
            "+faststart",
            str(tmp_master),
        ]
        with open(err_log_path, "w", encoding="utf-8", errors="replace") as err_f:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=err_f,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=_SUBPROC_FLAGS,
            )
            last_bucket = -1
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                sline = raw_line.strip()
                if sline.startswith("out_time_us=") or sline.startswith("out_time_ms="):
                    try:
                        us = int(sline.split("=", 1)[1])
                        enc_ratio = max(0.0, min(1.0, (us / 1_000_000.0) / total_dur))
                        # Map video encode cleanly across 18% -> 88% of Stage 5
                        stage5_pct = 18 + int(enc_ratio * 70)
                        bucket = stage5_pct // 4
                        if bucket > last_bucket:
                            last_bucket = bucket
                            print(
                                f"[Master Progress] {stage5_pct}%|Encoding final 60 FPS MP4 ({int(enc_ratio * 100)}%)...",
                                flush=True,
                            )
                    except ValueError:
                        pass
            proc.wait()
        last_stderr = err_log_path.read_text(encoding="utf-8", errors="replace") if err_log_path.exists() else ""
        if proc.returncode == 0 and tmp_master.exists() and tmp_master.stat().st_size > 16384:
            tmp_master.replace(output_mp4)
            print("[Master Progress] 92%|Final MP4 saved — generating thumbnail & running QA...", flush=True)
            return output_mp4

    tmp_master.unlink(missing_ok=True)
    raise RuntimeError(f"FFmpeg final assembly failed: {last_stderr[-800:]}")


def generate_thumbnail(
    hero_video_or_image: Path,
    headline_top: str,
    headline_accent: str,
    output_png: Path,
    capture_sec: float = 1.5,
) -> Path:
    """Create a high-CTR 1280x720 YouTube thumbnail + 1080x1920 Shorts cover from a 3D Blender hero shot."""
    ffmpeg = find_ffmpeg()
    output_png.parent.mkdir(parents=True, exist_ok=True)
    raw_frame = output_png.with_name("_raw_hero_frame.png")

    if hero_video_or_image.suffix.lower() in {".mp4", ".mov", ".mkv"}:
        subprocess.run(
            [
                ffmpeg,
                "-nostdin",
                "-y",
                "-ss",
                f"{capture_sec:.2f}",
                "-i",
                str(hero_video_or_image),
                "-frames:v",
                "1",
                str(raw_frame),
            ],
            stdin=subprocess.DEVNULL,
            check=True,
            capture_output=True,
            creationflags=_SUBPROC_FLAGS,
        )
    else:
        raw_frame = hero_video_or_image

    img = Image.open(raw_frame).convert("RGB")
    img = ImageEnhance.Contrast(img).enhance(1.15)
    img = ImageEnhance.Color(img).enhance(1.18)

    # Crop/resize to 1280x720 standard YouTube thumbnail (< 2 MB for YouTube API)
    target_w, target_h = 1280, 720
    src_w, src_h = img.size
    scale = max(target_w / src_w, target_h / src_h)
    resized = img.resize((int(src_w * scale), int(src_h * scale)), Image.Resampling.LANCZOS)
    left = (resized.width - target_w) // 2
    top = (resized.height - target_h) // 2
    thumb = resized.crop((left, top, left + target_w, top + target_h)).convert("RGBA")

    # Dark gradient overlay on left/bottom for punchy legible headline
    overlay = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
    draw_ov = ImageDraw.Draw(overlay)
    for y in range(target_h):
        alpha = int(195 * max(0.0, (y - target_h * 0.35) / (target_h * 0.65)))
        draw_ov.line([(0, y), (target_w, y)], fill=(8, 12, 22, alpha))

    thumb = Image.alpha_composite(thumb, overlay)
    draw = ImageDraw.Draw(thumb)

    font_path = r"C:\Windows\Fonts\arialbd.ttf"
    try:
        font_top = ImageFont.truetype(font_path, 64)
        font_acc = ImageFont.truetype(font_path, 82)
    except Exception:
        font_top = ImageFont.load_default()
        font_acc = ImageFont.load_default()

    draw.text((64, 495), headline_top.upper(), font=font_top, fill=(255, 255, 255, 255), stroke_width=4, stroke_fill=(0, 0, 0, 230))
    draw.text((64, 575), headline_accent.upper(), font=font_acc, fill=(255, 218, 68, 255), stroke_width=5, stroke_fill=(0, 0, 0, 245))

    rgb_thumb = thumb.convert("RGB")
    rgb_thumb.save(output_png, "PNG", optimize=True)
    # Guarantee < 2.0 MB YouTube Data API thumbnail size limit (quantize PNG to 256-color + write crisp .jpg companion if > 1.92 MB)
    if output_png.stat().st_size > 1_920_000:
        jpg_companion = output_png.with_suffix(".jpg")
        rgb_thumb.save(jpg_companion, "JPEG", quality=93, optimize=True)
        quant = rgb_thumb.quantize(colors=256, method=Image.Quantize.MEDIANCUT).convert("P")
        quant.save(output_png, "PNG", optimize=True)
    if raw_frame != hero_video_or_image and raw_frame.exists():
        raw_frame.unlink(missing_ok=True)
    return output_png
