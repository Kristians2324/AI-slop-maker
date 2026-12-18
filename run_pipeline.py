"""
Master CLI Orchestrator for the Dual-Format Educational Documentary Pipeline ($0 Local Stack).

Features:
  • Automatic Pre-Render Verification (`pipeline/qa/script_verifier.py`: voice nationality, music mood, anti-repetition, image integrity)
  • Automatic Stage & Per-Beat Checkpointing (interrupted builds resume instantly from the exact unfinished stage/beat!)
  • Multi-Core Ryzen 7 9800X3D + RTX 5080 `h264_nvenc` Hardware Acceleration
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pipeline.config import find_ffprobe
from pipeline.audio.caption_engine import (
    align_words_to_script,
    extract_word_timestamps,
    generate_multilingual_subtitles_and_metadata,
    generate_viral_ass_captions,
)
from pipeline.audio.sfx_engine import SFX_ENGINE_VERSION, build_sfx_track, export_sfx_library
from pipeline.audio.tts_engine import (
    generate_voiceover_chatterbox,
    generate_voiceover_edge,
    generate_voiceover_kokoro,
    resolve_project_voice_and_mood,
    synthesize_documentary_bgm,
)
from pipeline.distribution.youtube_uploader import (
    get_authenticated_youtube_service,
    upload_educational_video_to_youtube,
)
from pipeline.qa.qa_inspector import run_automated_qa
from pipeline.qa.script_verifier import verify_and_enrich_project
from pipeline.rendering.video_assembler import (
    assemble_master_video,
    generate_thumbnail,
    normalize_beat_clip,
)
from pipeline.rendering.vox_archival_renderer import render_all_vox
from pipeline.scripting.script_generator import (
    build_youtube_chapters_and_credits,
    fetch_project_archival_photos,
)


def load_project(project_dir: Path) -> dict:
    spec_file = project_dir / "project.json"
    if not spec_file.exists():
        raise FileNotFoundError(f"Missing project specification: {spec_file}")
    return json.loads(spec_file.read_text(encoding="utf-8"))


def save_project(project_dir: Path, data: dict) -> None:
    spec_file = project_dir / "project.json"
    spec_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _audio_checkpoint_signature(project: dict, voice_profile: str, bgm_mood: str = "") -> str:
    payload = json.dumps(
        {
            "v": voice_profile,
            "m": bgm_mood,
            "kw": project.get("highlight_keywords", []),
            "narr": [b.get("narration", "") for b in project.get("beats", [])],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _master_build_signature(project_dir: Path, project: dict) -> str:
    """Compute a deterministic signature covering audio, visuals, and thumbnail fields to detect stale master MP4s."""
    voice_profile, bgm_mood = resolve_project_voice_and_mood(project)
    arch_dir = project_dir / "archival"
    photo_mtimes = {}
    for b in project.get("beats", []):
        pk = b.get("photo", "")
        if pk and pk not in photo_mtimes:
            pf = arch_dir / f"{pk}.png"
            photo_mtimes[pk] = int(pf.stat().st_mtime) if pf.exists() else 0
    tp = project.get("thumbnail_photo", "")
    if tp and tp not in photo_mtimes:
        tpf = arch_dir / f"{tp}.png"
        photo_mtimes[tp] = int(tpf.stat().st_mtime) if tpf.exists() else 0

    payload = json.dumps(
        {
            "audio_sig": _audio_checkpoint_signature(project, voice_profile, bgm_mood),
            "series_tag": project.get("series_tag", ""),
            "aspect": project.get("aspect", "9:16"),
            "thumb": [tp, project.get("thumbnail_top", ""), project.get("thumbnail_accent", "")],
            "photos": photo_mtimes,
            "beats_vis": [
                {k: v for k, v in b.items() if k not in ("start_sec", "end_sec", "duration_sec")}
                for b in project.get("beats", [])
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def is_master_output_up_to_date(project_dir: Path) -> bool:
    """Return True only when the master MP4 exists AND matches the current project.json & archival photos."""
    try:
        project = load_project(project_dir)
    except Exception:
        return False
    aspect = project.get("aspect", "9:16")
    out_dir = project_dir / "output"
    primary_mp4 = out_dir / ("final_video_16x9.mp4" if aspect == "16:9" else "final_short.mp4")
    if not primary_mp4.exists() or primary_mp4.stat().st_size < 16384:
        return False
    sig_file = out_dir / "master_checkpoint.json"
    if not sig_file.exists():
        return True  # Pre-existing completed project before master_checkpoint tracking
    try:
        saved = json.loads(sig_file.read_text(encoding="utf-8")).get("sig")
        return saved == _master_build_signature(project_dir, project)
    except Exception:
        return False


def stage_archival_assets(project_dir: Path) -> dict:
    project = load_project(project_dir)
    return fetch_project_archival_photos(project_dir, project)


def stage_audio_and_captions(project_dir: Path, force: bool = False) -> dict:
    verify_and_enrich_project(project_dir, strict_images=False)
    project = load_project(project_dir)
    beats = project["beats"]
    segments = [b["narration"] for b in beats]

    voice_profile, bgm_mood = resolve_project_voice_and_mood(project)
    project["voice_profile"] = voice_profile
    project["bgm_mood"] = bgm_mood

    audio_dir = project_dir / "audio"
    subs_dir = project_dir / "subtitles"
    voice_wav = audio_dir / "voiceover.wav"
    bgm_wav = audio_dir / "bgm.wav"
    sfx_wav = audio_dir / "sfx.wav"
    ass_path = subs_dir / "captions.ass"
    ckpt_path = audio_dir / "checkpoint.json"

    sig = _audio_checkpoint_signature(project, voice_profile, bgm_mood)
    has_all_files = (
        voice_wav.exists()
        and voice_wav.stat().st_size > 16384
        and bgm_wav.exists()
        and ass_path.exists()
        and all("duration_sec" in b for b in beats)
    )
    if not force and has_all_files:
        saved_sig = None
        if ckpt_path.exists():
            try:
                saved_sig = json.loads(ckpt_path.read_text(encoding="utf-8")).get("sig")
            except Exception:
                saved_sig = None
        # Backfill checkpoint if files already exist from current script (always ensure motion-synced SFX is up to date!)
        if saved_sig in (None, sig):
            total_cached_dur = float(beats[-1].get("end_sec", project.get("total_duration_sec", 60.0))) if beats else 60.0
            build_sfx_track(beats=beats, total_sec=total_cached_dur, out_wav=sfx_wav)
            ckpt_path.write_text(
                json.dumps({"sig": sig, "voice_profile": voice_profile, "bgm_mood": bgm_mood, "sfx_v": SFX_ENGINE_VERSION}),
                encoding="utf-8",
            )
            print(f"[Stage: Audio] ✓ Saved audio & subtitles checkpoint verified ({voice_profile} voice) + motion-synced SFX refreshed!", flush=True)
            return project

    voice_engine = project.get("voice_engine", "chatterbox")
    voice_name = "am_michael" if voice_profile == "american" else project.get("voice", "bm_daniel")
    speed = float(project.get("voice_speed", 1.0))

    print(f"[Stage: Audio] Generating local {voice_profile} documentary narration (engine={voice_engine})...", flush=True)
    try:
        if voice_engine == "chatterbox":
            _, beat_timings = generate_voiceover_chatterbox(
                segments=segments,
                output_wav=voice_wav,
                voice_profile=voice_profile,
            )
        else:
            _, beat_timings = generate_voiceover_kokoro(
                segments=segments, output_wav=voice_wav, voice=voice_name, speed=speed
            )
    except Exception as exc:
        print(f"[TTS] Fallback to Kokoro/Edge-TTS due to: {exc}", flush=True)
        try:
            _, beat_timings = generate_voiceover_kokoro(
                segments=segments, output_wav=voice_wav, voice=voice_name, speed=speed
            )
        except Exception:
            edge_v = "en-US-ChristopherNeural" if voice_profile == "american" else "en-GB-RyanNeural"
            _, beat_timings = generate_voiceover_edge(segments=segments, output_wav=voice_wav, voice=edge_v)

    for b, timing in zip(beats, beat_timings):
        b["start_sec"] = timing["start_sec"]
        b["end_sec"] = timing["end_sec"]
        b["duration_sec"] = timing["duration_sec"]

    total_dur = beat_timings[-1]["end_sec"] if beat_timings else 60.0
    project["total_duration_sec"] = round(total_dur, 2)
    save_project(project_dir, project)
    print(f"[Stage: Audio] Voiceover complete: {total_dur:.2f}s across {len(beats)} scenes.", flush=True)

    cut_times = [b["start_sec"] for b in beats[1:]]
    print(f"[Stage: Audio] Synthesizing subtle '{bgm_mood}' ambient documentary underscore...", flush=True)
    synthesize_documentary_bgm(duration_sec=total_dur, beat_cut_times=cut_times, output_wav=bgm_wav, mood=bgm_mood)

    print("[Stage: Audio] Synthesizing documentary foley SFX track...", flush=True)
    build_sfx_track(beats=beats, total_sec=total_dur, out_wav=sfx_wav, gag_offset=0.40)

    # Cache Whisper timestamps keyed by voiceover WAV signature so keyword-only tweaks skip Whisper!
    wav_sig = f"{voice_wav.stat().st_size}:{int(voice_wav.stat().st_mtime)}"
    ts_file = subs_dir / "word_timestamps.json"
    ts_meta_file = subs_dir / "word_timestamps.meta.json"
    raw_words = None
    if not force and ts_file.exists() and ts_meta_file.exists():
        try:
            if json.loads(ts_meta_file.read_text(encoding="utf-8")).get("wav_sig") == wav_sig:
                from pipeline.audio.caption_engine import WordTiming
                words = [WordTiming(**w) for w in json.loads(ts_file.read_text(encoding="utf-8"))]
                raw_words = words
                print("[Stage: Audio] ✓ Cached Faster-Whisper word timestamps verified.", flush=True)
        except Exception:
            raw_words = None

    if raw_words is None:
        print("[Stage: Audio] Running Faster-Whisper word-level timestamp alignment...", flush=True)
        raw_words = extract_word_timestamps(voice_wav, model_size="base.en")
        words = align_words_to_script(raw_words, " ".join(segments))
        subs_dir.mkdir(parents=True, exist_ok=True)
        ts_file.write_text(json.dumps([w.__dict__ for w in words], indent=2), encoding="utf-8")
        ts_meta_file.write_text(json.dumps({"wav_sig": wav_sig}), encoding="utf-8")

    generate_viral_ass_captions(
        words=words,
        output_ass=ass_path,
        highlight_keywords=project.get("highlight_keywords", []),
        aspect=project.get("aspect", "9:16"),
    )
    print(f"[Stage: Audio] Dynamic word-highlight captions written to {ass_path}", flush=True)

    print("[Stage: Audio] Translating subtitles & metadata into 9 global languages...", flush=True)
    generate_multilingual_subtitles_and_metadata(
        words=words,
        subtitles_dir=subs_dir,
        title=project["title"],
        description=project["description"],
    )

    ckpt_path.write_text(json.dumps({"sig": sig, "voice_profile": voice_profile, "bgm_mood": bgm_mood}), encoding="utf-8")
    return project


def stage_render_visuals(project_dir: Path, force: bool = False) -> None:
    verify_and_enrich_project(project_dir, strict_images=True)
    project = load_project(project_dir)
    aspect = project.get("aspect", "9:16")
    print(f"[Stage: Visuals] Rendering 60.0 FPS Dark-Mode Vox Archival & Motion Graphics ({aspect})...", flush=True)
    render_all_vox(project_dir, project, force=force)


def _raw_clip_matches_output(raw_clip: Path, target_duration: float, aspect: str) -> bool:
    """Use an already-correct rendered beat directly instead of re-encoding it."""
    expected = (1920, 1080) if aspect == "16:9" else (1080, 1920)
    try:
        probe = subprocess.run(
            [
                find_ffprobe(), "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,r_frame_rate,duration:format=duration",
                "-of", "json", str(raw_clip),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0,
        )
        probe_data = json.loads(probe.stdout)
        stream = probe_data["streams"][0]
        if (int(stream["width"]), int(stream["height"])) != expected:
            return False
        num, den = (stream.get("r_frame_rate", "60/1").split("/", 1) + ["1"])[:2]
        fps = float(num) / float(den)
        duration = float(stream.get("duration") or probe_data.get("format", {}).get("duration") or 0)
        return abs(fps - 60.0) < 0.01 and abs(duration - target_duration) <= 0.012
    except (Exception,):
        return False


def stage_assemble_and_qa(project_dir: Path) -> dict:
    project = load_project(project_dir)
    beats = project["beats"]
    aspect = project.get("aspect", "9:16")
    renders_dir = project_dir / "renders"
    norm_dir = project_dir / "output" / "_conformed_beats"
    audio_dir = project_dir / "audio"
    subs_dir = project_dir / "subtitles"
    out_dir = project_dir / "output"

    print(f"[Stage: Assemble] Conforming {len(beats)} rendered beats in parallel via RTX 5080 NVENC...", flush=True)

    def _conform_one(idx_beat: tuple[int, dict]) -> Path:
        idx, beat = idx_beat
        bid = int(beat.get("id", idx))
        raw_clip = renders_dir / f"beat_{bid:02d}.mp4"
        if not raw_clip.exists():
            raise FileNotFoundError(f"Missing rendered clip for beat {bid}: {raw_clip}")
        if _raw_clip_matches_output(raw_clip, float(beat["duration_sec"]), aspect):
            return raw_clip
        norm_clip = norm_dir / f"norm_{bid:02d}.mp4"
        return normalize_beat_clip(
            input_clip=raw_clip,
            target_duration=float(beat["duration_sec"]),
            output_clip=norm_clip,
            badge_text="",
            aspect=aspect,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        conformed_clips = list(pool.map(_conform_one, enumerate(beats)))

    primary_mp4 = out_dir / ("final_video_16x9.mp4" if aspect == "16:9" else "final_short.mp4")
    sfx_candidate = audio_dir / "sfx.wav"
    total_dur_est = float(beats[-1].get("end_sec", project.get("total_duration_sec", 60.0))) if beats else 60.0
    build_sfx_track(beats=beats, total_sec=total_dur_est, out_wav=sfx_candidate)
    print(f"[Stage: Assemble] Mastering {aspect} MP4 (-14 LUFS audio mix + motion-synced SFX + burned-in captions via RTX 5080 NVENC)...", flush=True)
    assemble_master_video(
        beat_clips=conformed_clips,
        voiceover_wav=audio_dir / "voiceover.wav",
        bgm_wav=audio_dir / "bgm.wav",
        captions_ass=subs_dir / "captions.ass",
        output_mp4=primary_mp4,
        sfx_wav=sfx_candidate if sfx_candidate.exists() else None,
    )
    # Remove legacy duplicate final_short.mp4 inside 16:9 folders to save hundreds of MB of disk space
    legacy_dup = out_dir / "final_short.mp4"
    if aspect == "16:9" and legacy_dup.exists():
        legacy_dup.unlink(missing_ok=True)

    hero_arch = project_dir / "archival" / f"{project.get('thumbnail_photo', '')}.png"
    hero_source = hero_arch if hero_arch.exists() else (renders_dir / "beat_00.mp4")
    thumb_png = out_dir / "thumbnail.png"
    generate_thumbnail(
        hero_video_or_image=hero_source,
        headline_top=project.get("thumbnail_top", "ARCHIVAL RECORD"),
        headline_accent=project.get("thumbnail_accent", "THE TRUE STORY"),
        output_png=thumb_png,
    )

    print("[Stage: QA] Running automated stream, 60 FPS & visual contact-sheet audit...", flush=True)
    qa_sheet = out_dir / "qa_contact_sheet.jpg"
    qa_report = run_automated_qa(
        video_path=primary_mp4,
        contact_sheet_path=qa_sheet,
        min_duration_sec=float(project.get("min_duration_sec", 45.0)),
        max_duration_sec=float(project.get("max_duration_sec", 1000.0)),
    )
    (out_dir / "qa_report.json").write_text(json.dumps(qa_report, indent=2), encoding="utf-8")
    (out_dir / "master_checkpoint.json").write_text(
        json.dumps({"sig": _master_build_signature(project_dir, project)}), encoding="utf-8"
    )
    print(f"[QA Report] {json.dumps(qa_report, indent=2)}", flush=True)
    return qa_report


def stage_upload_youtube(project_dir: Path, privacy: str = "private") -> dict:
    project = load_project(project_dir)
    aspect = project.get("aspect", "9:16")
    out_dir = project_dir / "output"
    video_file = out_dir / ("final_video_16x9.mp4" if aspect == "16:9" else "final_short.mp4")
    if not video_file.exists():
        video_file = out_dir / "final_short.mp4"
    if not video_file.exists():
        raise FileNotFoundError(f"Rendered video not found in {out_dir}")

    thumb_candidate: Path | None = None
    if aspect == "16:9":
        jpg_thumb = out_dir / "thumbnail.jpg"
        png_thumb = out_dir / "thumbnail.png"
        if jpg_thumb.exists() and jpg_thumb.stat().st_size <= 2_000_000:
            thumb_candidate = jpg_thumb
        elif png_thumb.exists():
            thumb_candidate = png_thumb

    full_desc = build_youtube_chapters_and_credits(project_dir, project)
    res = upload_educational_video_to_youtube(
        video_path=video_file,
        title=project["title"],
        description=full_desc,
        tags=project.get("tags", []),
        privacy_status=privacy,
        thumbnail_path=thumb_candidate,
        translations_manifest_path=(project_dir / "subtitles" / "translations_manifest.json") if aspect == "16:9" else None,
        aspect=aspect,
    )
    (out_dir / "youtube_upload_receipt.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(f"[YouTube Complete] {json.dumps(res, indent=2)}", flush=True)
    return res


stage_blender_headless = stage_render_visuals


def main() -> int:
    parser = argparse.ArgumentParser(description="Dual-Format Educational Documentary & YouTube Pipeline")
    parser.add_argument("--project", type=str, help="Path to project folder")
    parser.add_argument(
        "--stage",
        choices=["archival", "audio", "visuals", "blender", "assemble", "all"],
        default="all",
        help="Pipeline stage to execute",
    )
    parser.add_argument("--force", action="store_true", help="Ignore checkpoints and regenerate stage from scratch")
    parser.add_argument("--auth-youtube", action="store_true", help="Run one-time YouTube OAuth2 browser login")
    parser.add_argument("--upload-youtube", action="store_true", help="Upload completed video & subtitles to YouTube")
    parser.add_argument(
        "--privacy",
        choices=["private", "unlisted", "public"],
        default="private",
        help="YouTube privacy mode (default: private)",
    )
    args = parser.parse_args()

    if args.auth_youtube:
        get_authenticated_youtube_service()
        print("[YouTube] Authentication succeeded! Token saved to credentials/youtube_token.json")
        return 0

    if not args.project:
        parser.error("--project is required unless running --auth-youtube")

    project_dir = Path(args.project).resolve()

    if args.stage in ("archival", "all"):
        stage_archival_assets(project_dir)
    if args.stage in ("audio", "all"):
        stage_audio_and_captions(project_dir, force=args.force)
    if args.stage in ("visuals", "blender", "all"):
        stage_render_visuals(project_dir, force=args.force)
    if args.stage in ("assemble", "all"):
        stage_assemble_and_qa(project_dir)

    if args.upload_youtube:
        stage_upload_youtube(project_dir, privacy=args.privacy)

    return 0


if __name__ == "__main__":
    sys.exit(main())
