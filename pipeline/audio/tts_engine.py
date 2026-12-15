"""100% Free Voiceover (Kokoro-82M local ONNX + Edge-TTS fallback) and Copyright-Free Ambient Score."""

from __future__ import annotations

import asyncio
import hashlib
import urllib.request
from pathlib import Path
from typing import List

import numpy as np
import soundfile as sf

from pipeline.config import ASSETS_DIR, MODELS_DIR, find_ffmpeg

KOKORO_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
)
KOKORO_MODEL_SHA256 = "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"

KOKORO_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
)
KOKORO_VOICES_SHA256 = "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"


def _verify_sha256(file_path: Path, expected_hex: str) -> None:
    digest = hashlib.sha256(file_path.read_bytes()).hexdigest().lower()
    if digest != expected_hex.lower():
        file_path.unlink(missing_ok=True)
        raise ValueError(
            f"Security check failed: SHA-256 mismatch on {file_path.name} "
            f"(expected {expected_hex}, got {digest}). Deleted untrusted file."
        )


def apply_bbc_studio_mic_mastering(wav_path: Path) -> Path:
    """Apply warm BBC documentary broadcast radio-mic EQ & gentle dynamic compression."""
    import subprocess

    ffmpeg = find_ffmpeg()
    tmp_master = wav_path.with_name("_mastered_" + wav_path.name)
    af = (
        "aresample=48000,"
        "highpass=f=72,"
        "equalizer=f=118:t=q:w=1.1:g=3.2,"
        "equalizer=f=3200:t=q:w=1.8:g=-1.8,"
        "treble=g=2.2:f=7500,"
        "acompressor=threshold=-18dB:ratio=2.6:attack=14:release=150:makeup=2.2"
    )
    subprocess.run(
        [ffmpeg, "-y", "-i", str(wav_path), "-af", af, str(tmp_master)],
        check=True,
        capture_output=True,
    )
    tmp_master.replace(wav_path)
    return wav_path


def ensure_british_naturalist_seed() -> Path:
    """Ensure the 100% original synthetic soothing elderly British naturalist reference WAV exists."""
    import subprocess
    from kokoro_onnx import Kokoro

    ref_wav = ASSETS_DIR / "voices" / "british_naturalist_ref.wav"
    if ref_wav.exists():
        return ref_wav

    ref_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_seed = ref_wav.with_name("_raw_seed.wav")
    model_path, voices_path = ensure_kokoro_models()
    k = Kokoro(str(model_path), str(voices_path))
    style = 0.55 * k.get_voice_style("bm_fable") + 0.45 * k.get_voice_style("bm_daniel")
    seed_text = (
        "In the quiet corners of the natural world, the smallest unseen organisms "
        "hold secrets that can reshape all of human history."
    )
    s, sr = k.create(seed_text, voice=style, speed=0.90, lang="en-gb")
    sf.write(str(raw_seed), s, sr)

    ffmpeg = find_ffmpeg()
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(raw_seed),
            "-af",
            "asetrate=24000*0.955,aresample=24000,atempo=1.02,highpass=f=70,equalizer=f=125:t=q:w=1.1:g=3.0",
            str(ref_wav),
        ],
        check=True,
        capture_output=True,
    )
    raw_seed.unlink(missing_ok=True)
    return ref_wav


def ensure_american_documentary_seed() -> Path:
    """Ensure the 100% original synthetic warm American PBS/Frontline-style documentary baritone reference WAV exists."""
    import subprocess
    from kokoro_onnx import Kokoro

    ref_wav = ASSETS_DIR / "voices" / "american_documentary_ref.wav"
    if ref_wav.exists():
        return ref_wav

    ref_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_seed = ref_wav.with_name("_raw_us_seed.wav")
    model_path, voices_path = ensure_kokoro_models()
    k = Kokoro(str(model_path), str(voices_path))
    style = 0.58 * k.get_voice_style("am_michael") + 0.42 * k.get_voice_style("am_adam")
    seed_text = (
        "At forty-two minutes past the hour, deep inside the control room, engineers realized "
        "a single overlooked measurement had quietly changed the course of history."
    )
    s, sr = k.create(seed_text, voice=style, speed=0.94, lang="en-us")
    sf.write(str(raw_seed), s, sr)

    ffmpeg = find_ffmpeg()
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(raw_seed),
            "-af",
            "asetrate=24000*0.97,aresample=24000,atempo=1.01,highpass=f=68,equalizer=f=120:t=q:w=1.1:g=2.8",
            str(ref_wav),
        ],
        check=True,
        capture_output=True,
    )
    raw_seed.unlink(missing_ok=True)
    return ref_wav


def resolve_project_voice_and_mood(project: dict) -> tuple[str, str]:
    """
    Determine `voice_profile` ('british' or 'american') and `bgm_mood` ('investigative', 'aerospace', 'tension', 'historical')
    based on explicit `project.json` fields or automatic topic nationality & theme detection.
    """
    explicit_voice = str(project.get("voice_profile", "")).strip().lower()
    blob = (
        f"{project.get('title', '')} {project.get('description', '')} "
        + " ".join(b.get("badge", "") for b in project.get("beats", [])[:5])
    ).lower()

    if explicit_voice in ("british", "american"):
        voice_profile = explicit_voice
    else:
        us_markers = (
            "nasa", "california", "florida", "washington", "pentagon", "new york",
            "wall street", "connecticut", "texas", "houston", "tacoma", "kansas",
            "u.s.", "united states", "american", "congress",
        )
        voice_profile = "american" if any(m in blob for m in us_markers) else "british"

    explicit_mood = str(project.get("bgm_mood", "")).strip().lower()
    if explicit_mood in BGM_MOOD_PRESETS:
        mood = explicit_mood
    elif any(w in blob for w in ("orbit", "telescope", "space", "mars", "moon", "apollo", "satellite")):
        mood = "aerospace"
    elif any(w in blob for w in ("collapse", "explosion", "crash", "lost", "disaster", "emergency")):
        mood = "tension"
    elif any(w in blob for w in ("1628", "18", "19th", "ship", "empire", "bridge", "railway")):
        mood = "historical"
    else:
        mood = "investigative"

    return voice_profile, mood


def _accelerate_chatterbox_t3_for_cuda(model, device: str) -> None:
    """
    Unlock RTX 5080 Tensor Cores (BF16 autocast) + fused PyTorch SDPA Flash Attention on Chatterbox's 30-layer Llama T3.

    Upstream `chatterbox` hardcodes `output_attentions=True` and `output_hidden_states=True` on every token even for
    English (`alignment_stream_analyzer is None`), which disables SDPA Flash Attention and materializes 60+ unused tensors
    per token in FP32. Keeping `s3gen` vocoder in pure FP32 preserves 100% identical audio fidelity.
    """
    if device != "cuda":
        return
    try:
        import types
        import torch
        import chatterbox.models.t3.t3 as t3_mod
        from chatterbox.models.t3.inference.t3_hf_backend import (
            CausalLMOutputWithCrossAttentions,
            T3HuggingfaceBackend,
        )

        # Silence 20,000+ per-token tqdm `\rSampling:` pipe flushes that slow Windows subprocess stdout
        t3_mod.tqdm = lambda iterable, *args, **kwargs: iterable

        # Ensure Llama backbone uses fused C++/CUDA SDPA kernel
        if hasattr(model.t3, "tfmr") and hasattr(model.t3.tfmr, "config"):
            model.t3.tfmr.config._attn_implementation = "sdpa"

        @torch.inference_mode()
        def _fast_backend_forward(
            self,
            inputs_embeds: torch.Tensor,
            past_key_values=None,
            use_cache: bool = True,
            output_attentions: bool = False,
            output_hidden_states: bool = True,
            return_dict: bool = True,
        ):
            need_attns = bool(output_attentions and self.alignment_stream_analyzer is not None)
            tfmr_out = self.model(
                inputs_embeds=inputs_embeds,
                past_key_values=past_key_values,
                use_cache=use_cache,
                output_attentions=need_attns,
                output_hidden_states=False,
                return_dict=True,
            )
            logits = self.speech_head(tfmr_out.last_hidden_state).float()
            return CausalLMOutputWithCrossAttentions(
                logits=logits,
                past_key_values=tfmr_out.past_key_values,
                hidden_states=None,
                attentions=tfmr_out.attentions if need_attns else None,
            )

        T3HuggingfaceBackend.forward = _fast_backend_forward

        orig_t3_inference = model.t3.inference
        bf16_ok = bool(torch.cuda.is_bf16_supported())
        amp_dtype = torch.bfloat16 if bf16_ok else torch.float16

        def _bf16_t3_inference(self_t3, *args, **kwargs):
            with torch.autocast(device_type="cuda", dtype=amp_dtype):
                return orig_t3_inference(*args, **kwargs)

        model.t3.inference = types.MethodType(_bf16_t3_inference, model.t3)
    except Exception as exc:
        print(f"[Chatterbox TTS] Note: using standard T3 path ({exc})", flush=True)


def _load_chatterbox_offline_first(device: str):
    """Load ChatterboxTTS from local HuggingFace cache first (0 network latency, works 100% offline)."""
    from pathlib import Path as _Path
    from huggingface_hub import hf_hub_download
    from chatterbox.tts import ChatterboxTTS, REPO_ID

    filenames = ["ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt"]
    local_path = None
    try:
        for fname in filenames:
            local_path = hf_hub_download(repo_id=REPO_ID, filename=fname, local_files_only=True)
    except Exception:
        for fname in filenames:
            local_path = hf_hub_download(repo_id=REPO_ID, filename=fname)
    model = ChatterboxTTS.from_local(_Path(local_path).parent, device)
    _accelerate_chatterbox_t3_for_cuda(model, device)
    return model


def generate_voiceover_chatterbox(
    segments: List[str],
    output_wav: Path,
    voice_profile: str = "british",
    exaggeration: float = 0.40,
    cfg_weight: float = 0.52,
    pause_sec: float = 0.30,
) -> tuple[Path, List[dict]]:
    """
    Generate documentary narration locally on RTX 5080 via Resemble AI Chatterbox TTS ($0),
    supporting both `'british'` and `'american'` original synthetic narrator profiles,
    one-time speaker conditional embedding, and per-beat WAV caching for instant script edits.
    """
    import gc
    import importlib.machinery
    import sys
    import types
    import torch

    # Stub unused offline onnx converter import inside s3tokenizer
    if "onnx" not in sys.modules:
        m = types.ModuleType("onnx")
        m.__spec__ = importlib.machinery.ModuleSpec("onnx", None)
        sys.modules["onnx"] = m

    if voice_profile == "american":
        ref_wav = ensure_american_documentary_seed()
        label = "warm American documentary narrator"
    else:
        ref_wav = ensure_british_naturalist_seed()
        label = "soothing British naturalist narrator"

    seg_cache_dir = output_wav.parent / "_segments_cache"
    seg_cache_dir.mkdir(parents=True, exist_ok=True)
    ref_mtime = int(ref_wav.stat().st_mtime) if ref_wav.exists() else 0

    def _seg_cache_path(text: str) -> Path:
        key_str = f"chatterbox|{voice_profile}|{ref_mtime}|{exaggeration:.3f}|{cfg_weight:.3f}|{text.strip()}"
        digest = hashlib.sha1(key_str.encode("utf-8")).hexdigest()[:20]
        return seg_cache_dir / f"cb_{digest}.wav"

    cached_Map: dict[int, tuple[np.ndarray, int]] = {}
    missing_indices: List[int] = []
    sample_rate = 24000

    for idx, text in enumerate(segments):
        cpath = _seg_cache_path(text)
        if cpath.exists() and cpath.stat().st_size > 1024:
            try:
                arr, sr = sf.read(str(cpath), dtype="float32")
                if arr.ndim > 1:
                    arr = arr.mean(axis=1)
                if len(arr) > 240:
                    cached_Map[idx] = (arr.astype(np.float32), int(sr))
                    sample_rate = int(sr)
                    continue
            except Exception:
                pass
        missing_indices.append(idx)

    total_segs = len(segments)
    model = None
    if missing_indices:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cuda":
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
            torch.backends.cudnn.benchmark = True
            try:
                torch.set_float32_matmul_precision("high")
            except Exception:
                pass

        print(
            f"[Chatterbox TTS] Loading {label} ({voice_profile}) on {device} "
            f"({len(missing_indices)}/{total_segs} scene(s) to synthesize, {len(cached_Map)} cached)...",
            flush=True,
        )
        model = _load_chatterbox_offline_first(device=device)
        sample_rate = int(model.sr)
        # Pre-compute speaker reference conditionals ONCE in VRAM instead of re-encoding on every beat!
        with torch.inference_mode():
            model.prepare_conditionals(str(ref_wav), exaggeration=exaggeration)
    else:
        print(f"[Chatterbox TTS] All {total_segs} scene voiceovers verified in segment cache — 0s GPU load!", flush=True)

    all_audio = []
    cursor_sec = 0.0
    beat_timings = []

    try:
        with torch.inference_mode():
            for idx, text in enumerate(segments):
                if idx in cached_Map:
                    samples, sr = cached_Map[idx]
                    sample_rate = sr
                else:
                    assert model is not None
                    wav_tensor = model.generate(
                        text.strip(),
                        audio_prompt_path=None,
                        exaggeration=exaggeration,
                        cfg_weight=cfg_weight,
                    )
                    samples = wav_tensor.squeeze().detach().cpu().numpy().astype(np.float32)
                    try:
                        sf.write(str(_seg_cache_path(text)), samples, sample_rate)
                    except Exception:
                        pass

                print(f"[TTS Progress] Beat {idx + 1}/{total_segs}", flush=True)
                seg_dur = len(samples) / float(sample_rate)
                pause_samples = np.zeros(int(pause_sec * sample_rate), dtype=np.float32)
                total_beat_dur = seg_dur + pause_sec

                beat_timings.append(
                    {
                        "beat_index": idx,
                        "text": text.strip(),
                        "start_sec": round(cursor_sec, 3),
                        "end_sec": round(cursor_sec + total_beat_dur, 3),
                        "duration_sec": round(total_beat_dur, 3),
                    }
                )
                all_audio.append(samples)
                all_audio.append(pause_samples)
                cursor_sec += total_beat_dur
    finally:
        if model is not None:
            del model
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    full_waveform = np.concatenate(all_audio) if all_audio else np.zeros(sample_rate, dtype=np.float32)
    peak = float(np.max(np.abs(full_waveform)))
    if peak > 1e-5:
        full_waveform = full_waveform * (0.85 / peak)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), full_waveform, sample_rate)
    apply_bbc_studio_mic_mastering(output_wav)
    return output_wav, beat_timings


def ensure_kokoro_models() -> tuple[Path, Path]:
    """Download open-weight Kokoro-82M ONNX model & voice pack once with strict SHA-256 verification."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    model_path = MODELS_DIR / "kokoro-v1.0.onnx"
    voices_path = MODELS_DIR / "voices-v1.0.bin"

    if not model_path.exists():
        print(f"[TTS] Downloading free local Kokoro-82M voice model to {model_path}...")
        urllib.request.urlretrieve(KOKORO_MODEL_URL, model_path)
    _verify_sha256(model_path, KOKORO_MODEL_SHA256)

    if not voices_path.exists():
        print(f"[TTS] Downloading Kokoro-82M voice pack to {voices_path}...")
        urllib.request.urlretrieve(KOKORO_VOICES_URL, voices_path)
    _verify_sha256(voices_path, KOKORO_VOICES_SHA256)

    return model_path, voices_path


def generate_voiceover_kokoro(
    segments: List[str],
    output_wav: Path,
    voice: str = "bm_george",
    speed: float = 1.03,
    pause_sec: float = 0.28,
) -> tuple[Path, List[dict]]:
    """
    Generate documentary narration locally using Kokoro-82M ONNX ($0, offline, unlimited).
    Returns output_wav path and per-segment timing metadata so visual beats align cleanly!
    """
    from kokoro_onnx import Kokoro

    model_path, voices_path = ensure_kokoro_models()
    kokoro = Kokoro(str(model_path), str(voices_path))

    all_audio = []
    sample_rate = 24000
    cursor_sec = 0.0
    beat_timings = []

    for idx, text in enumerate(segments):
        samples, sr = kokoro.create(text.strip(), voice=voice, speed=speed, lang="en-gb" if voice.startswith("b") else "en-us")
        print(f"[TTS Progress] Beat {idx + 1}/{len(segments)}", flush=True)
        sample_rate = sr
        seg_dur = len(samples) / float(sample_rate)
        pause_samples = np.zeros(int(pause_sec * sample_rate), dtype=np.float32)

        total_beat_dur = seg_dur + pause_sec
        beat_timings.append(
            {
                "beat_index": idx,
                "text": text.strip(),
                "start_sec": round(cursor_sec, 3),
                "end_sec": round(cursor_sec + total_beat_dur, 3),
                "duration_sec": round(total_beat_dur, 3),
            }
        )
        all_audio.append(samples.astype(np.float32))
        all_audio.append(pause_samples)
        cursor_sec += total_beat_dur

    full_waveform = np.concatenate(all_audio) if all_audio else np.zeros(sample_rate, dtype=np.float32)
    # Peak normalize voice cleanly to -1.5 dBFS
    peak = float(np.max(np.abs(full_waveform)))
    if peak > 1e-5:
        full_waveform = full_waveform * (0.84 / peak)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), full_waveform, sample_rate)
    return output_wav, beat_timings


async def _edge_tts_segment(text: str, out_mp3: Path, voice: str = "en-GB-RyanNeural") -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice=voice, rate="+4%")
    await communicate.save(str(out_mp3))


def generate_voiceover_edge(
    segments: List[str],
    output_wav: Path,
    voice: str = "en-GB-RyanNeural",
    pause_sec: float = 0.25,
) -> tuple[Path, List[dict]]:
    """Fallback free neural voiceover via Edge-TTS."""
    import subprocess

    ffmpeg = find_ffmpeg()
    temp_dir = output_wav.parent / "_edge_tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    all_audio = []
    sample_rate = 24000
    cursor_sec = 0.0
    beat_timings = []

    for idx, text in enumerate(segments):
        mp3_path = temp_dir / f"seg_{idx:02d}.mp3"
        wav_path = temp_dir / f"seg_{idx:02d}.wav"
        asyncio.run(_edge_tts_segment(text.strip(), mp3_path, voice=voice))
        subprocess.run(
            [ffmpeg, "-y", "-i", str(mp3_path), "-ar", str(sample_rate), "-ac", "1", str(wav_path)],
            check=True,
            capture_output=True,
        )
        samples, _ = sf.read(str(wav_path), dtype="float32")
        seg_dur = len(samples) / float(sample_rate)
        pause_samples = np.zeros(int(pause_sec * sample_rate), dtype=np.float32)
        total_beat_dur = seg_dur + pause_sec

        beat_timings.append(
            {
                "beat_index": idx,
                "text": text.strip(),
                "start_sec": round(cursor_sec, 3),
                "end_sec": round(cursor_sec + total_beat_dur, 3),
                "duration_sec": round(total_beat_dur, 3),
            }
        )
        all_audio.append(samples)
        all_audio.append(pause_samples)
        cursor_sec += total_beat_dur

    full_waveform = np.concatenate(all_audio)
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), full_waveform, sample_rate)
    return output_wav, beat_timings


BGM_MOOD_PRESETS = {
    "investigative": {
        "chord_len": 4.6,
        "pulse_sec": 0.78,
        "pulse_gain": 0.075,
        "chords": [
            [73.42, 146.83, 220.00, 261.63, 329.63],  # Dm9
            [58.27, 116.54, 174.61, 220.00, 293.66],  # Bbmaj7
            [98.00, 146.83, 220.00, 293.66, 349.23],  # Gm9
            [110.00, 164.81, 220.00, 293.66, 329.63],  # Asus4
        ],
    },
    "aerospace": {
        "chord_len": 5.8,
        "pulse_sec": 0.0,  # Weightless floating ambient pad (no ticking pulse)
        "pulse_gain": 0.0,
        "chords": [
            [55.00, 110.00, 164.81, 246.94, 329.63],  # Am9
            [43.65, 130.81, 174.61, 220.00, 329.63],  # Fmaj7(#11)
            [65.41, 130.81, 196.00, 246.94, 293.66],  # Cmaj9
            [82.41, 123.47, 164.81, 220.00, 246.94],  # Esus4
        ],
    },
    "tension": {
        "chord_len": 5.0,
        "pulse_sec": 1.10,
        "pulse_gain": 0.085,
        "chords": [
            [65.41, 130.81, 196.00, 233.08, 293.66],  # Cm9
            [51.91, 103.83, 155.56, 196.00, 261.63],  # Abmaj7
            [43.65, 87.31, 130.81, 174.61, 207.65],   # Fm7
            [49.00, 98.00, 146.83, 196.00, 261.63],   # Gsus4
        ],
    },
    "historical": {
        "chord_len": 5.2,
        "pulse_sec": 0.92,
        "pulse_gain": 0.05,
        "chords": [
            [49.00, 98.00, 146.83, 220.00, 293.66],   # Gm9
            [77.78, 155.56, 233.08, 293.66, 349.23],  # Ebmaj7
            [58.27, 116.54, 174.61, 261.63, 293.66],  # Bbsus2
            [73.42, 146.83, 220.00, 293.66, 392.00],  # Dsus4
        ],
    },
}


def synthesize_documentary_bgm(
    duration_sec: float,
    beat_cut_times: List[float],
    output_wav: Path,
    mood: str = "investigative",
    sample_rate: int = 44100,
) -> Path:
    """
    Synthesize 100% original, copyright-free subtle documentary ambient underscore tailored to the story's `mood`.
    Zero risk of YouTube Content ID claims forever.
    """
    preset = BGM_MOOD_PRESETS.get(mood, BGM_MOOD_PRESETS["investigative"])
    total_samples = int(np.ceil((duration_sec + 1.5) * sample_rate))
    t = np.linspace(0.0, total_samples / sample_rate, total_samples, endpoint=False)

    chords = preset["chords"]
    chord_len_sec = float(preset["chord_len"])
    left = np.zeros(total_samples, dtype=np.float64)
    right = np.zeros(total_samples, dtype=np.float64)

    num_blocks = int(np.ceil((total_samples / sample_rate) / chord_len_sec))
    for b in range(num_blocks):
        start_s = b * chord_len_sec
        end_s = min((b + 1) * chord_len_sec + 0.8, total_samples / sample_rate)
        i0 = int(start_s * sample_rate)
        i1 = int(end_s * sample_rate)
        if i1 <= i0:
            continue

        seg_t = t[i0:i1] - start_s
        seg_dur = (i1 - i0) / sample_rate
        # Smooth crossfade envelope
        env = np.sin(np.pi * np.clip(seg_t / seg_dur, 0.0, 1.0)) ** 0.7

        freqs = chords[b % len(chords)]
        pad_l = np.zeros_like(seg_t)
        pad_r = np.zeros_like(seg_t)
        for idx, f in enumerate(freqs):
            detune = 1.0 + (idx - 2) * 0.0012
            lfo = 0.85 + 0.15 * np.sin(2 * np.pi * (0.18 + 0.05 * idx) * seg_t)
            amp = 0.28 / (1.0 + 0.45 * idx)
            pad_l += amp * lfo * np.sin(2 * np.pi * f * seg_t)
            pad_r += amp * lfo * np.sin(2 * np.pi * (f * detune) * seg_t + 0.35)

        left[i0:i1] += pad_l * env
        right[i0:i1] += pad_r * env

    # Optional subtle rhythm pulse (varied per mood; disabled on weightless 'aerospace' mood)
    if float(preset["pulse_sec"]) > 0.05:
        pulse_interval = int(float(preset["pulse_sec"]) * sample_rate)
        tick_len = int(0.06 * sample_rate)
        tick_t = np.linspace(0, 0.06, tick_len, endpoint=False)
        tick_wave = float(preset["pulse_gain"]) * np.sin(2 * np.pi * 88.0 * tick_t) * np.exp(-55.0 * tick_t)
        for pos in range(0, total_samples - tick_len, pulse_interval):
            left[pos : pos + tick_len] += tick_wave
            right[pos : pos + tick_len] += tick_wave

    # Soft cinematic sub-swell / whoosh on each visual beat transition
    swell_len = int(0.38 * sample_rate)
    swell_t = np.linspace(0, 0.38, swell_len, endpoint=False)
    rng = np.random.default_rng(42)
    noise = rng.normal(0.0, 1.0, swell_len)
    # Simple moving-average lowpass for warm air whoosh
    kernel = np.ones(45) / 45.0
    filtered_noise = np.convolve(noise, kernel, mode="same")
    swell_env = np.sin(np.pi * (swell_t / 0.38)) ** 2
    sub_drop = np.sin(2 * np.pi * (130.0 - 70.0 * (swell_t / 0.38)) * swell_t)
    whoosh = (0.14 * filtered_noise + 0.12 * sub_drop) * swell_env

    for cut_sec in beat_cut_times:
        center = int(cut_sec * sample_rate)
        s0 = max(0, center - swell_len // 2)
        s1 = min(total_samples, s0 + swell_len)
        w_slice = whoosh[: s1 - s0]
        left[s0:s1] += w_slice
        right[s0:s1] += w_slice * 0.95

    # Smooth fade-in and fade-out
    fade_in = min(int(0.8 * sample_rate), total_samples)
    fade_out = min(int(1.4 * sample_rate), total_samples)
    left[:fade_in] *= np.linspace(0.0, 1.0, fade_in)
    right[:fade_in] *= np.linspace(0.0, 1.0, fade_in)
    left[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)
    right[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)

    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo)))
    if peak > 1e-6:
        stereo = stereo * (0.65 / peak)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), stereo.astype(np.float32), sample_rate)
    return output_wav
