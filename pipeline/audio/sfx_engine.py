"""
Synthesized Documentary Foley Sound Effects (`pipeline/audio/sfx_engine.py`).
100% original mathematical synthesis (copyright-free, zero Content ID risk).
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import numpy as np
import soundfile as sf

SR = 44100


def _t(dur: float) -> np.ndarray:
    return np.arange(int(dur * SR)) / SR


def whoosh() -> np.ndarray:
    """Subtle air-transition whoosh between documentary beats."""
    t = _t(0.35)
    rng = np.random.default_rng(5)
    noise = np.convolve(rng.normal(0, 1, len(t)), np.ones(22) / 22, mode="same")
    return 0.5 * noise * np.sin(np.pi * t / 0.35) ** 2


def shutter() -> np.ndarray:
    """Archival slide-projector / mechanical 35mm camera shutter click."""
    t = _t(0.09)
    rng = np.random.default_rng(11)
    click1 = np.exp(-t * 140) * rng.normal(0, 0.7, len(t))
    click2 = np.roll(np.exp(-t * 170) * rng.normal(0, 0.45, len(t)), int(0.032 * SR))
    click2[: int(0.032 * SR)] = 0.0
    body = 0.25 * np.sin(2 * np.pi * 180 * t) * np.exp(-t * 75)
    return 0.55 * (click1 + click2 + body)


def marker() -> np.ndarray:
    """Felt highlighter wipe across primary-source archival document."""
    t = _t(0.36)
    rng = np.random.default_rng(19)
    raw = rng.normal(0, 1, len(t))
    band = np.convolve(raw, np.ones(10) / 10, mode="same") - np.convolve(raw, np.ones(45) / 45, mode="same")
    env = np.sin(np.pi * np.clip(t / 0.36, 0, 1)) ** 1.4
    return 0.42 * band * env


def telemetry() -> np.ndarray:
    """Precision documentary data-counter / radar telemetry ticks."""
    t = _t(0.48)
    out = np.zeros_like(t)
    for k in range(6):
        i0 = int(k * 0.072 * SR)
        seg_len = min(int(0.025 * SR), len(t) - i0)
        if seg_len > 0:
            st = np.arange(seg_len) / SR
            out[i0 : i0 + seg_len] += 0.32 * np.sin(2 * np.pi * 1350 * st) * np.exp(-st * 180)
    return out


def sub_pulse() -> np.ndarray:
    """Deep cinematic sub-bass tension pulse for critical thresholds."""
    t = _t(0.65)
    freq = 92 * np.exp(-t * 2.4) + 38
    phase = np.cumsum(freq) / SR
    return 0.65 * np.sin(2 * np.pi * phase) * np.exp(-t * 4.5)


def typewriter() -> np.ndarray:
    """Crisp archival teletype / dossier keystroke burst."""
    t = _t(0.42)
    rng = np.random.default_rng(29)
    out = np.zeros_like(t)
    for offset in (0.0, 0.085, 0.16, 0.255, 0.33):
        i0 = int(offset * SR)
        seg_len = min(int(0.028 * SR), len(t) - i0)
        if seg_len > 0:
            st = np.arange(seg_len) / SR
            burst = rng.normal(0, 0.65, seg_len) * np.exp(-st * 210)
            tone = 0.25 * np.sin(2 * np.pi * 2200 * st) * np.exp(-st * 260)
            out[i0 : i0 + seg_len] += burst + tone
    return 0.55 * out


def archive_stamp() -> np.ndarray:
    """Low mechanical dossier stamp thud."""
    t = _t(0.24)
    rng = np.random.default_rng(41)
    thud = 0.7 * np.sin(2 * np.pi * 110 * t) * np.exp(-t * 28)
    paper = 0.35 * rng.normal(0, 1, len(t)) * np.exp(-t * 95)
    return 0.6 * (thud + paper)


EFFECTS = {
    "whoosh": whoosh,
    "shutter": shutter,
    "marker": marker,
    "telemetry": telemetry,
    "sub_pulse": sub_pulse,
    "typewriter": typewriter,
    "archive_stamp": archive_stamp,
}


def export_sfx_library(dest_dir: Path) -> Dict[str, str]:
    """Export individual reusable Foley `.wav` files into `assets/sfx_library/`."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    exported: Dict[str, str] = {}
    for name, fn in EFFECTS.items():
        wav_path = dest_dir / f"{name}.wav"
        samples = fn().astype(np.float32)
        sf.write(str(wav_path), np.stack([samples, samples], axis=1), SR)
        exported[name] = str(wav_path)
    return exported


def build_sfx_track(beats: List[dict], total_sec: float, out_wav: Path, gag_offset: float = 0.40) -> Path:
    n = int((total_sec + 1.0) * SR)
    mix = np.zeros(n, dtype=np.float64)

    def place(name: str, at: float, gain: float) -> None:
        fx = EFFECTS[name]() * gain
        i0 = max(0, int(at * SR))
        i1 = min(n, i0 + len(fx))
        mix[i0:i1] += fx[: i1 - i0]

    for i, beat in enumerate(beats):
        start = float(beat.get("start_sec", 0.0))
        if i > 0:
            place("whoosh", max(0.0, start - 0.06), 0.45)
        name = beat.get("gag", {}).get("sfx")
        if name in EFFECTS:
            place(name, start + gag_offset, 1.0)

    peak = float(np.max(np.abs(mix)))
    if peak > 1e-6:
        mix *= 0.8 / peak
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), np.stack([mix, mix], axis=1).astype(np.float32), SR)
    return out_wav
