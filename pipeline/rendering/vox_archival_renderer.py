"""
60 FPS Topic-Adaptive Archival & Motion-Graphics Renderer (`"style": "vox_archival"`).
Supports BOTH `"9:16"` (1080x1920 Vertical Shorts) AND `"16:9"` (1920x1080 Widescreen Documentaries)!

Topic-Matched Visual Themes (`"visual_theme"` in `project.json` + automatic topic detection + per-episode slug variation):
  • `blueprint`   — Architectural / Civil & Structural Engineering (Prussian cyanotype drafting table, chalk grid, dimension ticks, steel/amber accents)
  • `aerospace`   — Spaceflight / Astronomy / Rocketry (Deep cosmos starfield, mission telemetry grid, orbital accents — strictly for space topics!)
  • `maritime`    — Aviation / Naval / Weather / Expeditions (Nautical storm-chart slate, compass degree ticks, isobar contours, brass/seafoam accents)
  • `financial`   — Computing / Wall Street / Cyber / Economics (Terminal charcoal-emerald, ledger rules, phosphor-amber & market accents)
  • `industrial`  — Mechanical / Energy / Infrastructure / Manufacturing (Gunmetal steel plate, technical bevels, safety-amber & oxide-red accents)
  • `archival`    — Classic History / Biographies / Science / Medicine (Warm museum walnut-charcoal, archival matte framing, brass & parchment accents)

6 Dynamic Scene Types (with domain-specific sub-modes & guaranteed overflow-safe text fitting):
  1. `archival_photo`      — Framed archival photo on themed canvas + 60 FPS zoom/pan + animated evidence callout
  2. `document_highlight`  — Themed primary-source document / engineering change-order / newspaper clipping + animated highlighter wipe
  3. `data_chart`          — Themed animated comparison chart with live ticking counters & overflow-safe wrapped callout banner
  4. `map_route`           — Domain-adaptive diagram (`structural_wind` building blueprint, `storm_track` coastal radar, `system_flow` schematic, or `orbital_arc` for space)
  5. `altitude_gauge`      — Domain-adaptive threshold meter with topic-accurate labels (`safe_label`, `actual_label`) & auto-scaled ticks
  6. `timeline_scroll`     — Historical milestone timeline (vertical in 9:16, horizontal widescreen in 16:9)
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from pipeline.assets.multi_source_fetcher import fetch_best_archival_image
from pipeline.config import CREDENTIALS_DIR, find_ffmpeg

FPS = 60
_FONTS: Dict[tuple, ImageFont.FreeTypeFont] = {}
_THEMED_BASES: Dict[Tuple[int, int, str, int], Image.Image] = {}
_SCALED_CACHE: Dict[tuple, Image.Image] = {}

VALID_VISUAL_THEMES = {"blueprint", "aerospace", "maritime", "financial", "industrial", "archival"}


def _visual_controls(project: dict = None, beat: dict = None) -> dict:
    defaults = {
        "visual_image_motion": "still",
        "visual_callouts": "off",
        "visual_charts": "necessary",
    }
    settings_path = CREDENTIALS_DIR / "studio_settings.json"
    if settings_path.exists():
        try:
            defaults.update(json.loads(settings_path.read_text(encoding="utf-8")))
        except Exception:
            pass
    project_controls = (project or {}).get("visual_controls", {}) if isinstance(project, dict) else {}
    beat_controls = (beat or {}).get("visual_controls", {}) if isinstance(beat, dict) else {}
    if isinstance(project_controls, dict):
        for key, value in project_controls.items():
            defaults[str(key)] = value
    if isinstance(beat_controls, dict):
        for key, value in beat_controls.items():
            defaults[str(key)] = value
    if "image_motion" in defaults:
        defaults["visual_image_motion"] = defaults["image_motion"]
    if "callouts" in defaults:
        defaults["visual_callouts"] = defaults["callouts"]
    if "charts" in defaults:
        defaults["visual_charts"] = defaults["charts"]
    return {
        "image_motion": str(defaults.get("visual_image_motion", "still")).lower(),
        "callouts": str(defaults.get("visual_callouts", "off")).lower(),
        "charts": str(defaults.get("visual_charts", "necessary")).lower(),
    }


def _chart_is_necessary(beat: dict) -> bool:
    explicit = beat.get("chart_necessary")
    if explicit is False:
        return False

    stype = beat.get("scene_type")
    if stype == "altitude_gauge":
        try:
            actual = float(beat.get("gauge_actual", 0))
            maximum = float(beat.get("gauge_max", 0))
        except (TypeError, ValueError):
            return False
        return maximum > 0 and bool(str(beat.get("safe_label", "")).strip() or str(beat.get("actual_label", "")).strip())

    if stype != "data_chart":
        return False
    bars = beat.get("bars") if isinstance(beat.get("bars"), list) else []
    values = []
    for bar in bars:
        try:
            values.append(float(bar.get("value")))
        except (TypeError, ValueError, AttributeError):
            return False
    if len(values) < 2:
        return False
    if explicit is True:
        return True
    return max(values) != min(values)

THEME_PALETTES: Dict[str, dict] = {
    "blueprint": {
        "bg": (19, 58, 106),
        "bg_alt": (23, 66, 118),
        "grid_minor": (38, 86, 146),
        "grid_major": (68, 128, 196),
        "border_line": (118, 182, 242),
        "accent": (252, 194, 62),
        "accent_alt": (155, 222, 255),
        "card_bg": (14, 42, 80, 242),
        "card_outline": (110, 174, 236, 255),
        "track_bg": (28, 72, 126, 255),
        "bar_primary": (118, 206, 255),
        "bar_warn": (252, 188, 58),
        "bar_danger": (244, 92, 78),
        "photo_matte": (238, 245, 252, 255),
        "photo_border": (112, 174, 232, 255),
        "doc_paper": (240, 246, 252, 255),
        "doc_header": (16, 48, 88, 255),
        "highlight": (255, 214, 66, 190),
        "pill_radius": 3,
        "header_style": "title_block",
    },
    "aerospace": {
        "bg": (9, 13, 24),
        "bg_alt": (12, 17, 30),
        "grid_minor": (18, 26, 42),
        "grid_major": (30, 44, 68),
        "border_line": (60, 86, 126),
        "accent": (255, 206, 72),
        "accent_alt": (72, 196, 255),
        "card_bg": (15, 21, 36, 238),
        "card_outline": (56, 80, 118, 255),
        "track_bg": (25, 36, 56, 255),
        "bar_primary": (64, 196, 255),
        "bar_warn": (255, 196, 68),
        "bar_danger": (255, 82, 82),
        "photo_matte": (242, 240, 234, 255),
        "photo_border": (65, 78, 98, 255),
        "doc_paper": (244, 240, 228, 255),
        "doc_header": (24, 34, 52, 255),
        "highlight": (255, 220, 55, 185),
        "pill_radius": 14,
        "header_style": "telemetry_pill",
    },
    "maritime": {
        "bg": (14, 46, 58),
        "bg_alt": (18, 54, 68),
        "grid_minor": (28, 74, 92),
        "grid_major": (46, 104, 126),
        "border_line": (96, 168, 190),
        "accent": (242, 196, 88),
        "accent_alt": (110, 228, 220),
        "card_bg": (13, 38, 49, 242),
        "card_outline": (86, 154, 176, 255),
        "track_bg": (24, 64, 80, 255),
        "bar_primary": (96, 218, 214),
        "bar_warn": (240, 192, 82),
        "bar_danger": (242, 94, 82),
        "photo_matte": (242, 239, 229, 255),
        "photo_border": (88, 136, 152, 255),
        "doc_paper": (245, 239, 224, 255),
        "doc_header": (18, 50, 62, 255),
        "highlight": (246, 208, 74, 185),
        "pill_radius": 8,
        "header_style": "editorial_rule",
    },
    "financial": {
        "bg": (12, 34, 28),
        "bg_alt": (16, 42, 34),
        "grid_minor": (24, 58, 48),
        "grid_major": (40, 88, 72),
        "border_line": (82, 156, 128),
        "accent": (248, 196, 68),
        "accent_alt": (78, 228, 162),
        "card_bg": (12, 30, 25, 242),
        "card_outline": (74, 142, 118, 255),
        "track_bg": (22, 54, 45, 255),
        "bar_primary": (72, 222, 158),
        "bar_warn": (248, 194, 66),
        "bar_danger": (244, 82, 82),
        "photo_matte": (240, 243, 238, 255),
        "photo_border": (74, 124, 106, 255),
        "doc_paper": (244, 244, 238, 255),
        "doc_header": (16, 42, 35, 255),
        "highlight": (250, 216, 64, 185),
        "pill_radius": 5,
        "header_style": "title_block",
    },
    "industrial": {
        "bg": (31, 35, 42),
        "bg_alt": (36, 41, 49),
        "grid_minor": (46, 52, 62),
        "grid_major": (66, 74, 88),
        "border_line": (132, 144, 162),
        "accent": (252, 180, 44),
        "accent_alt": (175, 206, 238),
        "card_bg": (24, 28, 35, 244),
        "card_outline": (116, 128, 146, 255),
        "track_bg": (46, 52, 64, 255),
        "bar_primary": (132, 194, 242),
        "bar_warn": (252, 180, 44),
        "bar_danger": (240, 82, 70),
        "photo_matte": (238, 238, 234, 255),
        "photo_border": (118, 126, 140, 255),
        "doc_paper": (242, 240, 232, 255),
        "doc_header": (34, 38, 46, 255),
        "highlight": (255, 206, 54, 185),
        "pill_radius": 3,
        "header_style": "title_block",
    },
    "archival": {
        "bg": (44, 34, 26),
        "bg_alt": (50, 39, 30),
        "grid_minor": (60, 47, 36),
        "grid_major": (82, 65, 50),
        "border_line": (168, 138, 102),
        "accent": (240, 192, 102),
        "accent_alt": (226, 210, 182),
        "card_bg": (34, 26, 20, 242),
        "card_outline": (152, 124, 92, 255),
        "track_bg": (62, 49, 38, 255),
        "bar_primary": (224, 182, 106),
        "bar_warn": (242, 196, 88),
        "bar_danger": (228, 92, 76),
        "photo_matte": (246, 238, 220, 255),
        "photo_border": (148, 122, 92, 255),
        "doc_paper": (246, 237, 216, 255),
        "doc_header": (52, 40, 30, 255),
        "highlight": (246, 208, 78, 185),
        "pill_radius": 6,
        "header_style": "editorial_rule",
    },
}


def resolve_visual_theme(project: dict) -> str:
    """Resolve explicit `visual_theme` or infer accurately from the story's subject matter."""
    explicit = str(project.get("visual_theme", "")).strip().lower()
    if explicit in VALID_VISUAL_THEMES:
        return explicit

    blob = (
        f"{project.get('title', '')} {project.get('description', '')} "
        + " ".join(b.get("badge", "") for b in project.get("beats", [])[:8])
    ).lower()

    if any(k in blob for k in ("skyscraper", "building", "tower", "bridge", "architect", "citicorp", "stilts", "structural", "concrete", "dam")):
        return "blueprint"
    if any(k in blob for k in ("wall street", "stock", "trading", "knight capital", "software", "code", "server", "bank", "financial", "billion bug")):
        return "financial"
    if any(k in blob for k in ("ship", "warship", "vasa", "ocean", "maritime", "glider", "boeing", "flight", "airline", "captain", "sea")):
        return "maritime"
    if any(k in blob for k in ("nasa", "orbit", "mars", "hubble", "space", "rocket", "satellite", "telescope", "ariane", "astronaut")):
        return "aerospace"
    if any(k in blob for k in ("factory", "reactor", "turbine", "engine", "rail", "plant", "steel", "cleanroom")):
        return "industrial"
    return "archival"


def resolve_era_style(project: dict) -> str:
    explicit = str(project.get("era_style", "")).strip().lower()
    if explicit:
        return explicit
    blob = f"{project.get('title', '')} {project.get('description', '')}".lower()
    if any(k in blob for k in ("vasa", "1628", "seventeenth", "17th century", "age of sail")):
        return "seventeenth-century"
    if any(k in blob for k in ("1978", "1970s", "citicorp", "skyscraper crisis")):
        return "late-modern-1970s"
    if any(k in blob for k in ("1999", "1990", "hubble", "mars climate", "nasa")):
        return "late-modern-1990s"
    if any(k in blob for k in ("apollo", "moon", "spaceflight", "orbital", "rocket")):
        return "space-age"
    return "contemporary"


def _variant_seed(slug: str) -> int:
    return int(hashlib.md5((slug or "default").encode("utf-8")).hexdigest()[:6], 16)


def _theme_cfg(theme: str, variant: int) -> dict:
    base = dict(THEME_PALETTES.get(theme, THEME_PALETTES["archival"]))
    # Subtle per-episode tint & cadence shift so even two videos in the same domain never look cookie-cutter
    shift = (variant % 3) - 1  # -1, 0, +1
    bg = base["bg"] if variant % 2 == 0 else base["bg_alt"]
    base["bg_active"] = (
        max(0, min(255, bg[0] + shift * 2)),
        max(0, min(255, bg[1] + shift * 2)),
        max(0, min(255, bg[2] + shift * 3)),
    )
    base["variant"] = variant
    base["theme_name"] = theme
    return base


def _dims(aspect: str) -> Tuple[int, int]:
    return (1920, 1080) if aspect == "16:9" else (1080, 1920)


def _font(size: int, bold: bool = True, mono: bool = False) -> ImageFont.FreeTypeFont:
    key = (size, bold, mono)
    if key not in _FONTS:
        if mono:
            candidates = ["C:/Windows/Fonts/consolab.ttf", "C:/Windows/Fonts/consola.ttf"]
        elif bold:
            candidates = ["C:/Windows/Fonts/seguibl.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"]
        else:
            candidates = ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"]
        for p in candidates:
            try:
                _FONTS[key] = ImageFont.truetype(p, size)
                break
            except OSError:
                continue
        else:
            _FONTS[key] = ImageFont.load_default()
    return _FONTS[key]


def ease_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def ease_in_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 4 * x * x * x if x < 0.5 else 1 - ((-2 * x + 2) ** 3) / 2


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> List[str]:
    lines, cur = [], ""
    for word in str(text or "").split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _fit_single_line_font(draw: ImageDraw.ImageDraw, text: str, start_size: int, min_size: int, max_w: int, bold: bool = True, mono: bool = False):
    for sz in range(start_size, min_size - 1, -2):
        f = _font(sz, bold=bold, mono=mono)
        if draw.textlength(text, font=f) <= max_w:
            return f
    return _font(min_size, bold=bold, mono=mono)


def get_themed_base(w: int, h: int, theme: str, variant: int) -> Image.Image:
    """Build a topic-authentic background canvas cached per (resolution, theme, episode_variant)."""
    key = (w, h, theme, variant % 6)
    if key in _THEMED_BASES:
        return _THEMED_BASES[key]

    cfg = _theme_cfg(theme, variant)
    is_wide = w > h
    img = Image.new("RGB", (w, h), cfg["bg_active"])
    d = ImageDraw.Draw(img, "RGBA")

    if theme == "blueprint":
        # Architectural cyanotype drafting sheet: fine 24px minor grid, 120px major grid, outer blueprint border & ruler ticks
        minor = 28 if is_wide else 30
        major = minor * 4
        for x in range(0, w, minor):
            col = cfg["grid_major"] if (x % major == 0) else cfg["grid_minor"]
            d.line([(x, 0), (x, h)], fill=col, width=2 if (x % major == 0) else 1)
        for y in range(0, h, minor):
            col = cfg["grid_major"] if (y % major == 0) else cfg["grid_minor"]
            d.line([(0, y), (w, y)], fill=col, width=2 if (y % major == 0) else 1)

        pad = 28 if is_wide else 32
        d.rectangle([pad, pad, w - pad, h - pad], outline=(*cfg["border_line"], 115), width=2)
        d.rectangle([pad + 6, pad + 6, w - pad - 6, h - pad - 6], outline=(*cfg["border_line"], 55), width=1)
        # Architectural ruler ticks along left/right blueprint frame
        for y in range(pad + 40, h - pad - 40, 60):
            tick_len = 14 if ((y // 60) % 2 == 0) else 8
            d.line([(pad, y), (pad + tick_len, y)], fill=(*cfg["border_line"], 130), width=2)
            d.line([(w - pad - tick_len, y), (w - pad, y)], fill=(*cfg["border_line"], 130), width=2)

    elif theme == "maritime":
        # Nautical / meteorological chart: latitude/longitude lines + compass degree ticks + subtle isobar arcs
        step = 96 if is_wide else 108
        for x in range(step, w, step):
            d.line([(x, 0), (x, h)], fill=cfg["grid_minor"], width=1)
        for y in range(step, h, step):
            d.line([(0, y), (w, y)], fill=cfg["grid_minor"], width=1)
        # Subtle atmospheric isobar curves in corner
        ox = w if (variant % 2 == 0) else 0
        oy = h
        for rad in range(260, 1100, 170):
            d.ellipse([ox - rad, oy - rad, ox + rad, oy + rad], outline=(*cfg["grid_major"], 120), width=2)
        pad = 26
        d.rectangle([pad, pad, w - pad, h - pad], outline=(*cfg["border_line"], 90), width=2)

    elif theme == "financial":
        # Clean ledger horizontal scan-rules + vertical column dividers
        for y in range(0, h, 36):
            d.line([(0, y), (w, y)], fill=cfg["grid_minor"], width=1)
        cols = 8 if is_wide else 5
        for c in range(1, cols):
            cx = int(w * (c / cols))
            d.line([(cx, 0), (cx, h)], fill=cfg["grid_major"], width=1)

    elif theme == "industrial":
        # Brushed steel technical plate with corner rivets & caution-stripe accent bar
        for y in range(0, h, 48):
            d.line([(0, y), (w, y)], fill=cfg["grid_minor"], width=1)
        pad = 26
        d.rectangle([pad, pad, w - pad, h - pad], outline=(*cfg["border_line"], 95), width=2)
        for rx in (pad + 14, w - pad - 14):
            for ry in (pad + 14, h - pad - 14):
                d.ellipse([rx - 5, ry - 5, rx + 5, ry + 5], fill=(*cfg["border_line"], 140))

    elif theme == "archival":
        # Warm museum gallery vignette & subtle classic double-frame border (zero sci-fi grid!)
        pad = 30
        d.rectangle([pad, pad, w - pad, h - pad], outline=(*cfg["border_line"], 85), width=2)
        d.rectangle([pad + 8, pad + 8, w - pad - 8, h - pad - 8], outline=(*cfg["border_line"], 42), width=1)

    else:
        # "aerospace" — strictly for spaceflight / astronomy topics! Includes subtle starfield + orbital grid
        rng_seed = (variant * 9973) + 17
        for s_idx in range(75):
            sx = ((rng_seed + s_idx * 7919) * 104729) % w
            sy = ((rng_seed + s_idx * 6151) * 130003) % h
            br = 55 + ((s_idx * 37) % 110)
            d.ellipse([sx, sy, sx + (2 if s_idx % 5 == 0 else 1), sy + (2 if s_idx % 5 == 0 else 1)], fill=(br, br + 10, min(255, br + 30), 150))
        step = 80 if is_wide else 90
        for x in range(0, w, step):
            d.line([(x, 0), (x, h)], fill=(*cfg["grid_minor"], 130), width=1)
        for y in range(0, h, step):
            d.line([(0, y), (w, y)], fill=(*cfg["grid_minor"], 130), width=1)

    _THEMED_BASES[key] = img
    return img


def _blend_subtle_photo_backdrop(base: Image.Image, photo: Optional[Image.Image], opacity: float = 0.14) -> Image.Image:
    """Optionally composite a heavily darkened, soft-blurred real topical photograph into data/diagram backgrounds."""
    if photo is None:
        return base.copy()
    w, h = base.size
    ck = ("subtle_bg", id(photo), (w, h), round(opacity, 2))
    cached = _SCALED_CACHE.get(ck)
    if cached is None:
        sc = max(w / photo.width, h / photo.height)
        rsz = photo.resize((int(photo.width * sc), int(photo.height * sc)), Image.Resampling.BILINEAR)
        x0 = (rsz.width - w) // 2
        y0 = (rsz.height - h) // 2
        cropped = rsz.crop((x0, y0, x0 + w, y0 + h)).filter(ImageFilter.GaussianBlur(radius=10)).convert("RGB")
        cached = Image.blend(base, cropped, opacity)
        _SCALED_CACHE[ck] = cached
    return cached.copy()


def _draw_top_header(canvas: Image.Image, series_tag: str, badge: str, t: float, is_wide: bool, cfg: dict) -> None:
    w, _ = canvas.size
    d = ImageDraw.Draw(canvas, "RGBA")
    alpha = int(255 * min(1.0, t / 0.25))
    hstyle = cfg.get("header_style", "telemetry_pill")
    max_hdr_w = w - 110

    y_series = 34 if is_wide else 72
    y_badge = 66 if is_wide else 112
    h_badge = 48 if is_wide else 58

    if hstyle == "title_block":
        # Architectural / Engineering technical title strip (left-aligned drafting tag + crisp horizontal bar)
        pad_x = 56 if is_wide else 52
        d.line([(pad_x, y_badge + h_badge + 4), (w - pad_x, y_badge + h_badge + 4)], fill=(*cfg["border_line"], int(alpha * 0.75)), width=2)
        d.rectangle([pad_x, y_badge + 4, pad_x + 8, y_badge + h_badge - 4], fill=(*cfg["accent"], alpha))
        if series_tag:
            st_up = series_tag.upper()
            f_series = _fit_single_line_font(d, st_up, 20 if is_wide else 22, 15, max_hdr_w, bold=True, mono=True)
            d.text((pad_x, y_series), st_up, font=f_series, fill=(*cfg["accent_alt"], alpha))
        if badge:
            b_up = badge.upper()
            f_badge = _fit_single_line_font(d, b_up, 30 if is_wide else 34, 20, max_hdr_w - 40, bold=True)
            d.text((pad_x + 20, y_badge + (7 if is_wide else 9)), b_up, font=f_badge, fill=(248, 252, 255, alpha))
        return

    if hstyle == "editorial_rule":
        # Classic documentary / museum editorial masthead with flanked brass rules (no rounded sci-fi pill!)
        if series_tag:
            st_up = series_tag.upper()
            f_series = _fit_single_line_font(d, st_up, 21 if is_wide else 23, 15, max_hdr_w, bold=True, mono=True)
            sw = int(d.textlength(st_up, font=f_series))
            d.text(((w - sw) // 2, y_series), st_up, font=f_series, fill=(*cfg["accent"], alpha))
        if badge:
            b_up = badge.upper()
            f_badge = _fit_single_line_font(d, b_up, 30 if is_wide else 34, 20, max_hdr_w - 140, bold=True)
            bw = int(d.textlength(b_up, font=f_badge))
            tx0 = (w - bw) // 2
            mid_y = y_badge + h_badge // 2
            rule_l = max(52, tx0 - 110)
            rule_r = min(w - 52, tx0 + bw + 110)
            d.line([(rule_l, mid_y), (tx0 - 18, mid_y)], fill=(*cfg["accent"], alpha), width=3)
            d.line([(tx0 + bw + 18, mid_y), (rule_r, mid_y)], fill=(*cfg["accent"], alpha), width=3)
            d.text((tx0, y_badge + (7 if is_wide else 9)), b_up, font=f_badge, fill=(248, 244, 235, alpha))
        return

    # "telemetry_pill" (Aerospace / clean centered capsule)
    if series_tag:
        st_up = series_tag.upper()
        f_series = _fit_single_line_font(d, st_up, 22 if is_wide else 24, 16, max_hdr_w, bold=True, mono=True)
        sw = int(d.textlength(st_up, font=f_series))
        d.text(((w - sw) // 2, y_series), st_up, font=f_series, fill=(*cfg["accent"], alpha))

    if badge:
        b_up = badge.upper()
        f_badge = _fit_single_line_font(d, b_up, 29 if is_wide else 34, 20, max_hdr_w - 56, bold=True)
        bw = int(d.textlength(b_up, font=f_badge))
        px0 = (w - bw) // 2 - 26
        px1 = (w + bw) // 2 + 26
        rad = cfg["pill_radius"]
        d.rounded_rectangle(
            [px0, y_badge, px1, y_badge + h_badge],
            radius=rad,
            fill=(*cfg["card_bg"][:3], int(235 * (alpha / 255))),
            outline=(*cfg["border_line"], alpha),
            width=2,
        )
        d.text(((w - bw) // 2, y_badge + (8 if is_wide else 10)), b_up, font=f_badge, fill=(242, 247, 255, alpha))


def _resolve_photo_style(beat: dict, cfg: dict) -> str:
    explicit = str(beat.get("photo_style", "")).strip().lower()
    if explicit in {"cinema_bleed", "technical_frame", "museum_matte"}:
        return explicit
    if beat.get("fit_mode") == "contain":
        return "museum_matte"
    bid = int(beat.get("id", 0))
    pick = (bid + cfg["variant"]) % 3
    return ("cinema_bleed", "technical_frame", "museum_matte")[pick]


# ---------------------------------------------------------------------------
# SCENE TYPE 1: ARCHIVAL PHOTOGRAPH (3 DISTINCT FRAMING MODES + CALLOUTS)
# ---------------------------------------------------------------------------

def _render_archival_photo_frame(
    t: float,
    p: float,
    beat: dict,
    photo: Image.Image,
    series_tag: str,
    w: int,
    h: int,
    cfg: dict,
) -> Image.Image:
    is_wide = w > h
    pstyle = _resolve_photo_style(beat, cfg)

    def _crop_ken_burns(target_w: int, target_h: int) -> Image.Image:
        if beat.get("fit_mode") == "contain":
            zoom = 0.96 + 0.06 * p
            fit_s = min(target_w / photo.width, target_h / photo.height) * zoom
            rw, rh = max(1, int(photo.width * fit_s)), max(1, int(photo.height * fit_s))
            resized = photo.resize((rw, rh), Image.Resampling.BICUBIC)
            canvas_p = Image.new("RGB", (target_w, target_h), cfg["photo_matte"][:3])
            canvas_p.paste(resized, ((target_w - rw) // 2, (target_h - rh) // 2))
            return canvas_p
        cam_mode = beat.get("camera", "push")
        motion = cfg.get("visual_controls", {}).get("image_motion", "still")
        if motion == "still":
            zoom, pan_x = 1.0, 0.0
        elif motion == "subtle":
            if cam_mode == "push":
                zoom, pan_x = 1.01 + 0.035 * p, 0.0
            elif cam_mode == "pull":
                zoom, pan_x = 1.045 - 0.035 * p, 0.0
            else:
                pan_x = (-0.12 + p * 0.24) if cam_mode == "pan_right" else (0.12 - p * 0.24)
                zoom = 1.045
        elif cam_mode == "push":
            zoom, pan_x = 1.02 + 0.14 * p, 0.0
        elif cam_mode == "pull":
            zoom, pan_x = 1.16 - 0.14 * p, 0.0
        elif cam_mode == "pan_right":
            zoom, pan_x = 1.12, -0.5 + p
        else:
            zoom, pan_x = 1.12, 0.5 - p
        scale_cover = max((target_w * 1.22) / photo.width, (target_h * 1.22) / photo.height)
        target_sz = (int(photo.width * scale_cover), int(photo.height * scale_cover))
        ck = ("cover", id(photo), target_sz)
        big_p = _SCALED_CACHE.get(ck)
        if big_p is None:
            big_p = photo.resize(target_sz, Image.Resampling.BICUBIC)
            _SCALED_CACHE[ck] = big_p
        crop_w, crop_h = target_w / zoom, target_h / zoom
        cx = big_p.width / 2 + pan_x * (big_p.width - crop_w) * 0.35
        cy = big_p.height / 2
        return big_p.crop((cx - crop_w / 2, cy - crop_h / 2, cx + crop_w / 2, cy + crop_h / 2)).resize(
            (target_w, target_h), Image.Resampling.BILINEAR
        )

    caption_str = beat.get("photo_caption", "ARCHIVAL RECORD // PUBLIC DOMAIN").upper()

    if pstyle == "cinema_bleed":
        # Full-bleed edge-to-edge documentary shot (zero Polaroid border!) + shaded top/bottom gradient & lower-third caption bar
        frame = _crop_ken_burns(w, h)
        ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov, "RGBA")
        top_band = 170 if is_wide else 245
        for y in range(top_band):
            a = int(175 * (1.0 - y / top_band))
            od.line([(0, y), (w, y)], fill=(*cfg["bg_active"], a))
        bot_start = int(h * (0.68 if is_wide else 0.62))
        for y in range(bot_start, h):
            a = int(205 * ((y - bot_start) / max(1, h - bot_start)))
            od.line([(0, y), (w, y)], fill=(6, 10, 18, a))
        frame = Image.alpha_composite(frame.convert("RGBA"), ov).convert("RGB")
        _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)
        d = ImageDraw.Draw(frame, "RGBA")

        lt_x = 64 if is_wide else 54
        lt_y = 815 if is_wide else 1175
        f_cap = _fit_single_line_font(d, caption_str, 23 if is_wide else 24, 15, w - 2 * lt_x - 36, bold=True, mono=True)
        cw_txt = int(d.textlength(caption_str, font=f_cap))
        d.rounded_rectangle(
            [lt_x, lt_y, lt_x + cw_txt + 36, lt_y + 46],
            radius=cfg["pill_radius"],
            fill=(*cfg["card_bg"][:3], 228),
            outline=(*cfg["accent"], 220),
            width=2,
        )
        d.rectangle([lt_x, lt_y, lt_x + 7, lt_y + 46], fill=(*cfg["accent"], 255))
        d.text((lt_x + 18, lt_y + 10), caption_str, font=f_cap, fill=(242, 246, 252, 255))
        img_origin_x, img_origin_y, inner_w, inner_h = 0, 0, w, h

    elif pstyle == "technical_frame":
        # Sleek dark/blueprint technical bevel frame (no white Polaroid!) + corner crosshairs & themed metadata strip
        frame = get_themed_base(w, h, cfg["theme_name"], cfg["variant"]).copy()
        _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)
        card_w, card_h = (1420, 725) if is_wide else (940, 1000)
        card_x = (w - card_w) // 2
        card_y = 136 if is_wide else 235
        inner_w, inner_h = card_w - 12, card_h - 58
        cropped = _crop_ken_burns(inner_w, inner_h)
        d = ImageDraw.Draw(frame, "RGBA")
        d.rectangle([card_x + 10, card_y + 12, card_x + card_w + 10, card_y + card_h + 12], fill=(0, 0, 0, 130))
        d.rectangle([card_x, card_y, card_x + card_w, card_y + card_h], fill=cfg["card_bg"], outline=(*cfg["border_line"], 255), width=3)
        frame.paste(cropped, (card_x + 6, card_y + 6))
        # Corner registration L-ticks
        cl = 22
        for rx, sx in ((card_x - 4, 1), (card_x + card_w + 4, -1)):
            for ry, sy in ((card_y - 4, 1), (card_y + card_h + 4, -1)):
                d.line([(rx, ry), (rx + sx * cl, ry)], fill=(*cfg["accent"], 240), width=3)
                d.line([(rx, ry), (rx, ry + sy * cl)], fill=(*cfg["accent"], 240), width=3)
        f_cap = _fit_single_line_font(d, caption_str, 22 if is_wide else 24, 15, card_w - 44, bold=True, mono=True)
        d.text((card_x + 20, card_y + inner_h + 15), caption_str, font=f_cap, fill=(*cfg["accent_alt"], 255))
        img_origin_x, img_origin_y = card_x + 6, card_y + 6

    else:
        # "museum_matte" — classic warm archival print frame
        frame = get_themed_base(w, h, cfg["theme_name"], cfg["variant"]).copy()
        _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)
        card_w, card_h = (1280, 738) if is_wide else (920, 1015)
        card_x = (w - card_w) // 2
        card_y = 134 if is_wide else 235
        inner_w, inner_h = card_w - 36, card_h - (86 if is_wide else 108)
        cropped = _crop_ken_burns(inner_w, inner_h)
        d = ImageDraw.Draw(frame, "RGBA")
        rad = cfg["pill_radius"] + 4
        d.rounded_rectangle([card_x + 12, card_y + 16, card_x + card_w + 12, card_y + card_h + 16], radius=rad, fill=(0, 0, 0, 145))
        d.rounded_rectangle([card_x, card_y, card_x + card_w, card_y + card_h], radius=rad, fill=cfg["photo_matte"], outline=cfg["photo_border"], width=3)
        frame.paste(cropped, (card_x + 18, card_y + 18))
        f_cap = _fit_single_line_font(d, caption_str, 23 if is_wide else 25, 16, card_w - 52, bold=True, mono=True)
        d.text((card_x + 26, card_y + inner_h + (27 if is_wide else 36)), caption_str, font=f_cap, fill=(32, 40, 52, 255))
        img_origin_x, img_origin_y = card_x + 18, card_y + 18

    callout = beat.get("callout") if cfg.get("visual_controls", {}).get("callouts") in ("on", "true", "1") else None
    if callout and t >= 0.45:
        prog = ease_out_cubic((t - 0.45) / 0.55)
        rx = img_origin_x + int(float(callout.get("x", 0.5)) * inner_w)
        ry = img_origin_y + int(float(callout.get("y", 0.5)) * inner_h)
        raw_r = float(callout.get("r", 90 if is_wide else 95))
        c_rad = int(raw_r * min(inner_w, inner_h)) if raw_r <= 1.0 else int(raw_r)
        c_rad = max(46, min(190, c_rad))

        if cfg["theme_name"] in ("blueprint", "industrial", "financial"):
            half = int(c_rad * (0.7 + 0.3 * prog))
            ca = int(245 * prog)
            c_col = (*cfg["bar_danger"], ca)
            a_col = (*cfg["accent"], int(200 * prog))
            corner = max(18, half // 2)
            for sx in (-1, 1):
                for sy in (-1, 1):
                    bx, by = rx + sx * half, ry + sy * half
                    d.line([(bx, by), (bx - sx * corner, by)], fill=c_col, width=6)
                    d.line([(bx, by), (bx, by - sy * corner)], fill=c_col, width=6)
            d.rectangle([rx - half - 5, ry - half - 5, rx + half + 5, ry + half + 5], outline=a_col, width=2)
        else:
            end_ang = -90 + 360 * prog
            d.arc([rx - c_rad, ry - c_rad, rx + c_rad, ry + c_rad], start=-90, end=end_ang, fill=(*cfg["bar_danger"], 245), width=7)
            d.arc([rx - c_rad - 4, ry - c_rad - 4, rx + c_rad + 4, ry + c_rad + 4], start=-90, end=end_ang, fill=(*cfg["accent"], 175), width=3)

        lbl = str(callout.get("label", "")).upper()
        if lbl and prog > 0.35:
            la = int(255 * min(1.0, (prog - 0.35) / 0.4))
            f_lbl = _fit_single_line_font(d, lbl, 26 if is_wide else 28, 18, inner_w - 80, bold=True, mono=True)
            lw = int(d.textlength(lbl, font=f_lbl))
            lx = max(img_origin_x + 34, min(img_origin_x + inner_w - lw - 50, rx - lw // 2))
            ly = ry + c_rad + 16 if ry + c_rad + 74 < min(img_origin_y + inner_h, 800 if is_wide else 1150) else ry - c_rad - 62
            d.rounded_rectangle(
                [lx - 16, ly - 8, lx + lw + 16, ly + 38],
                radius=cfg["pill_radius"],
                fill=(*cfg["card_bg"][:3], int(242 * la / 255)),
                outline=(*cfg["bar_danger"], la),
                width=3,
            )
            d.text((lx, ly), lbl, font=f_lbl, fill=(255, 240, 200, la))

    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 2: DOCUMENT / NEWSPAPER CLIPPING / DARK TECHNICAL DOSSIER
# ---------------------------------------------------------------------------

def _resolve_doc_style(beat: dict, cfg: dict) -> str:
    explicit = str(beat.get("doc_style", "")).strip().lower()
    if explicit in {"newspaper_clip", "dark_dossier", "archival_report"}:
        return explicit
    src_l = str(beat.get("doc_source", "")).lower()
    if any(k in src_l for k in ("times", "new yorker", "press", "post", "gazette", "journal", "news", "hearing")):
        return "newspaper_clip"
    bid = int(beat.get("id", 0))
    return ("dark_dossier", "archival_report", "newspaper_clip")[(bid + cfg["variant"]) % 3]


def _render_document_highlight_frame(
    t: float,
    p: float,
    beat: dict,
    backdrop: Optional[Image.Image],
    series_tag: str,
    w: int,
    h: int,
    cfg: dict,
) -> Image.Image:
    is_wide = w > h
    base = get_themed_base(w, h, cfg["theme_name"], cfg["variant"])
    frame = _blend_subtle_photo_backdrop(base, backdrop, opacity=0.12)
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)

    dstyle = _resolve_doc_style(beat, cfg)
    doc_w, doc_h = (1340, 702) if is_wide else (904, 955)

    if dstyle == "dark_dossier":
        # High-contrast dark/themed engineering specification card (eliminates repetitive white rectangles!)
        doc = Image.new("RGBA", (doc_w, doc_h), (*cfg["card_bg"][:3], 248))
        dd = ImageDraw.Draw(doc, "RGBA")
        dd.rectangle([0, 0, doc_w - 1, doc_h - 1], outline=(*cfg["border_line"], 240), width=3)
        dd.rectangle([0, 0, 12, doc_h], fill=(*cfg["accent"], 255))
        src_txt = beat.get("doc_source", "TECHNICAL MEMORANDUM").upper()
        f_hdr = _fit_single_line_font(dd, src_txt, 24 if is_wide else 26, 16, doc_w - 84, bold=True, mono=True)
        dd.text((44, 28), src_txt, font=f_hdr, fill=(*cfg["accent"], 255))
        dd.line([(44, 68), (doc_w - 44, 68)], fill=(*cfg["border_line"], 120), width=2)
        title_col = (244, 248, 255, 255)
        ctx_col = (176, 198, 222, 255)
        quote_col = (255, 255, 255, 255)
        hi_col = (*cfg["bar_primary"], 88)
        foot_col = (*cfg["accent_alt"], 220)
        cy = 92
        tilt_deg = 0.0
    elif dstyle == "newspaper_clip":
        # Warm vintage newsprint clipping with classic double editorial masthead rule
        doc = Image.new("RGBA", (doc_w, doc_h), (242, 233, 210, 255))
        dd = ImageDraw.Draw(doc, "RGBA")
        dd.rectangle([12, 12, doc_w - 12, doc_h - 12], outline=(98, 86, 68, 180), width=2)
        src_txt = beat.get("doc_source", "PRESS ARCHIVE RECORD").upper()
        f_hdr = _fit_single_line_font(dd, src_txt, 25 if is_wide else 27, 17, doc_w - 92, bold=True, mono=True)
        sw = int(dd.textlength(src_txt, font=f_hdr))
        dd.text(((doc_w - sw) // 2, 28), src_txt, font=f_hdr, fill=(44, 34, 24, 255))
        dd.line([(42, 68), (doc_w - 42, 68)], fill=(44, 34, 24, 240), width=4)
        dd.line([(42, 75), (doc_w - 42, 75)], fill=(44, 34, 24, 200), width=1)
        title_col = (24, 20, 16, 255)
        ctx_col = (88, 78, 66, 255)
        quote_col = (16, 14, 12, 255)
        hi_col = (248, 198, 62, 175)
        foot_col = (94, 82, 68, 255)
        cy = 96
        tilt_deg = -0.9 + 0.5 * p
    else:
        # "archival_report" — official primary-source dossier sheet
        doc = Image.new("RGBA", (doc_w, doc_h), cfg["doc_paper"])
        dd = ImageDraw.Draw(doc, "RGBA")
        hdr_h = 76 if is_wide else 90
        dd.rectangle([0, 0, doc_w, hdr_h], fill=cfg["doc_header"])
        src_txt = beat.get("doc_source", "PRIMARY SOURCE ARCHIVE").upper()
        f_hdr = _fit_single_line_font(dd, src_txt, 25 if is_wide else 27, 17, doc_w - 68, bold=True, mono=True)
        dd.text((38, 24 if is_wide else 30), src_txt, font=f_hdr, fill=(*cfg["accent"], 255))
        title_col = (18, 24, 34, 255)
        ctx_col = (102, 108, 116, 255)
        quote_col = (14, 18, 26, 255)
        hi_col = cfg["highlight"]
        foot_col = (92, 98, 108, 255)
        cy = hdr_h + 26
        tilt_deg = 0.7 - 0.4 * p

    f_title = _font(36 if is_wide else 39, bold=True)
    for tl in _wrap_text(dd, beat.get("doc_title", "PRIMARY SOURCE RECORD"), f_title, doc_w - 92)[:2]:
        dd.text((46, cy), tl, font=f_title, fill=title_col)
        cy += 45

    dd.line([(46, cy + 8), (doc_w - 46, cy + 8)], fill=(155, 158, 164, 140), width=2)
    cy += 28

    f_ctx = _font(25 if is_wide else 28, bold=False)
    pre_text = beat.get("doc_context_before", "Excerpt from verified historical record:")
    for cl in _wrap_text(dd, pre_text, f_ctx, doc_w - 96)[:2]:
        dd.text((46, cy), cl, font=f_ctx, fill=ctx_col)
        cy += 34
    cy += 18

    quote = beat.get("doc_quote", "")
    f_quote = _font(34 if is_wide else 37, bold=True)
    q_lines = _wrap_text(dd, f'"{quote}"', f_quote, doc_w - 100)[:5]
    wipe_prog = ease_in_out_cubic((t - 0.35) / 1.15)
    total_chars = max(1, sum(len(x) for x in q_lines))
    chars_budget = wipe_prog * total_chars

    consumed = 0.0
    for ql in q_lines:
        line_w = dd.textlength(ql, font=f_quote)
        line_frac = max(0.0, min(1.0, (chars_budget - consumed) / max(1, len(ql))))
        if line_frac > 0:
            dd.rounded_rectangle([40, cy - 4, 50 + int(line_w * line_frac), cy + 42], radius=5, fill=hi_col)
        dd.text((46, cy), ql, font=f_quote, fill=quote_col)
        consumed += len(ql)
        cy += 49

    foot_txt = beat.get("doc_footer", "VERIFIED HISTORICAL RECORD").upper()
    f_foot = _fit_single_line_font(dd, foot_txt, 21 if is_wide else 23, 15, doc_w - 92, bold=True, mono=True)
    dd.text((46, doc_h - 48), foot_txt, font=f_foot, fill=foot_col)

    zoom = 0.96 + 0.045 * p
    scaled = doc.resize((int(doc_w * zoom), int(doc_h * zoom)), Image.Resampling.BILINEAR)
    tilted = scaled.rotate(tilt_deg, resample=Image.Resampling.BILINEAR, expand=True) if abs(tilt_deg) > 0.05 else scaled
    px = (w - tilted.width) // 2
    py = (142 if is_wide else 250) + (doc_h - tilted.height) // 2
    frame.paste(tilted, (px, py), tilted)
    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 3: MULTI-GEOMETRY ANIMATED DATA CHARTS (4 DISTINCT VISUAL MODES!)
#   • `vertical_columns` — Rising vertical columns + Y-axis gridlines & top caps
#   • `trend_line`       — Plotted slope / trajectory curve + shaded area & pulsing nodes
#   • `donut_versus`     — Side-by-side radial ring / big-stat comparison cards
#   • `horizontal_bars`  — Clean horizontal metric bars
# ---------------------------------------------------------------------------

def _map_bar_color_to_theme(raw_col: list | tuple | None, idx: int, total: int, cfg: dict) -> Tuple[int, int, int]:
    if not raw_col:
        return cfg["bar_primary"] if idx == 0 else cfg["bar_danger"]
    r, g, b = int(raw_col[0]), int(raw_col[1]), int(raw_col[2])
    if r > 215 and g < 120:
        return cfg["bar_danger"]
    if r > 215 and g >= 150:
        return cfg["bar_warn"]
    return cfg["bar_primary"]


def _format_chart_val(val: float, target_val: float, unit_suffix: str) -> str:
    if target_val < 20 and (target_val % 1 != 0):
        return f"{val:.2f} {unit_suffix}".strip()
    return f"{int(round(val)):,} {unit_suffix}".strip()


def _resolve_chart_style(beat: dict, cfg: dict) -> str:
    explicit = str(beat.get("chart_style", "")).strip().lower()
    if explicit in {"vertical_columns", "trend_line", "donut_versus", "horizontal_bars"}:
        return explicit
    bars = beat.get("bars") or []
    bid = int(beat.get("id", 0))
    # Rotate deterministically across all 4 chart geometries so charts inside an episode never look identical!
    modes = ("vertical_columns", "donut_versus", "trend_line", "horizontal_bars")
    chosen = modes[(bid + cfg["variant"]) % len(modes)]
    if chosen == "donut_versus" and len(bars) > 3:
        return "vertical_columns"
    return chosen


def _render_data_chart_frame(
    t: float,
    p: float,
    beat: dict,
    backdrop: Optional[Image.Image],
    series_tag: str,
    w: int,
    h: int,
    cfg: dict,
) -> Image.Image:
    is_wide = w > h
    base = get_themed_base(w, h, cfg["theme_name"], cfg["variant"])
    frame = _blend_subtle_photo_backdrop(base, backdrop, opacity=0.14)
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)
    d = ImageDraw.Draw(frame, "RGBA")

    f_ct = _font(36 if is_wide else 40, bold=True)
    f_cs = _font(24 if is_wide else 27, bold=False)
    cy = 132 if is_wide else 228
    max_title_w = w - (240 if is_wide else 120)

    for line in _wrap_text(d, beat.get("chart_title", "QUANTITATIVE COMPARISON"), f_ct, max_title_w)[:2]:
        lw = int(d.textlength(line, font=f_ct))
        d.text(((w - lw) // 2, cy), line, font=f_ct, fill=(246, 249, 255, 255))
        cy += 43 if is_wide else 48

    chart_sub = beat.get("chart_subtitle", "")
    if chart_sub:
        for sline in _wrap_text(d, chart_sub, f_cs, max_title_w)[:2]:
            sw = int(d.textlength(sline, font=f_cs))
            d.text(((w - sw) // 2, cy + 2), sline, font=f_cs, fill=(184, 206, 232, 255))
            cy += 32 if is_wide else 36
        cy += 8

    bars = beat.get("bars") or []
    max_val = max((float(b["value"]) for b in bars), default=1.0)
    if max_val <= 0:
        max_val = 1.0
    unit_suffix = str(beat.get("unit", "")).strip()
    cstyle = _resolve_chart_style(beat, cfg)

    margin_x = 175 if is_wide else 64
    box_top = cy + (10 if is_wide else 16)
    box_h = min(545, h - box_top - 165) if is_wide else min(775, h - box_top - 470)
    box_w = w - 2 * margin_x
    rad = cfg["pill_radius"] + 4
    callout_pill = str(beat.get("chart_callout", "")).strip().upper()
    bottom_reserve = 92 if callout_pill else 28

    if cstyle == "donut_versus" and 1 <= len(bars) <= 3:
        # Side-by-side Radial Ring / Big-Stat Comparison Cards (zero outer box clutter!)
        n_cards = len(bars)
        gap = 34 if is_wide else 24
        if is_wide:
            cw = (box_w - gap * (n_cards - 1)) // n_cards
            ch = box_h - bottom_reserve
            for idx, b in enumerate(bars):
                cx0 = margin_x + idx * (cw + gap)
                cy0 = box_top
                d.rounded_rectangle([cx0, cy0, cx0 + cw, cy0 + ch], radius=rad, fill=cfg["card_bg"], outline=cfg["card_outline"], width=3)
                delay = 0.16 + idx * 0.28
                grow = ease_out_cubic((t - delay) / 0.85)
                val = float(b["value"])
                shown = val * grow
                color = _map_bar_color_to_theme(b.get("color"), idx, n_cards, cfg)

                ring_r = min(112, (ch - 140) // 2)
                rcx, rcy = cx0 + cw // 2, cy0 + 36 + ring_r
                d.arc([rcx - ring_r, rcy - ring_r, rcx + ring_r, rcy + ring_r], start=135, end=405, fill=(*cfg["track_bg"][:3], 255), width=20)
                sweep = 270.0 * min(1.0, (val / max_val) * grow)
                if sweep > 2.0:
                    d.arc([rcx - ring_r, rcy - ring_r, rcx + ring_r, rcy + ring_r], start=135, end=135 + sweep, fill=(*color, 255), width=20)

                v_str = _format_chart_val(shown, val, unit_suffix)
                f_v = _fit_single_line_font(d, v_str, 40, 22, ring_r * 2 - 44, bold=True, mono=True)
                vw = int(d.textlength(v_str, font=f_v))
                d.text((rcx - vw // 2, rcy - 20), v_str, font=f_v, fill=(255, 255, 255, 255))

                f_lb = _font(25, bold=True)
                lbl_lines = _wrap_text(d, str(b.get("label", "")).upper(), f_lb, cw - 44)[:2]
                ly = rcy + ring_r + 24
                for ll in lbl_lines:
                    lw = int(d.textlength(ll, font=f_lb))
                    d.text((rcx - lw // 2, ly), ll, font=f_lb, fill=(*color, 255))
                    ly += 31
        else:
            # 9:16 stacked radial stat cards
            ch = (box_h - bottom_reserve - gap * (n_cards - 1)) // n_cards
            for idx, b in enumerate(bars):
                cx0 = margin_x
                cy0 = box_top + idx * (ch + gap)
                d.rounded_rectangle([cx0, cy0, cx0 + box_w, cy0 + ch], radius=rad, fill=cfg["card_bg"], outline=cfg["card_outline"], width=3)
                delay = 0.16 + idx * 0.28
                grow = ease_out_cubic((t - delay) / 0.85)
                val = float(b["value"])
                shown = val * grow
                color = _map_bar_color_to_theme(b.get("color"), idx, n_cards, cfg)
                ring_r = min(92, (ch - 44) // 2)
                rcx, rcy = cx0 + 44 + ring_r, cy0 + ch // 2
                d.arc([rcx - ring_r, rcy - ring_r, rcx + ring_r, rcy + ring_r], start=135, end=405, fill=(*cfg["track_bg"][:3], 255), width=18)
                sweep = 270.0 * min(1.0, (val / max_val) * grow)
                if sweep > 2.0:
                    d.arc([rcx - ring_r, rcy - ring_r, rcx + ring_r, rcy + ring_r], start=135, end=135 + sweep, fill=(*color, 255), width=18)
                tx0 = rcx + ring_r + 36
                v_str = _format_chart_val(shown, val, unit_suffix)
                f_v = _fit_single_line_font(d, v_str, 44, 24, cx0 + box_w - tx0 - 30, bold=True, mono=True)
                d.text((tx0, rcy - 52), v_str, font=f_v, fill=(*color, 255))
                f_lb = _font(26, bold=True)
                for li, ll in enumerate(_wrap_text(d, str(b.get("label", "")).upper(), f_lb, cx0 + box_w - tx0 - 30)[:2]):
                    d.text((tx0, rcy + 4 + li * 31), ll, font=f_lb, fill=(234, 242, 252, 255))

    elif cstyle == "vertical_columns":
        # Classic Vertical Column Bar Chart with Y-axis gridlines & rising column value caps
        d.rounded_rectangle([margin_x, box_top, w - margin_x, box_top + box_h], radius=rad, fill=cfg["card_bg"], outline=cfg["card_outline"], width=3)
        plot_x0 = margin_x + (72 if is_wide else 52)
        plot_x1 = w - margin_x - (72 if is_wide else 52)
        plot_y0 = box_top + 66
        plot_y1 = box_top + box_h - bottom_reserve - 78
        plot_h = max(120, plot_y1 - plot_y0)

        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            gy = int(plot_y1 - plot_h * frac)
            d.line([(plot_x0, gy), (plot_x1, gy)], fill=(*cfg["border_line"], 95 if frac == 0 else 42), width=2 if frac == 0 else 1)

        n_bars = max(1, len(bars))
        slot_w = (plot_x1 - plot_x0) // n_bars
        col_w = min(210 if is_wide else 180, max(64, int(slot_w * 0.46)))

        for idx, b in enumerate(bars):
            delay = 0.18 + idx * 0.28
            grow = ease_out_cubic((t - delay) / 0.82)
            val = float(b["value"])
            shown = val * grow
            color = _map_bar_color_to_theme(b.get("color"), idx, n_bars, cfg)
            cx = plot_x0 + idx * slot_w + slot_w // 2
            bh = max(10, int(plot_h * (val / max_val) * grow))
            bx0, bx1 = cx - col_w // 2, cx + col_w // 2
            d.rounded_rectangle([bx0, plot_y0, bx1, plot_y1], radius=cfg["pill_radius"], fill=(*cfg["track_bg"][:3], 135))
            if grow > 0.01:
                d.rounded_rectangle([bx0, plot_y1 - bh, bx1, plot_y1], radius=cfg["pill_radius"], fill=(*color, 255))
                d.line([(bx0 + 4, plot_y1 - bh), (bx1 - 4, plot_y1 - bh)], fill=(255, 255, 255, 210), width=3)

            v_str = _format_chart_val(shown, val, unit_suffix)
            f_v = _fit_single_line_font(d, v_str, 34 if is_wide else 32, 20, slot_w - 16, bold=True, mono=True)
            vw = int(d.textlength(v_str, font=f_v))
            d.text((cx - vw // 2, max(box_top + 14, plot_y1 - bh - 44)), v_str, font=f_v, fill=(*color, 255))

            f_lb = _font(23 if is_wide else 24, bold=True)
            for li, ll in enumerate(_wrap_text(d, str(b.get("label", "")).upper(), f_lb, slot_w - 22)[:2]):
                lw = int(d.textlength(ll, font=f_lb))
                d.text((cx - lw // 2, plot_y1 + 14 + li * 28), ll, font=f_lb, fill=(230, 238, 248, 255))

    elif cstyle == "trend_line" and len(bars) >= 2:
        # Animated Trajectory / Slope Line Graph with shaded area polygon & pulsing data nodes!
        d.rounded_rectangle([margin_x, box_top, w - margin_x, box_top + box_h], radius=rad, fill=cfg["card_bg"], outline=cfg["card_outline"], width=3)
        plot_x0 = margin_x + (130 if is_wide else 95)
        plot_x1 = w - margin_x - (130 if is_wide else 95)
        plot_y0 = box_top + 78
        plot_y1 = box_top + box_h - bottom_reserve - 82
        plot_h = max(120, plot_y1 - plot_y0)

        for frac in (0.0, 0.33, 0.66, 1.0):
            gy = int(plot_y1 - plot_h * frac)
            d.line([(plot_x0 - 24, gy), (plot_x1 + 24, gy)], fill=(*cfg["border_line"], 95 if frac == 0 else 40), width=2 if frac == 0 else 1)

        n_pts = len(bars)
        pts = []
        for idx, b in enumerate(bars):
            px = plot_x0 + int((plot_x1 - plot_x0) * (idx / max(1, n_pts - 1)))
            py = int(plot_y1 - plot_h * (float(b["value"]) / max_val))
            pts.append((px, py))

        is_dropping = float(bars[-1]["value"]) < float(bars[0]["value"])
        line_col = cfg["bar_danger"] if is_dropping else cfg["bar_primary"]
        line_prog = ease_in_out_cubic((t - 0.18) / 0.95)

        # Interpolate polyline up to line_prog
        total_segs = n_pts - 1
        scaled_p = line_prog * total_segs
        drawn_pts = [pts[0]]
        for s_idx in range(total_segs):
            if scaled_p >= s_idx + 1:
                drawn_pts.append(pts[s_idx + 1])
            elif scaled_p > s_idx:
                fr = scaled_p - s_idx
                ix = int(pts[s_idx][0] + (pts[s_idx + 1][0] - pts[s_idx][0]) * fr)
                iy = int(pts[s_idx][1] + (pts[s_idx + 1][1] - pts[s_idx][1]) * fr)
                drawn_pts.append((ix, iy))

        if len(drawn_pts) >= 2:
            poly = [*drawn_pts, (drawn_pts[-1][0], plot_y1), (drawn_pts[0][0], plot_y1)]
            d.polygon(poly, fill=(*line_col, 52))
            d.line(drawn_pts, fill=(*line_col, 100), width=14)
            d.line(drawn_pts, fill=(*line_col, 255), width=6)

        slot_w = max(220, (plot_x1 - plot_x0) // max(1, n_pts - 1))
        for idx, (pt, b) in enumerate(zip(pts, bars)):
            node_vis = max(0.0, min(1.0, (line_prog * total_segs - idx + 0.85))) if idx > 0 else min(1.0, t / 0.25)
            if node_vis <= 0.02:
                continue
            na = int(255 * node_vis)
            ncol = _map_bar_color_to_theme(b.get("color"), idx, n_pts, cfg)
            d.ellipse([pt[0] - 14, pt[1] - 14, pt[0] + 14, pt[1] + 14], fill=(*ncol, na), outline=(255, 255, 255, na), width=3)
            val = float(b["value"])
            v_str = _format_chart_val(val * node_vis, val, unit_suffix)
            f_v = _fit_single_line_font(d, v_str, 34 if is_wide else 32, 20, slot_w, bold=True, mono=True)
            vw = int(d.textlength(v_str, font=f_v))
            d.text((pt[0] - vw // 2, max(box_top + 16, pt[1] - 54)), v_str, font=f_v, fill=(*ncol, na))

            f_lb = _font(23 if is_wide else 24, bold=True)
            for li, ll in enumerate(_wrap_text(d, str(b.get("label", "")).upper(), f_lb, min(360, slot_w - 16))[:2]):
                lw = int(d.textlength(ll, font=f_lb))
                lx_c = max(margin_x + 24, min(w - margin_x - lw - 24, pt[0] - lw // 2))
                d.text((lx_c, plot_y1 + 16 + li * 28), ll, font=f_lb, fill=(230, 238, 248, na))

    else:
        # "horizontal_bars" — sleek horizontal progress comparison
        d.rounded_rectangle([margin_x, box_top, w - margin_x, box_top + box_h], radius=rad, fill=cfg["card_bg"], outline=cfg["card_outline"], width=3)
        for frac in (0.25, 0.5, 0.75):
            gx = margin_x + 48 + int((box_w - (330 if is_wide else 96)) * frac)
            d.line([(gx, box_top + 22), (gx, box_top + box_h - 110)], fill=(*cfg["border_line"], 38), width=1)

        n_bars = max(1, len(bars))
        f_lbl = _font(27 if is_wide else (30 if n_bars <= 2 else 27), bold=True)
        f_val = _font(36 if is_wide else (40 if n_bars <= 2 else 34), bold=True, mono=True)
        bar_max_w = box_w - (330 if is_wide else 96)
        avail_rows_h = box_h - (120 if is_wide else 145)
        row_step = int(avail_rows_h / max(2, n_bars))

        for idx, b in enumerate(bars):
            delay = 0.18 + idx * 0.28
            grow = ease_out_cubic((t - delay) / 0.82)
            val = float(b["value"])
            shown_val = val * grow
            by = box_top + (28 if is_wide else 36) + idx * row_step

            lx = margin_x + 48
            lbl_txt = str(b.get("label", "")).upper()
            f_lbl_fit = _fit_single_line_font(d, lbl_txt, f_lbl.size, 20, box_w - 96, bold=True)
            d.text((lx, by), lbl_txt, font=f_lbl_fit, fill=(230, 238, 248, 255))
            color = _map_bar_color_to_theme(b.get("color"), idx, n_bars, cfg)

            track_y = by + (38 if is_wide else 42)
            bar_h = (48 if n_bars >= 3 else 56) if is_wide else (56 if n_bars >= 3 else 70)
            bar_rad = cfg["pill_radius"]
            d.rounded_rectangle([lx, track_y, lx + bar_max_w, track_y + bar_h], radius=bar_rad, fill=cfg["track_bg"])
            fill_w = max(14, int(bar_max_w * (val / max_val) * grow))
            if grow > 0.01:
                d.rounded_rectangle([lx, track_y, lx + fill_w, track_y + bar_h], radius=bar_rad, fill=(*color, 255))

            val_str = _format_chart_val(shown_val, val, unit_suffix)
            if is_wide:
                d.text((lx + bar_max_w + 24, track_y + 4), val_str, font=f_val, fill=(*color, 255))
            else:
                d.text((lx, track_y + bar_h + 8), val_str, font=f_val, fill=(*color, 255))

    # Overflow-proof Callout Banner
    if callout_pill and t > 1.0:
        pa = int(255 * min(1.0, (t - 1.0) / 0.3))
        max_pill_text_w = box_w - 84
        f_p = _font(27 if is_wide else 27, bold=True)
        p_lines = _wrap_text(d, callout_pill, f_p, max_pill_text_w)[:2]
        line_h = 33
        pill_h = 22 + len(p_lines) * line_h
        max_lw = max(int(d.textlength(pl, font=f_p)) for pl in p_lines)
        pill_w = min(box_w - 32, max_lw + 52)
        px0 = (w - pill_w) // 2
        py = box_top + box_h - pill_h - 16
        d.rounded_rectangle(
            [px0, py, px0 + pill_w, py + pill_h],
            radius=cfg["pill_radius"],
            fill=(*cfg["bar_danger"], pa),
            outline=(255, 225, 190, int(pa * 0.65)),
            width=2,
        )
        for li, pl in enumerate(p_lines):
            lw = int(d.textlength(pl, font=f_p))
            d.text(((w - lw) // 2, py + 9 + li * line_h), pl, font=f_p, fill=(255, 255, 255, pa))

    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 4: DOMAIN-ADAPTIVE DIAGRAM (`structural_wind` / `storm_track` / `system_flow` / `orbital_arc`)
# ---------------------------------------------------------------------------

def _infer_diagram_mode(beat: dict, cfg: dict) -> str:
    explicit = str(beat.get("diagram_mode", "")).strip().lower()
    if explicit in {"structural_wind", "storm_track", "system_flow", "orbital_arc"}:
        return explicit
    blob = f"{beat.get('badge', '')} {beat.get('from_label', '')} {beat.get('to_label', '')} {beat.get('route_metric', '')}".lower()
    if any(k in blob for k in ("45°", "quartering", "diagonal", "wind", "chevron", "stilt", "cantilever", "wall")):
        return "structural_wind"
    if any(k in blob for k in ("hurricane", "storm", "atlantic", "hatteras", "coast", "sea", "voyage", "glider", "flight")):
        return "storm_track"
    if cfg["theme_name"] == "aerospace" and any(k in blob for k in ("orbit", "mars", "launch", "space", "km", "kennedy", "shuttle")):
        return "orbital_arc"
    return "system_flow"


def _draw_metric_footer_box(d: ImageDraw.ImageDraw, text: str, w: int, is_wide: bool, cfg: dict) -> None:
    if not text:
        return
    txt_up = text.upper()
    max_box_w = w - (240 if is_wide else 110)
    f_sub = _font(25 if is_wide else 25, bold=True, mono=True)
    lines = _wrap_text(d, txt_up, f_sub, max_box_w - 56)[:2]
    lh = 32
    bh = 24 + len(lines) * lh
    bw = min(max_box_w, max(int(d.textlength(l, font=f_sub)) for l in lines) + 56)
    bx = (w - bw) // 2
    by = (820 if is_wide else 1140) - (bh - 56) // 2
    d.rounded_rectangle(
        [bx, by, bx + bw, by + bh],
        radius=cfg["pill_radius"],
        fill=cfg["card_bg"],
        outline=(*cfg["accent"], 220),
        width=2,
    )
    for idx, l in enumerate(lines):
        lw = int(d.textlength(l, font=f_sub))
        d.text(((w - lw) // 2, by + 10 + idx * lh), l, font=f_sub, fill=(*cfg["accent"], 255))


def _render_map_route_frame(
    t: float,
    p: float,
    beat: dict,
    backdrop: Optional[Image.Image],
    series_tag: str,
    w: int,
    h: int,
    cfg: dict,
) -> Image.Image:
    is_wide = w > h
    base = get_themed_base(w, h, cfg["theme_name"], cfg["variant"])
    frame = _blend_subtle_photo_backdrop(base, backdrop, opacity=0.12)
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)
    d = ImageDraw.Draw(frame, "RGBA")

    mode = _infer_diagram_mode(beat, cfg)
    prog = ease_in_out_cubic(min(1.0, t / max(1.4, float(beat.get("duration_sec", 4.5)) * 0.68)))
    from_lbl = str(beat.get("from_label", "BASELINE")).upper()
    to_lbl = str(beat.get("to_label", "CRITICAL VECTOR")).upper()

    if mode == "structural_wind":
        # Top-down architectural plan view of a square tower on 4 mid-face stilts + 90° vs 45° wind load vectors!
        cx, cy = w // 2, (485 if is_wide else 705)
        half = 175 if is_wide else 195
        # Compass degree ring (architectural wind-rose, dashed cardinal axes)
        rose_r = half + (130 if is_wide else 145)
        d.ellipse([cx - rose_r, cy - rose_r, cx + rose_r, cy + rose_r], outline=(*cfg["border_line"], 110), width=2)
        d.line([(cx - rose_r - 20, cy), (cx + rose_r + 20, cy)], fill=(*cfg["border_line"], 80), width=1)
        d.line([(cx, cy - rose_r - 20), (cx, cy + rose_r + 20)], fill=(*cfg["border_line"], 80), width=1)

        # Building footprint square + diagonal chevron X-bracing plan + 4 MID-WALL STILTS (empty cantilevered corners!)
        glow_danger = int(160 * prog)
        d.rectangle(
            [cx - half, cy - half, cx + half, cy + half],
            fill=(18, 46, 76, 215),
            outline=(235, 245, 255, 240),
            width=4,
        )
        # Highlight the two overloaded walls under 45° quartering wind
        if prog > 0.25:
            d.line([(cx - half, cy - half), (cx + half, cy - half)], fill=(*cfg["bar_danger"], glow_danger + 80), width=8)
            d.line([(cx + half, cy - half), (cx + half, cy + half)], fill=(*cfg["bar_danger"], glow_danger + 80), width=8)
        # Internal chevron brace lines
        d.line([(cx - half, cy), (cx, cy - half)], fill=(*cfg["accent"], 180), width=3)
        d.line([(cx, cy - half), (cx + half, cy)], fill=(*cfg["bar_danger"], 230), width=4)
        d.line([(cx + half, cy), (cx, cy + half)], fill=(*cfg["accent"], 180), width=3)
        d.line([(cx, cy + half), (cx - half, cy)], fill=(*cfg["border_line"], 140), width=2)

        # Four massive MID-WALL STILTS (drawn prominently at center of N/S/E/W faces; corners marked empty!)
        stilt_sz = 20
        for sx, sy in ((cx, cy - half), (cx + half, cy), (cx, cy + half), (cx - half, cy)):
            d.rectangle([sx - stilt_sz, sy - stilt_sz, sx + stilt_sz, sy + stilt_sz], fill=(*cfg["accent"], 255), outline=(255, 255, 255, 255), width=3)
        # Hollow dashed corner boxes illustrating unsupported cantilevered corners
        c_sz = 16
        for kx, ky in ((cx - half, cy - half), (cx + half, cy - half), (cx + half, cy + half), (cx - half, cy + half)):
            d.rectangle([kx - c_sz, ky - c_sz, kx + c_sz, ky + c_sz], outline=(255, 120, 110, 190), width=2)

        f_plan = _font(21 if is_wide else 22, bold=True, mono=True)
        lbl_plan = "PLAN VIEW // 4 MID-WALL STILTS"
        pw = int(d.textlength(lbl_plan, font=f_plan))
        d.text((cx - pw // 2, cy - 12), lbl_plan, font=f_plan, fill=(225, 240, 255, 230))

        # Vector 1 (Left -> hitting flat West wall at 90°): calm blue code wind vector
        ax0 = cx - rose_r - (125 if is_wide else 55)
        ax1 = cx - half - 28
        d.line([(ax0, cy), (ax1, cy)], fill=(*cfg["bar_primary"], 235), width=7)
        d.polygon([(ax1 + 14, cy), (ax1 - 12, cy - 14), (ax1 - 12, cy + 14)], fill=(*cfg["bar_primary"], 255))
        f_v = _fit_single_line_font(d, from_lbl, 25 if is_wide else 24, 17, 360 if is_wide else 420, bold=True)
        fw = int(d.textlength(from_lbl, font=f_v))
        lx_from = (ax0 - 10) if is_wide else max(48, cx - rose_r)
        ly_from = (cy + 26) if is_wide else (cy + rose_r + 18)
        d.text((lx_from, ly_from), from_lbl, font=f_v, fill=(*cfg["bar_primary"], 255))

        # Vector 2 (Animated 45° Diagonal Quartering Gale slamming NE corner with parallel wind arrows!)
        if prog > 0.08:
            v_p = min(1.0, (prog - 0.08) / 0.75)
            diag_start = (cx + half + int(195 * (1.0 - 0.15 * v_p)), cy - half - int(195 * (1.0 - 0.15 * v_p)))
            diag_end = (cx + half + 18, cy - half - 18)
            cur_end = (
                int(diag_start[0] + (diag_end[0] - diag_start[0]) * v_p),
                int(diag_start[1] + (diag_end[1] - diag_start[1]) * v_p),
            )
            for off in (-34, 0, 34):
                s_pt = (diag_start[0] + off, diag_start[1] + off)
                e_pt = (cur_end[0] + off, cur_end[1] + off)
                w_line = 9 if off == 0 else 5
                d.line([s_pt, e_pt], fill=(*cfg["bar_danger"], 250 if off == 0 else 185), width=w_line)
                if v_p > 0.35:
                    d.polygon(
                        [(e_pt[0] - 8, e_pt[1] + 8), (e_pt[0] + 18, e_pt[1] + 4), (e_pt[0] - 4, e_pt[1] - 18)],
                        fill=(*cfg["bar_danger"], 255),
                    )
            f_to = _fit_single_line_font(d, to_lbl, 27 if is_wide else 26, 18, w - 120, bold=True)
            tw = int(d.textlength(to_lbl, font=f_to))
            tx = min(w - tw - 54, max(54, diag_start[0] - tw // 2))
            ty = max(155 if is_wide else 225, diag_start[1] - 58)
            d.text((tx, ty), to_lbl, font=f_to, fill=(255, 200, 190, 255))

    elif mode == "storm_track":
        # Meteorological East Coast Hurricane Radar Chart (Cape Hatteras -> approaching NYC -> veering east to sea!)
        box_x0 = 210 if is_wide else 76
        box_x1 = w - box_x0
        box_y0 = 152 if is_wide else 250
        box_y1 = 785 if is_wide else 1085
        bw, bh = box_x1 - box_x0, box_y1 - box_y0
        d.rounded_rectangle([box_x0, box_y0, box_x1, box_y1], radius=10, fill=(11, 28, 42, 235), outline=(*cfg["border_line"], 210), width=3)

        # Latitude / longitude radar grid inside chart
        for gx in range(box_x0 + bw // 5, box_x1, bw // 5):
            d.line([(gx, box_y0), (gx, box_y1)], fill=(38, 76, 104, 110), width=1)
        for gy in range(box_y0 + bh // 4, box_y1, bh // 4):
            d.line([(box_x0, gy), (box_x1, gy)], fill=(38, 76, 104, 110), width=1)

        # Stylized US Eastern Seaboard coastline polygon (Florida/Carolinas -> Cape Hatteras jut -> Chesapeake -> NYC/Long Island -> Cape Cod)
        coast_norm = [
            (0.0, 0.95), (0.14, 0.88), (0.26, 0.76), (0.37, 0.66),  # Cape Hatteras outer banks
            (0.32, 0.54), (0.34, 0.42), (0.40, 0.31),               # Delmarva / NJ coast -> NYC harbor
            (0.51, 0.28), (0.58, 0.22), (0.64, 0.12), (0.60, 0.0), (0.0, 0.0),
        ]
        coast_pts = [(box_x0 + int(nx * bw), box_y0 + int(ny * bh)) for nx, ny in coast_norm]
        d.polygon(coast_pts, fill=(24, 52, 68, 225), outline=(96, 164, 196, 220))

        # Manhattan / NYC marker pulsing at (0.40, 0.31)
        nyc = (box_x0 + int(0.40 * bw), box_y0 + int(0.31 * bh))
        d.ellipse([nyc[0] - 34, nyc[1] - 34, nyc[0] + 34, nyc[1] + 34], outline=(255, 92, 82, 150), width=2)
        d.ellipse([nyc[0] - 8, nyc[1] - 8, nyc[0] + 8, nyc[1] + 8], fill=(255, 220, 92, 255))
        f_city = _font(22 if is_wide else 23, bold=True, mono=True)
        d.text((nyc[0] - 155, nyc[1] - 34), "NEW YORK CITY", font=f_city, fill=(255, 236, 170, 255))

        # Dashed projected danger path straight to NYC vs actual sharp eastward turn out to sea!
        p_start = (box_x0 + int(0.46 * bw), box_y0 + int(0.84 * bh))
        p_hatt = (box_x0 + int(0.45 * bw), box_y0 + int(0.60 * bh))
        p_east = (box_x0 + int(0.86 * bw), box_y0 + int(0.34 * bh))

        # Projected threat line toward NYC (red dashed)
        for seg_i in range(0, 12, 2):
            f0, f1 = seg_i / 12, (seg_i + 1) / 12
            q0 = (int(p_hatt[0] + (nyc[0] - p_hatt[0]) * f0), int(p_hatt[1] + (nyc[1] - p_hatt[1]) * f0))
            q1 = (int(p_hatt[0] + (nyc[0] - p_hatt[0]) * f1), int(p_hatt[1] + (nyc[1] - p_hatt[1]) * f1))
            d.line([q0, q1], fill=(255, 88, 82, 135), width=3)

        # Actual curved storm track (Quadratic Bezier: Atlantic -> off Cape Hatteras -> curves sharply East)
        steps = 80
        ctrl = (box_x0 + int(0.44 * bw), box_y0 + int(0.46 * bh))
        track_pts = [
            (
                int((1 - (i / steps)) ** 2 * p_start[0] + 2 * (1 - (i / steps)) * (i / steps) * ctrl[0] + (i / steps) ** 2 * p_east[0]),
                int((1 - (i / steps)) ** 2 * p_start[1] + 2 * (1 - (i / steps)) * (i / steps) * ctrl[1] + (i / steps) ** 2 * p_east[1]),
            )
            for i in range(steps + 1)
        ]
        drawn = track_pts[: max(2, int(steps * prog)) + 1]
        d.line(drawn, fill=(*cfg["accent"], 90), width=14)
        d.line(drawn, fill=(*cfg["accent"], 255), width=5)

        # Spinning hurricane vortex icon at current head
        hx, hy = drawn[-1]
        spin_deg = t * 210.0
        for arm in range(3):
            base_a = spin_deg + arm * 120
            d.arc([hx - 24, hy - 24, hx + 24, hy + 24], start=base_a, end=base_a + 75, fill=(255, 240, 200, 245), width=4)
        d.ellipse([hx - 7, hy - 7, hx + 7, hy + 7], fill=(255, 92, 82, 255), outline=(255, 255, 255, 255), width=2)

        f_lbl = _fit_single_line_font(d, from_lbl, 24, 17, bw - 60, bold=True)
        d.text((box_x0 + 26, box_y1 - 46), from_lbl, font=f_lbl, fill=(220, 238, 250, 255))
        tw = int(d.textlength(to_lbl, font=f_lbl))
        d.text((box_x1 - tw - 26, box_y0 + 20), to_lbl, font=f_lbl, fill=(*cfg["accent"], 255))

    elif mode == "system_flow":
        # Clean orthogonal technical schematic (2 framed nodes + animated right-angle signal bus — zero planetary orbits!)
        cy = 485 if is_wide else 705
        box_w = 480 if is_wide else 720
        box_h = 150 if is_wide else 155
        if is_wide:
            b0 = [180, cy - box_h // 2, 180 + box_w, cy + box_h // 2]
            b1 = [w - 180 - box_w, cy - box_h // 2, w - 180, cy + box_h // 2]
            p_a, p_b = (b0[2], cy), (b1[0], cy)
        else:
            b0 = [(w - box_w) // 2, 360, (w + box_w) // 2, 360 + box_h]
            b1 = [(w - box_w) // 2, 830, (w + box_w) // 2, 830 + box_h]
            p_a, p_b = (w // 2, b0[3]), (w // 2, b1[1])

        d.rounded_rectangle(b0, radius=cfg["pill_radius"] + 2, fill=cfg["card_bg"], outline=(*cfg["bar_primary"], 240), width=3)
        d.rounded_rectangle(b1, radius=cfg["pill_radius"] + 2, fill=cfg["card_bg"], outline=(*cfg["bar_danger"], 240), width=3)
        d.line([p_a, p_b], fill=(*cfg["border_line"], 120), width=6)
        cur_p = (int(p_a[0] + (p_b[0] - p_a[0]) * prog), int(p_a[1] + (p_b[1] - p_a[1]) * prog))
        d.line([p_a, cur_p], fill=(*cfg["accent"], 255), width=8)
        d.ellipse([cur_p[0] - 12, cur_p[1] - 12, cur_p[0] + 12, cur_p[1] + 12], fill=(255, 245, 200, 255))

        f_n = _font(28 if is_wide else 30, bold=True)
        for box, txt, col in ((b0, from_lbl, cfg["bar_primary"]), (b1, to_lbl, cfg["bar_danger"])):
            lines = _wrap_text(d, txt, f_n, box_w - 48)[:2]
            ty0 = (box[1] + box[3] - len(lines) * 36) // 2
            for li, ln in enumerate(lines):
                lw = int(d.textlength(ln, font=f_n))
                d.text(((box[0] + box[2] - lw) // 2, ty0 + li * 36), ln, font=f_n, fill=(*col, 255))

    else:
        # "orbital_arc" — strictly reserved for true spaceflight / aerospace trajectories!
        cx, cy = w // 2, (485 if is_wide else 740)
        radii = (130, 250, 370) if is_wide else (160, 310, 450)
        for r in radii:
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(28, 42, 66, 200), width=2)

        p0 = (360, 650) if is_wide else (210, 960)
        p1 = (1560, 330) if is_wide else (870, 520)
        ctrl = (920, 165) if is_wide else (480, 360)
        steps = 90
        full_pts = [
            (
                (1 - (i / steps)) ** 2 * p0[0] + 2 * (1 - (i / steps)) * (i / steps) * ctrl[0] + (i / steps) ** 2 * p1[0],
                (1 - (i / steps)) ** 2 * p0[1] + 2 * (1 - (i / steps)) * (i / steps) * ctrl[1] + (i / steps) ** 2 * p1[1],
            )
            for i in range(steps + 1)
        ]
        for i in range(0, len(full_pts) - 1, 2):
            d.line([full_pts[i], full_pts[i + 1]], fill=(55, 78, 112, 160), width=4)
        pts = full_pts[: max(2, int(steps * prog)) + 1]
        if len(pts) >= 2:
            d.line(pts, fill=(255, 196, 64, 90), width=16)
            d.line(pts, fill=(255, 214, 78, 255), width=6)
        d.ellipse([p0[0] - 22, p0[1] - 22, p0[0] + 22, p0[1] + 22], fill=(*cfg["bar_primary"], 255), outline=(255, 255, 255, 230), width=4)
        d.ellipse([p1[0] - 28, p1[1] - 28, p1[0] + 28, p1[1] + 28], fill=(*cfg["bar_danger"], 255), outline=(255, 255, 255, 230), width=4)
        f_node = _fit_single_line_font(d, from_lbl, 28, 18, 460, bold=True)
        d.text((max(48, p0[0] - 90), p0[1] + 36), from_lbl, font=f_node, fill=(230, 242, 255, 255))
        f_node2 = _fit_single_line_font(d, to_lbl, 28, 18, 460, bold=True)
        tw_to = int(d.textlength(to_lbl, font=f_node2))
        d.text((min(w - tw_to - 54, max(54, p1[0] - tw_to // 2)), p1[1] - 74), to_lbl, font=f_node2, fill=(255, 215, 195, 255))

    _draw_metric_footer_box(d, beat.get("route_metric", ""), w, is_wide, cfg)
    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 5: DOMAIN-ADAPTIVE THRESHOLD / STRESS / RISK METER
# ---------------------------------------------------------------------------

def _infer_gauge_labels(beat: dict, cfg: dict) -> Tuple[str, str]:
    """Never show 'PLANNED SAFE ORBIT' or 'ACTUAL ALTITUDE' unless it is genuinely an aerospace orbital altitude beat!"""
    explicit_safe = str(beat.get("safe_label", "")).strip()
    explicit_actual = str(beat.get("actual_label", "")).strip()
    unit = str(beat.get("unit", "")).strip().lower()
    badge = str(beat.get("badge", "")).lower()

    if explicit_safe and explicit_actual:
        return explicit_safe.upper(), explicit_actual.upper()

    if "mph" in unit or "km/h" in unit or "wind" in badge or "storm" in badge:
        def_s, def_a = "CODE SAFE WIND RATING", "CRITICAL FAILURE GALE"
    elif "yr" in unit:
        if float(beat.get("gauge_actual", 0)) >= float(beat.get("gauge_safe", 100)):
            def_s, def_a = "STANDARD CODE BENCHMARK", "REINFORCED STORM RATING"
        else:
            def_s, def_a = "DESIGN RETURN RATING", "UNREINFORCED FAILURE RISK"
    elif "µm" in unit or "mm" in unit or "nm" in unit:
        def_s, def_a = "DESIGN REFERENCE SPEC", "MEASURED DEVIATION"
    elif "$" in unit:
        def_s, def_a = "SAFE BUDGET LIMIT", "ACTUAL EXPOSURE"
    elif cfg["theme_name"] == "aerospace" and unit == "km":
        def_s, def_a = "PLANNED SAFE ORBIT", "ACTUAL ALTITUDE"
    else:
        def_s, def_a = "SAFE DESIGN THRESHOLD", "MEASURED CRITICAL LEVEL"

    return (explicit_safe or def_s).upper(), (explicit_actual or def_a).upper()


def _nice_tick_step(max_val: float) -> float:
    raw = max(1.0, max_val / 4.0)
    mag = 10 ** math.floor(math.log10(raw))
    norm = raw / mag
    if norm <= 1.5:
        return 1.0 * mag
    if norm <= 3.0:
        return 2.5 * mag if mag >= 10 else 2.0 * mag
    if norm <= 7.0:
        return 5.0 * mag
    return 10.0 * mag


def _resolve_gauge_style(beat: dict, cfg: dict) -> str:
    explicit = str(beat.get("gauge_style", "")).strip().lower()
    if explicit in {"radial_dial", "horizontal_meter", "vertical_scale"}:
        return explicit
    unit = str(beat.get("unit", "")).strip().lower()
    bid = int(beat.get("id", 0))
    # True orbital/aviation altitude defaults nicely to vertical_scale on first occurrence, otherwise rotate all 3!
    if unit in ("km", "ft", "m") and (bid % 3 == 0):
        return "vertical_scale"
    return ("radial_dial", "horizontal_meter", "vertical_scale")[(bid + cfg["variant"]) % 3]


def _render_altitude_gauge_frame(
    t: float,
    p: float,
    beat: dict,
    backdrop: Image.Image | None,
    series_tag: str,
    w: int,
    h: int,
    cfg: dict,
) -> Image.Image:
    is_wide = w > h
    base_themed = get_themed_base(w, h, cfg["theme_name"], cfg["variant"])
    if backdrop is not None:
        base_scale = max((w * 1.12) / backdrop.width, (h * 1.12) / backdrop.height)
        bsz = (int(backdrop.width * base_scale), int(backdrop.height * base_scale))
        bck = ("backdrop_themed_blur_v3", id(backdrop), bsz, cfg["theme_name"], cfg["variant"] % 6)
        tinted = _SCALED_CACHE.get(bck)
        if tinted is None:
            tmp_bg = backdrop.resize(bsz, Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=6)).convert("RGB")
            dimmed = ImageEnhance.Brightness(tmp_bg).enhance(0.42)
            tint_layer = Image.new("RGB", bsz, cfg["bg_active"])
            tinted = Image.blend(dimmed, tint_layer, 0.62)
            _SCALED_CACHE[bck] = tinted
        cw = int(w / (1.0 + 0.06 * p))
        ch = int(h / (1.0 + 0.06 * p))
        cx0 = (tinted.width - cw) // 2
        cy0 = (tinted.height - ch) // 2
        photo_layer = tinted.crop((cx0, cy0, cx0 + cw, cy0 + ch)).resize((w, h), Image.Resampling.BILINEAR)
        frame = Image.blend(base_themed, photo_layer, 0.55)
    else:
        frame = base_themed.copy()

    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)
    d = ImageDraw.Draw(frame, "RGBA")

    max_alt = max(1.0, float(beat.get("gauge_max", 100.0)))
    safe_alt = float(beat.get("gauge_safe", max_alt * 0.8))
    danger_alt = float(beat.get("gauge_danger", max_alt * 0.4))
    actual_alt = float(beat.get("gauge_actual", danger_alt * 0.8))
    unit = str(beat.get("unit", "")).strip()
    safe_prefix, actual_prefix = _infer_gauge_labels(beat, cfg)
    danger_txt = str(beat.get("danger_label", "CRITICAL FAILURE THRESHOLD")).upper()

    is_positive_outcome = actual_alt >= safe_alt and actual_alt > danger_alt
    start_val = danger_alt if is_positive_outcome else safe_alt
    sweep_dur = min(2.1, max(1.15, float(beat.get("duration_sec", 5.0)) * 0.24))
    drop_prog = ease_in_out_cubic((t - 0.35) / sweep_dur)
    cur_val = start_val + (actual_alt - start_val) * drop_prog
    if is_positive_outcome:
        ind_col = (72, 232, 156)
    else:
        ind_col = cfg["bar_danger"] if cur_val <= danger_alt else cfg["bar_warn"]
    val_fmt = f"{cur_val:.1f}" if (actual_alt < 10 and actual_alt % 1 != 0) else f"{int(round(cur_val))}"
    act_txt = f"{actual_prefix}: {val_fmt} {unit}".strip()
    safe_line_txt = f"{safe_prefix}: {int(round(safe_alt))} {unit}".strip()

    gstyle = _resolve_gauge_style(beat, cfg)

    if gstyle == "radial_dial":
        # 180° Semicircular Precision Engineering / Risk Dial with Sweeping Needle!
        cx = w // 2
        cy = 560 if is_wide else 770
        rad = 305 if is_wide else 340
        bbox = [cx - rad, cy - rad, cx + rad, cy + rad]

        # Base semicircular track (180° left -> 360° right)
        d.arc(bbox, start=180, end=360, fill=(*cfg["track_bg"][:3], 235), width=36)
        danger_deg = 180.0 + 180.0 * max(0.0, min(1.0, danger_alt / max_alt))
        safe_deg = 180.0 + 180.0 * max(0.0, min(1.0, safe_alt / max_alt))
        if is_positive_outcome:
            act_deg_zone = 180.0 + 180.0 * max(0.0, min(1.0, cur_val / max_alt))
            d.arc(bbox, start=180, end=act_deg_zone, fill=(46, 195, 132, 215), width=36)
        else:
            d.arc(bbox, start=180, end=danger_deg, fill=(*cfg["bar_danger"], 220), width=36)
            if safe_deg < 360:
                d.arc(bbox, start=safe_deg, end=360, fill=(68, 224, 150, 210), width=36)

        # Rim ticks & numeric labels
        f_tk = _font(22 if is_wide else 23, bold=True, mono=True)
        tick_step = _nice_tick_step(max_alt)
        tv = 0.0
        while tv <= max_alt + 1e-6:
            ang = math.radians(180.0 + 180.0 * min(1.0, tv / max_alt))
            p_in = (cx + int((rad - 26) * math.cos(ang)), cy + int((rad - 26) * math.sin(ang)))
            p_out = (cx + int((rad + 14) * math.cos(ang)), cy + int((rad + 14) * math.sin(ang)))
            d.line([p_in, p_out], fill=(230, 240, 252, 220), width=3)
            lbl_t = f"{int(round(tv))}"
            tw = int(d.textlength(lbl_t, font=f_tk))
            lx = cx + int((rad + 44) * math.cos(ang)) - tw // 2
            ly = cy + int((rad + 44) * math.sin(ang)) - 14
            d.text((lx, ly), lbl_t, font=f_tk, fill=(210, 226, 244, 235))
            tv += tick_step

        # Safe benchmark radial marker tick
        s_ang = math.radians(safe_deg)
        d.line(
            [
                (cx + int((rad - 36) * math.cos(s_ang)), cy + int((rad - 36) * math.sin(s_ang))),
                (cx + int((rad + 22) * math.cos(s_ang)), cy + int((rad + 22) * math.sin(s_ang))),
            ],
            fill=(88, 242, 164, 255),
            width=6,
        )

        # Sweeping needle pointer
        cur_deg = 180.0 + 180.0 * max(0.0, min(1.0, cur_val / max_alt))
        n_ang = math.radians(cur_deg)
        tip = (cx + int((rad - 18) * math.cos(n_ang)), cy + int((rad - 18) * math.sin(n_ang)))
        perp = n_ang + math.pi / 2
        b1 = (cx + int(13 * math.cos(perp)), cy + int(13 * math.sin(perp)))
        b2 = (cx - int(13 * math.cos(perp)), cy - int(13 * math.sin(perp)))
        d.polygon([tip, b1, b2], fill=(*ind_col, 255))
        d.ellipse([cx - 22, cy - 22, cx + 22, cy + 22], fill=(245, 248, 255, 255), outline=(*ind_col, 255), width=5)

        # Digital readout card below dial hub + safe reference tag above
        f_sf = _fit_single_line_font(d, safe_line_txt, 25, 17, w - 160, bold=True)
        sfw = int(d.textlength(safe_line_txt, font=f_sf))
        d.text(((w - sfw) // 2, cy - rad - (98 if is_wide else 104)), safe_line_txt, font=f_sf, fill=(115, 250, 180, 255))

        card_w = min(w - 130, 880 if is_wide else 860)
        cx0 = (w - card_w) // 2
        cy0 = cy + 40
        d.rounded_rectangle([cx0, cy0, cx0 + card_w, cy0 + 82], radius=cfg["pill_radius"] + 3, fill=cfg["card_bg"], outline=(*ind_col, 255), width=4)
        f_act = _fit_single_line_font(d, act_txt, 32 if is_wide else 30, 18, card_w - 48, bold=True, mono=True)
        aw = int(d.textlength(act_txt, font=f_act))
        d.text(((w - aw) // 2, cy0 + 21), act_txt, font=f_act, fill=(*ind_col, 255))

        f_dz = _fit_single_line_font(d, danger_txt, 23, 16, w - 140, bold=True, mono=True)
        dw = int(d.textlength(danger_txt, font=f_dz))
        d.text(((w - dw) // 2, cy0 + 102), danger_txt, font=f_dz, fill=(195, 255, 220, 245) if is_positive_outcome else (255, 185, 178, 245))
        return frame

    if gstyle == "horizontal_meter":
        # Horizontal Structural Stress / Load Threshold Meter Bar!
        pad_x = 180 if is_wide else 76
        mx0, mx1 = pad_x, w - pad_x
        mw = mx1 - mx0
        my = 475 if is_wide else 690
        bar_h = 66 if is_wide else 74

        # Outer instrument panel card
        panel_y0 = (210 if is_wide else 370)
        panel_y1 = (815 if is_wide else 1105)
        d.rounded_rectangle(
            [pad_x - 48, panel_y0, mx1 + 48, panel_y1],
            radius=cfg["pill_radius"] + 6,
            fill=cfg["card_bg"],
            outline=cfg["card_outline"],
            width=3,
        )

        def val_to_x(val: float) -> int:
            return int(mx0 + max(0.0, min(1.0, val / max_alt)) * mw)

        d.rounded_rectangle([mx0, my, mx1, my + bar_h], radius=cfg["pill_radius"], fill=cfg["track_bg"])
        xd = val_to_x(danger_alt)
        xs = val_to_x(safe_alt)
        xc = val_to_x(cur_val)

        if is_positive_outcome:
            d.rounded_rectangle([mx0, my, max(mx0 + 14, xc), my + bar_h], radius=cfg["pill_radius"], fill=(62, 214, 144, 235))
        else:
            d.rounded_rectangle([mx0, my, max(mx0 + 14, xd), my + bar_h], radius=cfg["pill_radius"], fill=(*cfg["bar_danger"], 95))
            d.rounded_rectangle([mx0, my, max(mx0 + 14, xc), my + bar_h], radius=cfg["pill_radius"], fill=(*ind_col, 240))

        # Scale ticks below track
        f_tk = _font(22 if is_wide else 23, bold=True, mono=True)
        tick_step = _nice_tick_step(max_alt)
        tv = 0.0
        while tv <= max_alt + 1e-6:
            tx = val_to_x(tv)
            d.line([(tx, my + bar_h), (tx, my + bar_h + 16)], fill=(205, 224, 244, 210), width=3)
            tl = f"{int(round(tv))} {unit}".strip()
            tw = int(d.textlength(tl, font=f_tk))
            d.text((max(pad_x - 28, min(mx1 - tw + 28, tx - tw // 2)), my + bar_h + 24), tl, font=f_tk, fill=(195, 214, 236, 230))
            tv += tick_step

        # Top green safe benchmark flag
        d.line([(xs, my - 56), (xs, my + bar_h)], fill=(86, 240, 162, 255), width=5)
        f_sf = _fit_single_line_font(d, safe_line_txt, 26, 17, mw, bold=True)
        sfw = int(d.textlength(safe_line_txt, font=f_sf))
        sx_txt = max(mx0, min(mx1 - sfw, xs - sfw // 2))
        d.text((sx_txt, my - 98), safe_line_txt, font=f_sf, fill=(115, 250, 180, 255))

        # Animated actual pointer + prominent callout box below ticks
        d.polygon([(xc, my - 6), (xc - 18, my - 34), (xc + 18, my - 34)], fill=(*ind_col, 255))
        box_y = my + bar_h + 84
        d.rounded_rectangle([mx0, box_y, mx1, box_y + 80], radius=cfg["pill_radius"] + 2, fill=(*cfg["bg_active"], 235), outline=(*ind_col, 255), width=4)
        f_act = _fit_single_line_font(d, act_txt, 32 if is_wide else 29, 18, mw - 44, bold=True, mono=True)
        aw = int(d.textlength(act_txt, font=f_act))
        d.text(((w - aw) // 2, box_y + 20), act_txt, font=f_act, fill=(*ind_col, 255))

        f_dz = _fit_single_line_font(d, danger_txt, 23, 16, mw, bold=True, mono=True)
        dw = int(d.textlength(danger_txt, font=f_dz))
        d.text(((w - dw) // 2, box_y + 102), danger_txt, font=f_dz, fill=(195, 255, 220, 245) if is_positive_outcome else (255, 178, 170, 245))
        return frame

    # "vertical_scale" — Clean vertical elevation / wind-tunnel scale
    gx = 400 if is_wide else 245
    gy0 = 172 if is_wide else 295
    gy1 = 870 if is_wide else 1205
    rx_end = w - (250 if is_wide else 88)
    gh = gy1 - gy0

    def val_to_y(val: float) -> int:
        return int(gy1 - max(0.0, min(1.0, val / max_alt)) * gh)

    y_danger = val_to_y(danger_alt)
    zone_col = (46, 185, 125) if is_positive_outcome else cfg["bar_danger"]
    zone_top = val_to_y(actual_alt) if is_positive_outcome else y_danger
    d.rounded_rectangle(
        [gx - 26, zone_top, rx_end, gy1],
        radius=cfg["pill_radius"] + 4,
        fill=(*zone_col, 62),
        outline=(*zone_col, 175),
        width=2,
    )

    f_dz = _fit_single_line_font(d, danger_txt, 24 if is_wide else 24, 16, rx_end - gx - 64, bold=True, mono=True)
    d.text((gx + 40, gy1 - 46), danger_txt, font=f_dz, fill=(195, 255, 220, 245) if is_positive_outcome else (255, 165, 160, 245))

    d.line([(gx, gy0), (gx, gy1)], fill=(215, 228, 245, 235), width=6)
    f_tick = _font(24 if is_wide else 25, bold=True, mono=True)
    tick_step = _nice_tick_step(max_alt)
    cur_t = 0.0
    while cur_t <= max_alt + 1e-6:
        ty = val_to_y(cur_t)
        d.line([(gx - 16, ty), (gx + 16, ty)], fill=(190, 210, 235, 220), width=3)
        t_lbl = f"{int(round(cur_t))} {unit}".strip()
        tw = int(d.textlength(t_lbl, font=f_tick))
        d.text((max(28, gx - 28 - tw), ty - 14), t_lbl, font=f_tick, fill=(200, 218, 238, 235))
        cur_t += tick_step

    y_safe = val_to_y(safe_alt)
    f_safe = _fit_single_line_font(d, safe_line_txt, 27 if is_wide else 27, 17, rx_end - gx - 50, bold=True)
    d.line([(gx, y_safe), (rx_end, y_safe)], fill=(76, 232, 156, 235), width=5)
    d.text((gx + 34, y_safe - 40), safe_line_txt, font=f_safe, fill=(115, 250, 180, 255))

    cy = val_to_y(cur_val)
    f_act = _fit_single_line_font(d, act_txt, 31 if is_wide else 30, 18, rx_end - gx - 104, bold=True, mono=True)

    d.polygon([(gx + 8, cy), (gx + 40, cy - 17), (gx + 40, cy + 17)], fill=(*ind_col, 255))
    d.rounded_rectangle(
        [gx + 48, cy - 36, rx_end - 16, cy + 36],
        radius=cfg["pill_radius"] + 2,
        fill=cfg["card_bg"],
        outline=(*ind_col, 255),
        width=4,
    )
    d.text((gx + 68, cy - 19), act_txt, font=f_act, fill=(*ind_col, 255))

    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 6: THEMED HISTORICAL TIMELINE
# ---------------------------------------------------------------------------

def _render_timeline_frame(
    t: float,
    p: float,
    beat: dict,
    backdrop: Optional[Image.Image],
    series_tag: str,
    w: int,
    h: int,
    cfg: dict,
) -> Image.Image:
    is_wide = w > h
    base = get_themed_base(w, h, cfg["theme_name"], cfg["variant"])
    frame = _blend_subtle_photo_backdrop(base, backdrop, opacity=0.11)
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide, cfg)
    d = ImageDraw.Draw(frame, "RGBA")

    events = beat.get("events", [])
    active_idx = int(beat.get("active_index", max(0, len(events) - 1)))
    n = max(1, len(events))
    is_blueprint = cfg["theme_name"] == "blueprint"

    if is_wide:
        ty = 475
        x_start, x_end = 250, w - 250
        d.line([(x_start, ty), (x_end, ty)], fill=(*cfg["border_line"], 235), width=6)
        col_w = int((x_end - x_start) / max(1, n - 1)) - 28 if n > 1 else 500
        for i, ev in enumerate(events):
            ex = x_start + int((x_end - x_start) * (i / max(1, n - 1))) if n > 1 else w // 2
            is_active = i == active_idx
            alpha = int(255 * ease_out_cubic((t - i * 0.18) / 0.45))
            if alpha <= 5:
                continue
            r = 21 if is_active else 13
            col = (*cfg["accent"], alpha) if is_active else (*cfg["border_line"], alpha)
            if is_blueprint:
                d.rectangle([ex - r, ty - r, ex + r, ty + r], fill=col, outline=(255, 255, 255, alpha), width=3)
            else:
                d.ellipse([ex - r, ty - r, ex + r, ty + r], fill=col, outline=(255, 255, 255, alpha), width=3)

            f_yr = _font(32 if is_active else 27, bold=True, mono=True)
            f_lb = _font(26 if is_active else 23, bold=is_active)
            yr_str = str(ev.get("year", "")).upper()
            yw = int(d.textlength(yr_str, font=f_yr))
            d.text((ex - yw // 2, ty - 72), yr_str, font=f_yr, fill=col)

            for li, dl in enumerate(_wrap_text(d, ev.get("label", ""), f_lb, max(250, col_w))):
                lw = int(d.textlength(dl, font=f_lb))
                d.text((ex - lw // 2, ty + 42 + li * 33), dl, font=f_lb, fill=(244, 248, 255, alpha) if is_active else (172, 192, 214, alpha))
    else:
        tx = 210
        y_start, y_end = 310, 1155
        d.line([(tx, y_start), (tx, y_end)], fill=(*cfg["border_line"], 235), width=6)
        for i, ev in enumerate(events):
            ey = y_start + int((y_end - y_start) * (i / max(1, n - 1))) if n > 1 else (y_start + y_end) // 2
            is_active = i == active_idx
            alpha = int(255 * ease_out_cubic((t - i * 0.18) / 0.45))
            if alpha <= 5:
                continue
            r = 21 if is_active else 13
            col = (*cfg["accent"], alpha) if is_active else (*cfg["border_line"], alpha)
            if is_blueprint:
                d.rectangle([tx - r, ey - r, tx + r, ey + r], fill=col, outline=(255, 255, 255, alpha), width=3)
            else:
                d.ellipse([tx - r, ey - r, tx + r, ey + r], fill=col, outline=(255, 255, 255, alpha), width=3)
            f_yr = _font(36 if is_active else 29, bold=True, mono=True)
            f_lb = _font(32 if is_active else 27, bold=is_active)
            d.text((tx + 46, ey - 38), str(ev.get("year", "")).upper(), font=f_yr, fill=col)
            for li, dl in enumerate(_wrap_text(d, ev.get("label", ""), f_lb, w - tx - 110)):
                d.text((tx + 46, ey + 6 + li * 36), dl, font=f_lb, fill=(244, 248, 255, alpha) if is_active else (172, 192, 214, alpha))

    return frame


# ---------------------------------------------------------------------------
# MASTER BEAT & PROJECT ORCHESTRATOR
# ---------------------------------------------------------------------------

def ensure_archival_assets(project_dir: Path, project: dict) -> None:
    arch_dir = project_dir / "archival"
    arch_dir.mkdir(parents=True, exist_ok=True)
    for key, query in project.get("archival_queries", {}).items():
        target = arch_dir / f"{key}.png"
        if not target.exists():
            print(f"[Archival] Fetching multi-archive image for '{key}' ({query})...")
            fetch_best_archival_image(query, target)


def _encode_frames_to_mp4(
    beat: dict,
    photo_img: Image.Image,
    backdrop_img: Optional[Image.Image],
    series_tag: str,
    out_mp4: Path,
    ffmpeg_bin: str,
    aspect: str,
    cfg: dict,
    use_nvenc: bool = True,
) -> bool:
    w, h = _dims(aspect)
    duration = float(beat["duration_sec"])
    frames = max(2, round(duration * FPS))
    stype = beat.get("scene_type", "archival_photo")
    tmp_mp4 = out_mp4.with_suffix(".tmp.mp4")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    bg_photo = backdrop_img or photo_img

    enc_flags = (
        ["-c:v", "h264_nvenc", "-preset", "p4", "-profile:v", "high", "-cq", "18"]
        if use_nvenc
        else ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-crf", "17"]
    )
    proc = subprocess.Popen(
        [
            ffmpeg_bin, "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-",
            "-an", *enc_flags, "-video_track_timescale", "15360", "-pix_fmt", "yuv420p", str(tmp_mp4),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        frame_batch = bytearray()
        for f in range(frames):
            t = f / FPS
            p = f / max(1, frames - 1)
            chart_policy = cfg.get("visual_controls", {}).get("charts", "necessary")
            effective_stype = stype
            if stype in ("data_chart", "altitude_gauge"):
                should_render = (
                    chart_policy == "all"
                    or (chart_policy == "necessary" and _chart_is_necessary(beat))
                    or (chart_policy == "minimal" and int(beat.get("id", 0)) % 6 == 0 and _chart_is_necessary(beat))
                )
                if not should_render:
                    effective_stype = "archival_photo"
            if effective_stype == "document_highlight":
                img = _render_document_highlight_frame(t, p, beat, bg_photo, series_tag, w, h, cfg)
            elif effective_stype == "data_chart":
                img = _render_data_chart_frame(t, p, beat, bg_photo, series_tag, w, h, cfg)
            elif effective_stype == "map_route":
                img = _render_map_route_frame(t, p, beat, bg_photo, series_tag, w, h, cfg)
            elif effective_stype == "altitude_gauge":
                img = _render_altitude_gauge_frame(t, p, beat, bg_photo, series_tag, w, h, cfg)
            elif effective_stype == "timeline_scroll":
                img = _render_timeline_frame(t, p, beat, bg_photo, series_tag, w, h, cfg)
            else:
                img = _render_archival_photo_frame(t, p, beat, photo_img, series_tag, w, h, cfg)
            frame_batch.extend(img.tobytes())
            if len(frame_batch) >= w * h * 3 * 4:
                proc.stdin.write(frame_batch)
                frame_batch.clear()
        if frame_batch:
            proc.stdin.write(frame_batch)
    except BrokenPipeError:
        pass
    finally:
        _SCALED_CACHE.clear()
        try:
            proc.stdin.close()
        except Exception:
            pass
        rc = proc.wait()

    if rc == 0 and tmp_mp4.exists() and tmp_mp4.stat().st_size > 4096:
        tmp_mp4.replace(out_mp4)
        return True
    tmp_mp4.unlink(missing_ok=True)
    return False


def render_vox_beat(
    beat: dict,
    photos: Dict[str, Image.Image],
    series_tag: str,
    out_mp4: Path,
    ffmpeg_bin: str,
    aspect: str = "9:16",
    visual_theme: str = "archival",
    variant_seed: int = 0,
) -> None:
    photo_key = beat.get("photo", "")
    backdrop = photos.get(photo_key)
    photo_img = backdrop or (next(iter(photos.values())) if photos else Image.new("RGB", (800, 800), (30, 40, 55)))
    cfg = _theme_cfg(visual_theme, variant_seed)
    cfg["visual_controls"] = _visual_controls(beat=beat)
    era = str(beat.get("_era_style", "")).lower()
    if era == "seventeenth-century":
        cfg.update({
            "bg": (27, 24, 20), "bg_alt": (45, 37, 27), "accent": (194, 151, 78),
            "accent_alt": (231, 213, 174), "card_bg": (38, 31, 23, 245),
            "border_line": (145, 112, 70), "photo_matte": (224, 211, 182, 255),
            "photo_border": (111, 83, 50, 255), "pill_radius": 2, "header_style": "title_block",
        })
    elif era == "late-modern-1970s":
        cfg.update({"accent": (236, 174, 62), "accent_alt": (114, 190, 174), "pill_radius": 1})
    elif era == "space-age":
        cfg.update({"accent": (110, 210, 255), "accent_alt": (244, 244, 220), "pill_radius": 8})
    cfg["era_style"] = era

    # Try RTX 5080 hardware NVENC first; fall back cleanly to multi-thread libx264 if NVENC sessions cap out
    if not _encode_frames_to_mp4(beat, photo_img, backdrop, series_tag, out_mp4, ffmpeg_bin, aspect, cfg, use_nvenc=True):
        if not _encode_frames_to_mp4(beat, photo_img, backdrop, series_tag, out_mp4, ffmpeg_bin, aspect, cfg, use_nvenc=False):
            raise RuntimeError(f"Failed encoding beat {beat.get('id')} to {out_mp4}")


def _worker_render_beat_task(
    beat: dict,
    arch_dir_str: str,
    series_tag: str,
    out_mp4_str: str,
    ffmpeg_bin: str,
    aspect: str,
    visual_theme: str,
    variant_seed: int,
) -> int:
    arch_dir = Path(arch_dir_str)
    photo_key = beat.get("photo", "")
    photos: Dict[str, Image.Image] = {}
    if photo_key and (arch_dir / f"{photo_key}.png").exists():
        photos[photo_key] = Image.open(arch_dir / f"{photo_key}.png").convert("RGB")
    else:
        # Pick a deterministic topical backdrop photo per beat ID so data/diagram slides vary visually across the video!
        all_pngs = sorted(arch_dir.glob("*.png"))
        if all_pngs:
            pick = all_pngs[int(beat.get("id", 0)) % len(all_pngs)]
            photos[pick.stem] = Image.open(pick).convert("RGB")
    render_vox_beat(
        beat,
        photos,
        series_tag,
        Path(out_mp4_str),
        ffmpeg_bin,
        aspect=aspect,
        visual_theme=visual_theme,
        variant_seed=variant_seed,
    )
    return int(beat["id"])


RENDERER_VERSION = "v3_diverse_charts_layouts"


def _beat_signature(beat: dict, arch_dir: Path, series_tag: str, aspect: str, visual_theme: str, variant_seed: int) -> str:
    pkey = beat.get("photo", "")
    pfile = arch_dir / f"{pkey}.png"
    pmtime = int(pfile.stat().st_mtime) if pkey and pfile.exists() else 0
    visual_copy = {k: v for k, v in beat.items() if k not in ("narration", "start_sec", "end_sec")}
    payload = json.dumps(
        {
            "rv": RENDERER_VERSION,
            "vt": visual_theme,
            "vs": variant_seed % 6,
            "b": visual_copy,
            "s": series_tag,
            "a": aspect,
            "m": pmtime,
        },
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def render_all_vox(project_dir: Path, project: dict, force: bool = False) -> None:
    """
    Parallel Multi-Core (Ryzen 7 9800X3D) + RTX 5080 NVENC 60 FPS Renderer with Automatic Beat Checkpointing.
    """
    ensure_archival_assets(project_dir, project)
    arch_dir = project_dir / "archival"
    renders_dir = project_dir / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    ckpt_file = renders_dir / "checkpoints.json"
    checkpoints: Dict[str, str] = {}
    if ckpt_file.exists():
        try:
            checkpoints = json.loads(ckpt_file.read_text(encoding="utf-8"))
        except Exception:
            checkpoints = {}

    series_tag = project.get("series_tag", "DOCUMENTARY FEATURE")
    aspect = project.get("aspect", "9:16")
    visual_theme = resolve_visual_theme(project)
    # Pair shares the same visual variant seed so 16:9 and 9:16 match each other while differing from other pairs
    seed_key = project.get("pair_id") or project.get("slug") or project_dir.name
    variant_seed = _variant_seed(seed_key)

    ffmpeg_bin = find_ffmpeg()
    beats = project["beats"]
    era_style = resolve_era_style(project)
    project_visual_controls = project.get("visual_controls", {})
    for beat in beats:
        beat["_era_style"] = era_style
        if isinstance(project_visual_controls, dict) and project_visual_controls:
            beat["visual_controls"] = dict(project_visual_controls)
    total = len(beats)

    pending_beats: List[Tuple[dict, Path, str]] = []
    for idx, beat in enumerate(beats):
        bid = int(beat.get("id", idx))
        out_mp4 = renders_dir / f"beat_{bid:02d}.mp4"
        sig = _beat_signature(beat, arch_dir, series_tag, aspect, visual_theme, variant_seed)
        ck_key = f"beat_{bid:02d}"

        if not force and out_mp4.exists() and out_mp4.stat().st_size > 8192:
            if checkpoints.get(ck_key) == sig:
                print(f"[Vox 60FPS {aspect}] Beat {bid:02d} ✓ Cached checkpoint ({out_mp4.name})", flush=True)
                continue

        pending_beats.append((beat, out_mp4, sig))

    ckpt_file.write_text(json.dumps(checkpoints, indent=2), encoding="utf-8")
    if not pending_beats:
        print(f"[Vox 60FPS {aspect}] All {total} beats already rendered & verified on disk (theme={visual_theme})!", flush=True)
        return

    # Use the full physical-core-class concurrency available on this workstation.
    # This machine has 8 physical cores/16 logical threads and 1080p/60 FPS scenes
    # are CPU frame-generation bound before NVENC encoding becomes the bottleneck.
    workers = min(8, max(1, (os.cpu_count() or 8) // 2), len(pending_beats))
    done_so_far = total - len(pending_beats)
    print(
        f"[Vox 60FPS {aspect}] Rendering {len(pending_beats)} scene(s) [theme={visual_theme}] across {workers} parallel CPU+NVENC workers...",
        flush=True,
    )

    with ProcessPoolExecutor(max_workers=workers) as pool:
        fut_map = {
            pool.submit(
                _worker_render_beat_task,
                b,
                str(arch_dir),
                series_tag,
                str(out_mp4),
                ffmpeg_bin,
                aspect,
                visual_theme,
                variant_seed,
            ): (int(b.get("id", 0)), sig)
            for b, out_mp4, sig in pending_beats
        }
        for fut in as_completed(fut_map):
            bid, sig = fut_map[fut]
            fut.result()  # Raise immediately if a worker failed
            done_so_far += 1
            checkpoints[f"beat_{bid:02d}"] = sig
            ckpt_file.write_text(json.dumps(checkpoints, indent=2), encoding="utf-8")
            print(f"[Vox 60FPS {aspect}] Beat {done_so_far - 1:02d} finished ({done_so_far}/{total} complete)", flush=True)
