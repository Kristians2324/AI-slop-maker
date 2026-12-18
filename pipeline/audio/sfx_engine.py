"""
Motion-Synced Documentary Sound Design & Foley Engine (`pipeline/audio/sfx_engine.py`).

100% original mathematical synthesis (copyright-free, zero Content ID risk).
Automatically inspects each scene's geometry & data direction (rising graphs, plummeting gauges,
staggered bar comparisons, timeline node pop-ins, multi-line highlighter wipes, evidence callout
locks, and vector diagrams) to place frame-accurate, tactile, non-fatiguing sound effects.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import numpy as np
import soundfile as sf

SR = 44100
SFX_ENGINE_VERSION = "v2_motion_synced_foley"


def _t(dur: float) -> np.ndarray:
    return np.arange(max(1, int(dur * SR))) / SR


def _lowpass_ma(sig: np.ndarray, width: int) -> np.ndarray:
    w = max(2, int(width))
    return np.convolve(sig, np.ones(w) / w, mode="same")


def _tactile_tick(freq_hz: float, dur: float = 0.042, brightness: float = 0.35) -> np.ndarray:
    """Warm marimba/glass-style documentary UI pluck tick (pleasant, crisp, non-piercing)."""
    t = _t(dur)
    fundamental = np.sin(2 * np.pi * freq_hz * t) * np.exp(-t * 85.0)
    overtone = brightness * np.sin(2 * np.pi * (freq_hz * 2.0) * t) * np.exp(-t * 155.0)
    transient = 0.22 * np.sin(2 * np.pi * (freq_hz * 3.1) * t) * np.exp(-t * 320.0)
    env_attack = np.minimum(1.0, t / 0.0025)
    return (fundamental + overtone + transient) * env_attack


def whoosh(seed: int = 5) -> np.ndarray:
    """Velvet low-passed air transition between documentary scenes."""
    dur = 0.30
    t = _t(dur)
    rng = np.random.default_rng(seed)
    soft_air = _lowpass_ma(rng.normal(0, 1, len(t)), 34)
    warm_body = 0.18 * np.sin(2 * np.pi * (125 - 35 * (t / dur)) * t)
    env = np.sin(np.pi * t / dur) ** 2.1
    return 0.46 * (soft_air + warm_body) * env


def shutter() -> np.ndarray:
    """Crisp 35mm archival camera / slide-projector click."""
    t = _t(0.095)
    rng = np.random.default_rng(11)
    click1 = np.exp(-t * 150) * _lowpass_ma(rng.normal(0, 0.85, len(t)), 5)
    click2 = np.roll(np.exp(-t * 180) * _lowpass_ma(rng.normal(0, 0.55, len(t)), 6), int(0.030 * SR))
    click2[: int(0.030 * SR)] = 0.0
    body = 0.30 * np.sin(2 * np.pi * 195 * t) * np.exp(-t * 80)
    return 0.62 * (click1 + click2 + body)


def target_lock() -> np.ndarray:
    """Satisfying two-tick evidence callout lock-on sound (synced to t=0.45s photo brackets)."""
    dur = 0.22
    out = np.zeros(int(dur * SR), dtype=np.float64)
    t1 = _tactile_tick(660.0, 0.045, brightness=0.40)
    t2 = _tactile_tick(990.0, 0.075, brightness=0.45)
    out[: len(t1)] += 0.55 * t1
    i2 = int(0.068 * SR)
    out[i2 : i2 + len(t2)] += 0.72 * t2
    return out


def paper_slide() -> np.ndarray:
    """Subtle primary-source document / blueprint sheet slide-in rustle."""
    dur = 0.22
    t = _t(dur)
    rng = np.random.default_rng(17)
    raw = rng.normal(0, 1, len(t))
    crisp = _lowpass_ma(raw, 7) - _lowpass_ma(raw, 36)
    env = np.sin(np.pi * (t / dur)) ** 1.5
    return 0.36 * crisp * env


def marker() -> np.ndarray:
    """Felt highlighter wipe across archival paper."""
    dur = 0.38
    t = _t(dur)
    rng = np.random.default_rng(19)
    raw = rng.normal(0, 1, len(t))
    band = _lowpass_ma(raw, 9) - _lowpass_ma(raw, 42)
    env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 1.35
    return 0.48 * band * env


def callout_pop() -> np.ndarray:
    """Tactile UI pop-chime when a headline stat pill or conclusion banner snaps onto screen."""
    dur = 0.18
    t = _t(dur)
    sweep_f = 420.0 + 360.0 * np.minimum(1.0, t / 0.032)
    phase = np.cumsum(sweep_f) / SR
    pop = 0.55 * np.sin(2 * np.pi * phase) * np.exp(-t * 36.0)
    sparkle = 0.24 * np.sin(2 * np.pi * 1160.0 * t) * np.exp(-t * 55.0)
    return (pop + sparkle) * np.minimum(1.0, t / 0.002)


def graph_rise(dur: float = 0.88, steps: int = 11) -> np.ndarray:
    """
    Pitch-ascending counter ticks + warm harmonic swell + peak chime
    for rising bars, climbing trend lines, and positive engineering ratings.
    """
    n = int(dur * SR)
    out = np.zeros(n, dtype=np.float64)
    t = np.arange(n) / SR

    # Subtle rising warm synth bed underneath the ticks
    glide_f = 220.0 + 220.0 * (t / dur) ** 0.85
    glide_phase = np.cumsum(glide_f) / SR
    bed = 0.14 * np.sin(2 * np.pi * glide_phase) * np.sin(np.pi * (t / dur)) ** 1.2
    out += bed

    # Musical pentatonic-inspired ascending pitch curve matching ease-out animation speed
    for k in range(steps):
        frac = k / max(1, steps - 1)
        # Ticks fire rapidly at start and settle smoothly near peak (matches ease_out_cubic!)
        time_pos = (dur * 0.84) * (frac ** 1.22)
        freq = 370.0 * (2.0 ** (frac * 1.15))  # ~F#4 up to ~D#5
        tick = _tactile_tick(freq, dur=0.045, brightness=0.32 + 0.18 * frac)
        i0 = min(n - 1, int(time_pos * SR))
        i1 = min(n, i0 + len(tick))
        gain = 0.42 + 0.26 * frac
        out[i0:i1] += gain * tick[: i1 - i0]

    # Soft peak lock-in harmonic chime at end of climb
    chime_t = _t(0.24)
    chime = (
        0.34 * np.sin(2 * np.pi * 880.0 * chime_t) * np.exp(-chime_t * 16.0)
        + 0.20 * np.sin(2 * np.pi * 1318.5 * chime_t) * np.exp(-chime_t * 22.0)
    )
    c0 = min(n - 1, int(dur * 0.86 * SR))
    c1 = min(n, c0 + len(chime))
    out[c0:c1] += chime[: c1 - c0]
    return out


def graph_drop(dur: float = 0.96, steps: int = 11) -> np.ndarray:
    """
    Pitch-descending counter ticks + downward analog glide + danger-zone landing pulse
    for dropping graphs, shortfalls, and critical failure thresholds.
    """
    n = int(dur * SR)
    out = np.zeros(n, dtype=np.float64)
    t = np.arange(n) / SR

    # Smooth descending analog pitch glide
    glide_f = 360.0 * np.exp(-1.15 * (t / dur)) + 55.0
    glide_phase = np.cumsum(glide_f) / SR
    bed = 0.20 * np.sin(2 * np.pi * glide_phase) * np.sin(np.pi * (t / dur)) ** 1.1
    out += bed

    # Descending tactile ticks stepping down into the danger threshold
    for k in range(steps):
        frac = k / max(1, steps - 1)
        time_pos = (dur * 0.82) * (frac ** 1.08)
        freq = 760.0 * (0.42 ** frac)  # 760 Hz stepping down to ~319 Hz
        tick = _tactile_tick(freq, dur=0.048, brightness=0.28)
        i0 = min(n - 1, int(time_pos * SR))
        i1 = min(n, i0 + len(tick))
        out[i0:i1] += (0.56 - 0.10 * frac) * tick[: i1 - i0]

    # Soft low sub-bass impact + subtle double caution pip at bottom of drop
    land_t = _t(0.32)
    sub_f = 96.0 * np.exp(-land_t * 6.0) + 40.0
    sub_p = np.cumsum(sub_f) / SR
    thud = 0.52 * np.sin(2 * np.pi * sub_p) * np.exp(-land_t * 7.5)
    pip = 0.22 * np.sin(2 * np.pi * 480.0 * land_t) * (
        np.exp(-land_t * 45.0) + 0.8 * np.exp(-np.maximum(0.0, land_t - 0.075) * 45.0) * (land_t >= 0.075)
    )
    c0 = min(n - 1, int(dur * 0.82 * SR))
    c1 = min(n, c0 + len(thud))
    out[c0:c1] += (thud + pip)[: c1 - c0]
    return out


def telemetry() -> np.ndarray:
    """Precision radar / schematic vector data-stream pulses."""
    dur = 0.62
    t = _t(dur)
    out = np.zeros_like(t)
    freqs = (620.0, 690.0, 780.0, 880.0, 980.0, 1100.0, 1100.0)
    for k, f_hz in enumerate(freqs):
        i0 = int(k * 0.082 * SR)
        tick = _tactile_tick(f_hz, dur=0.036, brightness=0.30)
        seg_len = min(len(tick), len(t) - i0)
        if seg_len > 0:
            out[i0 : i0 + seg_len] += 0.45 * tick[:seg_len]
    return out


def sub_pulse() -> np.ndarray:
    """Deep cinematic sub-bass tension pulse for high-stakes reveals."""
    t = _t(0.68)
    freq = 94 * np.exp(-t * 2.5) + 38
    phase = np.cumsum(freq) / SR
    return 0.65 * np.sin(2 * np.pi * phase) * np.exp(-t * 4.2)


def typewriter() -> np.ndarray:
    """Crisp archival teletype / dossier keystroke burst."""
    t = _t(0.42)
    rng = np.random.default_rng(29)
    out = np.zeros_like(t)
    for offset in (0.0, 0.082, 0.155, 0.245, 0.32):
        i0 = int(offset * SR)
        seg_len = min(int(0.030 * SR), len(t) - i0)
        if seg_len > 0:
            st = np.arange(seg_len) / SR
            burst = _lowpass_ma(rng.normal(0, 0.65, seg_len), 5) * np.exp(-st * 200)
            tone = 0.22 * np.sin(2 * np.pi * 1650 * st) * np.exp(-st * 240)
            out[i0 : i0 + seg_len] += burst + tone
    return 0.58 * out


def archive_stamp() -> np.ndarray:
    """Low mechanical dossier stamp thud."""
    t = _t(0.24)
    rng = np.random.default_rng(41)
    thud = 0.72 * np.sin(2 * np.pi * 108 * t) * np.exp(-t * 26)
    paper = 0.30 * _lowpass_ma(rng.normal(0, 1, len(t)), 8) * np.exp(-t * 95)
    return 0.62 * (thud + paper)


def milestone_chime() -> np.ndarray:
    """Warm documentary harmonic bell for active timeline milestones."""
    t = _t(0.38)
    c1 = 0.46 * np.sin(2 * np.pi * 587.33 * t) * np.exp(-t * 10.5)  # D5
    c2 = 0.32 * np.sin(2 * np.pi * 880.00 * t) * np.exp(-t * 13.5)  # A5
    c3 = 0.16 * np.sin(2 * np.pi * 1174.66 * t) * np.exp(-t * 18.0)  # D6
    return (c1 + c2 + c3) * np.minimum(1.0, t / 0.003)


EFFECTS = {
    "whoosh": whoosh,
    "shutter": shutter,
    "target_lock": target_lock,
    "paper_slide": paper_slide,
    "marker": marker,
    "callout_pop": callout_pop,
    "graph_rise": graph_rise,
    "graph_drop": graph_drop,
    "telemetry": telemetry,
    "sub_pulse": sub_pulse,
    "typewriter": typewriter,
    "archive_stamp": archive_stamp,
    "milestone_chime": milestone_chime,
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


def build_sfx_track(beats: List[dict], total_sec: float, out_wav: Path, gag_offset: float = 0.36) -> Path:
    """
    Build a complete, frame-accurate stereo Foley & UI sound-design track automatically
    choreographed to every beat's visual animations and data direction (rising vs. falling).
    """
    n = int((total_sec + 1.5) * SR)
    mix = np.zeros(n, dtype=np.float64)

    def place_clip(clip: np.ndarray, at: float, gain: float = 1.0) -> None:
        if at < 0.0 or at >= total_sec + 0.5:
            return
        scaled = clip * gain
        i0 = max(0, int(at * SR))
        i1 = min(n, i0 + len(scaled))
        if i1 > i0:
            mix[i0:i1] += scaled[: i1 - i0]

    def place(name: str, at: float, gain: float = 1.0) -> None:
        if name in EFFECTS:
            place_clip(EFFECTS[name](), at, gain)

    for i, beat in enumerate(beats):
        start = float(beat.get("start_sec", 0.0))
        dur = max(1.5, float(beat.get("duration_sec", 5.0)))
        end_guard = start + dur - 0.18
        stype = str(beat.get("scene_type", "archival_photo"))
        explicit_sfx = str((beat.get("gag") or {}).get("sfx", "")).strip()

        # 1. Soft non-fatiguing transition breath between scenes (varied seed so cuts never sound cloned)
        if i > 0:
            place_clip(whoosh(seed=5 + (i % 7) * 3), max(0.0, start - 0.06), 0.36)

        # 2. Scene- & Animation-Matched Sound Choreography
        if stype == "data_chart":
            bars = beat.get("bars") or []
            vals = [float(b.get("value", 0.0)) for b in bars if isinstance(b, dict) and "value" in b]
            # Detect whether the chart tells a RISING story or a DROPPING / SHORTFALL story!
            if len(vals) >= 2:
                for b_idx in range(min(4, len(vals))):
                    bar_t = start + 0.18 + b_idx * 0.28
                    if bar_t >= end_guard:
                        break
                    if b_idx == 0:
                        # First baseline bar smoothly ticks up into place
                        place_clip(graph_rise(dur=0.62, steps=7), bar_t, 0.58)
                    else:
                        # Subsequent comparison bar rises HIGHER (climb sound) or DROPS LOWER (drop sound)!
                        if vals[b_idx] < vals[b_idx - 1] * 0.92:
                            place_clip(graph_drop(dur=0.78, steps=9), bar_t, 0.88)
                        else:
                            place_clip(graph_rise(dur=0.78, steps=9), bar_t, 0.85)
            else:
                place_clip(graph_rise(dur=0.82, steps=9), start + 0.20, 0.82)

            # Synced pop when the bottom conclusion callout banner snaps in at t = 1.0s
            if beat.get("chart_callout") and (start + 1.02) < end_guard:
                place("callout_pop", start + 1.02, 0.72)

        elif stype == "altitude_gauge":
            safe_v = float(beat.get("gauge_safe", 100.0))
            actual_v = float(beat.get("gauge_actual", 50.0))
            anim_dur = min(1.35, max(0.80, dur * 0.24))
            # Synced directly to t = 0.35s when the gauge needle/pointer sweeps UP or PLUNGES DOWN!
            if actual_v >= safe_v:
                place_clip(graph_rise(dur=anim_dur, steps=11), start + 0.35, 0.90)
            else:
                place_clip(graph_drop(dur=anim_dur, steps=11), start + 0.35, 0.92)
                if explicit_sfx == "sub_pulse":
                    place("sub_pulse", start + 0.35 + anim_dur * 0.78, 0.65)

        elif stype == "document_highlight":
            place("paper_slide", start + 0.06, 0.65)
            # Synced to t = 0.35s highlighter wipe across the primary-source quote
            place("marker", start + 0.36, 0.88)
            quote_len = len(str(beat.get("doc_quote", "")))
            if quote_len > 70 and (start + 0.86) < end_guard:
                place("marker", start + 0.86, 0.70)
            if (start + 1.46) < end_guard:
                if explicit_sfx == "archive_stamp":
                    place("archive_stamp", start + 1.44, 0.78)
                else:
                    place("callout_pop", start + 1.44, 0.45)

        elif stype == "timeline_scroll":
            events = beat.get("events") or []
            active_idx = int(beat.get("active_index", max(0, len(events) - 1)))
            # Each timeline node pops onto screen at t = idx * 0.18s in vox_archival_renderer!
            for ev_i in range(min(6, len(events))):
                ev_t = start + 0.10 + ev_i * 0.18
                if ev_t >= end_guard:
                    break
                pitch = 460.0 + ev_i * 75.0
                place_clip(_tactile_tick(pitch, dur=0.045, brightness=0.35), ev_t, 0.55)
                if ev_i == active_idx:
                    place("milestone_chime", ev_t + 0.04, 0.72)

        elif stype == "map_route":
            # Vector / storm track / wind load diagram sweep + metric footer lock-in
            place("telemetry", start + 0.24, 0.78)
            mode = str(beat.get("diagram_mode", "")).lower()
            if mode in ("structural_wind", "storm_track") and (start + 0.88) < end_guard:
                place("sub_pulse", start + 0.88, 0.52)
            if beat.get("route_metric") and (start + 1.25) < end_guard:
                place("callout_pop", start + 1.25, 0.62)

        else:
            # archival_photo (and any custom visual slide)
            if explicit_sfx in EFFECTS and explicit_sfx != "shutter":
                place(explicit_sfx, start + 0.26, 0.78)
            else:
                place("shutter", start + 0.22, 0.75)
            # If the photo has an animated callout bracket/circle (draws at t = 0.45s), lock onto it audibly!
            if beat.get("callout") and (start + 0.48) < end_guard:
                place("target_lock", start + 0.48, 0.78)

    peak = float(np.max(np.abs(mix)))
    if peak > 1e-6:
        mix *= 0.85 / peak
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), np.stack([mix, mix], axis=1).astype(np.float32), SR)
    return out_wav
