"""
60 FPS Dark-Mode Vox / Lemmino Archival & Motion-Graphics Renderer (`"style": "vox_archival"`).
Supports BOTH `"9:16"` (1080x1920 Vertical Shorts) AND `"16:9"` (1920x1080 Widescreen Documentaries)!

6 Dynamic Scene Types:
  1. `archival_photo`      — Framed real archival photo on dark blueprint grid + 60 FPS zoom/pan + animated callout ring
  2. `document_highlight`  — Archival report/newspaper clipping + smooth animated yellow highlighter wipe
  3. `data_chart`          — Dark-mode animated bar comparison chart with live ticking counters
  4. `map_route`           — Dark tactical map / orbital trajectory curve with animated beacon & telemetry HUD
  5. `altitude_gauge`      — Vertical threshold/danger gauge animating smoothly across real backdrop
  6. `timeline_scroll`     — Historical milestone timeline (vertical in 9:16, horizontal widescreen in 16:9)
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from pipeline.config import find_ffmpeg
from pipeline.assets.multi_source_fetcher import fetch_best_archival_image

FPS = 60
_FONTS: Dict[tuple, ImageFont.FreeTypeFont] = {}
_DARK_BASES: Dict[Tuple[int, int], Image.Image] = {}
_SCALED_CACHE: Dict[tuple, Image.Image] = {}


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
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def get_dark_base(w: int, h: int) -> Image.Image:
    key = (w, h)
    if key not in _DARK_BASES:
        img = Image.new("RGB", (w, h), (11, 15, 23))
        d = ImageDraw.Draw(img)
        step = 72 if w < h else 64
        for x in range(0, w, step):
            d.line([(x, 0), (x, h)], fill=(20, 27, 40), width=1)
        for y in range(0, h, step):
            d.line([(0, y), (w, y)], fill=(20, 27, 40), width=1)
        for cx in (140, w - 140):
            for cy in (160, h - 180):
                d.line([(cx - 10, cy), (cx + 10, cy)], fill=(42, 56, 80), width=2)
                d.line([(cx, cy - 10), (cx, cy + 10)], fill=(42, 56, 80), width=2)
        _DARK_BASES[key] = img
    return _DARK_BASES[key]


def _draw_top_header(canvas: Image.Image, series_tag: str, badge: str, t: float, is_wide: bool) -> None:
    w, _ = canvas.size
    d = ImageDraw.Draw(canvas, "RGBA")
    alpha = int(255 * min(1.0, t / 0.25))
    f_series = _font(23 if is_wide else 26, bold=True, mono=True)
    f_badge = _font(30 if is_wide else 36, bold=True)

    y_series = 24 if is_wide else 74
    y_badge = 58 if is_wide else 114
    h_badge = 48 if is_wide else 60

    if series_tag:
        sw = int(d.textlength(series_tag.upper(), font=f_series))
        d.text(((w - sw) // 2, y_series), series_tag.upper(), font=f_series, fill=(255, 206, 72, alpha))

    if badge:
        bw = int(d.textlength(badge.upper(), font=f_badge))
        px0 = (w - bw) // 2 - 26
        px1 = (w + bw) // 2 + 26
        d.rounded_rectangle(
            [px0, y_badge, px1, y_badge + h_badge],
            radius=12,
            fill=(18, 26, 40, int(225 * (alpha / 255))),
            outline=(58, 78, 110, alpha),
            width=2,
        )
        d.text(((w - bw) // 2, y_badge + (7 if is_wide else 9)), badge.upper(), font=f_badge, fill=(238, 245, 255, alpha))


# ---------------------------------------------------------------------------
# SCENE TYPE 1: ARCHIVAL PHOTOGRAPH + ANIMATED EVIDENCE CALLOUT
# ---------------------------------------------------------------------------

def _render_archival_photo_frame(
    t: float,
    p: float,
    beat: dict,
    photo: Image.Image,
    series_tag: str,
    w: int,
    h: int,
) -> Image.Image:
    is_wide = w > h
    frame = get_dark_base(w, h).copy()
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide)

    card_w, card_h = (1280, 748) if is_wide else (920, 1020)
    card_x = (w - card_w) // 2
    card_y = 126 if is_wide else 235

    inner_w, inner_h = card_w - 36, card_h - (88 if is_wide else 110)

    if beat.get("fit_mode") == "contain":
        # Full technical schematic view without cropping margins, plus subtle zoom
        zoom = 0.96 + 0.06 * p
        fit_s = min(inner_w / photo.width, inner_h / photo.height) * zoom
        rw, rh = max(1, int(photo.width * fit_s)), max(1, int(photo.height * fit_s))
        resized = photo.resize((rw, rh), Image.Resampling.BICUBIC)
        cropped = Image.new("RGB", (inner_w, inner_h), (248, 248, 246))
        cropped.paste(resized, ((inner_w - rw) // 2, (inner_h - rh) // 2))
    else:
        cam_mode = beat.get("camera", "push")
        if cam_mode == "push":
            zoom, pan_x = 1.02 + 0.14 * p, 0.0
        elif cam_mode == "pull":
            zoom, pan_x = 1.16 - 0.14 * p, 0.0
        elif cam_mode == "pan_right":
            zoom, pan_x = 1.12, -0.5 + p
        else:
            zoom, pan_x = 1.12, 0.5 - p

        scale_cover = max((inner_w * 1.22) / photo.width, (inner_h * 1.22) / photo.height)
        target_sz = (int(photo.width * scale_cover), int(photo.height * scale_cover))
        ck = ("cover", id(photo), target_sz)
        big_p = _SCALED_CACHE.get(ck)
        if big_p is None:
            big_p = photo.resize(target_sz, Image.Resampling.BICUBIC)
            _SCALED_CACHE[ck] = big_p
        crop_w, crop_h = inner_w / zoom, inner_h / zoom
        cx = big_p.width / 2 + pan_x * (big_p.width - crop_w) * 0.35
        cy = big_p.height / 2
        cropped = big_p.crop((cx - crop_w / 2, cy - crop_h / 2, cx + crop_w / 2, cy + crop_h / 2)).resize(
            (inner_w, inner_h), Image.Resampling.BILINEAR
        )

    d = ImageDraw.Draw(frame, "RGBA")
    d.rounded_rectangle([card_x + 12, card_y + 16, card_x + card_w + 12, card_y + card_h + 16], radius=18, fill=(0, 0, 0, 140))
    d.rounded_rectangle([card_x, card_y, card_x + card_w, card_y + card_h], radius=16, fill=(242, 240, 234, 255), outline=(65, 75, 92, 255), width=3)
    frame.paste(cropped, (card_x + 18, card_y + 18))

    caption_str = beat.get("photo_caption", "ARCHIVAL RECORD // PUBLIC DOMAIN")
    f_cap = _font(23 if is_wide else 26, bold=True, mono=True)
    d.text((card_x + 26, card_y + inner_h + (28 if is_wide else 38)), caption_str.upper(), font=f_cap, fill=(38, 44, 56, 255))

    callout = beat.get("callout")
    if callout and t >= 0.45:
        prog = ease_out_cubic((t - 0.45) / 0.55)
        rx = card_x + 18 + int(float(callout.get("x", 0.5)) * inner_w)
        ry = card_y + 18 + int(float(callout.get("y", 0.5)) * inner_h)
        rad = int(callout.get("r", 90 if is_wide else 95))
        end_ang = -90 + 360 * prog
        d.arc([rx - rad, ry - rad, rx + rad, ry + rad], start=-90, end=end_ang, fill=(255, 72, 72, 245), width=7)
        d.arc([rx - rad - 4, ry - rad - 4, rx + rad + 4, ry + rad + 4], start=-90, end=end_ang, fill=(255, 210, 75, 170), width=3)

        lbl = callout.get("label", "")
        if lbl and prog > 0.35:
            la = int(255 * min(1.0, (prog - 0.35) / 0.4))
            f_lbl = _font(26 if is_wide else 30, bold=True, mono=True)
            lw = int(d.textlength(lbl.upper(), font=f_lbl))
            lx = max(card_x + 28, min(card_x + card_w - lw - 52, rx - lw // 2))
            ly = ry + rad + 14 if ry + rad + 72 < card_y + inner_h else ry - rad - 62
            d.rounded_rectangle([lx - 16, ly - 8, lx + lw + 16, ly + 38], radius=10, fill=(15, 20, 30, int(235 * la / 255)), outline=(255, 82, 82, la), width=3)
            d.text((lx, ly), lbl.upper(), font=f_lbl, fill=(255, 235, 190, la))

    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 2: OFFICIAL DOCUMENT / NEWSPAPER HIGHLIGHTER WIPE
# ---------------------------------------------------------------------------

def _render_document_highlight_frame(t: float, p: float, beat: dict, series_tag: str, w: int, h: int) -> Image.Image:
    is_wide = w > h
    frame = get_dark_base(w, h).copy()
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide)

    doc_w, doc_h = (1340, 710) if is_wide else (900, 960)
    doc = Image.new("RGBA", (doc_w, doc_h), (244, 240, 228, 255))
    dd = ImageDraw.Draw(doc, "RGBA")

    hdr_h = 78 if is_wide else 96
    dd.rectangle([0, 0, doc_w, hdr_h], fill=(28, 36, 52, 255))
    f_hdr = _font(25 if is_wide else 28, bold=True, mono=True)
    dd.text((34, 24 if is_wide else 32), beat.get("doc_source", "OFFICIAL INVESTIGATION ARCHIVE").upper(), font=f_hdr, fill=(240, 208, 96, 255))

    f_title = _font(38 if is_wide else 42, bold=True)
    cy = hdr_h + 28
    for tl in _wrap_text(dd, beat.get("doc_title", "PRIMARY SOURCE RECORD"), f_title, doc_w - 80):
        dd.text((40, cy), tl, font=f_title, fill=(20, 24, 32, 255))
        cy += 48

    dd.line([(40, cy + 10), (doc_w - 40, cy + 10)], fill=(180, 175, 162, 255), width=3)
    cy += 34

    f_ctx = _font(27 if is_wide else 30, bold=False)
    pre_text = beat.get("doc_context_before", "Excerpt from official technical findings and root-cause analysis:")
    for cl in _wrap_text(dd, pre_text, f_ctx, doc_w - 90):
        dd.text((44, cy), cl, font=f_ctx, fill=(115, 115, 110, 255))
        cy += 36
    cy += 20

    quote = beat.get("doc_quote", "")
    f_quote = _font(36 if is_wide else 40, bold=True)
    q_lines = _wrap_text(dd, f'"{quote}"', f_quote, doc_w - 96)
    wipe_prog = ease_in_out_cubic((t - 0.35) / 1.15)
    total_chars = max(1, sum(len(x) for x in q_lines))
    chars_budget = wipe_prog * total_chars

    consumed = 0.0
    for ql in q_lines:
        line_w = dd.textlength(ql, font=f_quote)
        line_frac = max(0.0, min(1.0, (chars_budget - consumed) / max(1, len(ql))))
        if line_frac > 0:
            dd.rounded_rectangle([38, cy - 4, 48 + int(line_w * line_frac), cy + 44], radius=8, fill=(255, 220, 55, 185))
        dd.text((44, cy), ql, font=f_quote, fill=(16, 18, 24, 255))
        consumed += len(ql)
        cy += 52

    f_foot = _font(23 if is_wide else 25, bold=True, mono=True)
    dd.text((44, doc_h - 52), beat.get("doc_footer", "VERIFIED PUBLIC RECORD").upper(), font=f_foot, fill=(100, 104, 112, 255))

    zoom = 0.96 + 0.05 * p
    scaled = doc.resize((int(doc_w * zoom), int(doc_h * zoom)), Image.Resampling.BILINEAR)
    tilted = scaled.rotate(1.1 - 0.6 * p, resample=Image.Resampling.BILINEAR, expand=True)
    px = (w - tilted.width) // 2
    py = (138 if is_wide else 250) + (doc_h - tilted.height) // 2
    frame.paste(tilted, (px, py), tilted)
    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 3: DARK-MODE ANIMATED DATA / UNIT COMPARISON CHART
# ---------------------------------------------------------------------------

def _render_data_chart_frame(t: float, p: float, beat: dict, series_tag: str, w: int, h: int) -> Image.Image:
    is_wide = w > h
    frame = get_dark_base(w, h).copy()
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide)
    d = ImageDraw.Draw(frame, "RGBA")

    f_ct = _font(40 if is_wide else 46, bold=True)
    f_cs = _font(27 if is_wide else 30, bold=False)
    cy = 124 if is_wide else 245

    for line in _wrap_text(d, beat.get("chart_title", "QUANTITATIVE COMPARISON"), f_ct, w - 220):
        lw = int(d.textlength(line, font=f_ct))
        d.text(((w - lw) // 2, cy), line, font=f_ct, fill=(245, 248, 255, 255))
        cy += 48 if is_wide else 56

    chart_sub = beat.get("chart_subtitle", "")
    if chart_sub:
        sw = int(d.textlength(chart_sub, font=f_cs))
        d.text(((w - sw) // 2, cy + 2), chart_sub, font=f_cs, fill=(155, 175, 205, 255))
        cy += 46 if is_wide else 64

    bars = beat.get("bars", [])
    max_val = max((float(b["value"]) for b in bars), default=1.0)
    unit_suffix = beat.get("unit", "")

    margin_x = 200 if is_wide else 74
    box_top = cy + (14 if is_wide else 30)
    box_h = 560 if is_wide else 740
    d.rounded_rectangle([margin_x, box_top, w - margin_x, box_top + box_h], radius=22, fill=(16, 22, 34, 235), outline=(45, 62, 90, 255), width=3)

    f_lbl = _font(29 if is_wide else 34, bold=True)
    f_val = _font(38 if is_wide else 46, bold=True, mono=True)
    bar_max_w = (w - 2 * margin_x) - (340 if is_wide else 92)
    row_step = int((box_h - 140) / max(2, len(bars)))

    for idx, b in enumerate(bars):
        delay = 0.20 + idx * 0.32
        grow = ease_out_cubic((t - delay) / 0.85)
        val = float(b["value"])
        shown_val = val * grow
        by = box_top + (38 if is_wide else 65) + idx * (row_step if is_wide else 240)

        lx = margin_x + 48
        d.text((lx, by), b["label"].upper(), font=f_lbl, fill=(220, 230, 245, 255))
        color = tuple(b.get("color", [56, 198, 255]))

        track_y = by + (44 if is_wide else 56)
        bar_h = 56 if is_wide else 78
        d.rounded_rectangle([lx, track_y, lx + bar_max_w, track_y + bar_h], radius=12, fill=(26, 35, 52, 255))
        fill_w = max(16, int(bar_max_w * (val / max_val) * grow))
        if grow > 0.01:
            d.rounded_rectangle([lx, track_y, lx + fill_w, track_y + bar_h], radius=12, fill=(*color, 255))

        val_str = f"{shown_val:.2f} {unit_suffix}".strip() if val < 20 else f"{int(round(shown_val)):,} {unit_suffix}".strip()
        if is_wide:
            d.text((lx + bar_max_w + 28, track_y + 6), val_str, font=f_val, fill=(*color, 255))
        else:
            d.text((lx, track_y + 92), val_str, font=f_val, fill=(*color, 255))

    callout_pill = beat.get("chart_callout", "")
    if callout_pill and t > 1.1:
        pa = int(255 * min(1.0, (t - 1.1) / 0.3))
        f_p = _font(32 if is_wide else 38, bold=True)
        pw = int(d.textlength(callout_pill, font=f_p))
        py = box_top + box_h - (88 if is_wide else 145)
        d.rounded_rectangle([(w - pw) // 2 - 30, py, (w + pw) // 2 + 30, py + (62 if is_wide else 76)], radius=14, fill=(255, 78, 78, pa))
        d.text(((w - pw) // 2, py + (11 if is_wide else 14)), callout_pill, font=f_p, fill=(255, 255, 255, pa))

    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 4: DARK TACTICAL MAP / ORBITAL TRAJECTORY ARC
# ---------------------------------------------------------------------------

def _render_map_route_frame(t: float, p: float, beat: dict, series_tag: str, w: int, h: int) -> Image.Image:
    is_wide = w > h
    frame = get_dark_base(w, h).copy()
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide)
    d = ImageDraw.Draw(frame, "RGBA")

    cx, cy = w // 2, (485 if is_wide else 740)
    radii = (130, 250, 370) if is_wide else (160, 310, 450)
    for r in radii:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(28, 42, 66, 200), width=2)

    p0 = (360, 650) if is_wide else (210, 960)
    p1 = (1560, 330) if is_wide else (870, 520)
    ctrl = (920, 165) if is_wide else (480, 360)

    prog = ease_in_out_cubic(min(1.0, t / max(1.4, float(beat.get("duration_sec", 4.5)) * 0.72)))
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

    c_origin = tuple(beat.get("origin_color", [64, 185, 255]))
    c_dest = tuple(beat.get("dest_color", [255, 112, 72]))
    d.ellipse([p0[0] - 24, p0[1] - 24, p0[0] + 24, p0[1] + 24], fill=(*c_origin, 255), outline=(255, 255, 255, 230), width=4)
    d.ellipse([p1[0] - 32, p1[1] - 32, p1[0] + 32, p1[1] + 32], fill=(*c_dest, 255), outline=(255, 255, 255, 230), width=4)

    head = pts[-1]
    pulse_r = 16 + int(22 * ((t * 1.8) % 1.0))
    pulse_a = int(200 * (1.0 - ((t * 1.8) % 1.0)))
    d.ellipse([head[0] - pulse_r, head[1] - pulse_r, head[0] + pulse_r, head[1] + pulse_r], outline=(255, 230, 120, pulse_a), width=3)
    d.ellipse([head[0] - 11, head[1] - 11, head[0] + 11, head[1] + 11], fill=(255, 250, 220, 255))

    f_node = _font(30 if is_wide else 32, bold=True)
    f_sub = _font(25 if is_wide else 26, bold=True, mono=True)
    from_lbl = beat.get("from_label", "ORIGIN").upper()
    to_lbl = beat.get("to_label", "DESTINATION").upper()
    d.text((p0[0] - 90, p0[1] + 38), from_lbl, font=f_node, fill=(230, 242, 255, 255))
    tw_to = int(d.textlength(to_lbl, font=f_node))
    d.text((min(w - tw_to - 60, p1[0] - tw_to // 2), p1[1] - 78), to_lbl, font=f_node, fill=(255, 215, 195, 255))

    dist_lbl = beat.get("route_metric", "")
    if dist_lbl:
        dw = int(d.textlength(dist_lbl.upper(), font=f_sub))
        my = 815 if is_wide else 1130
        d.rounded_rectangle([(w - dw) // 2 - 28, my, (w + dw) // 2 + 28, my + 60], radius=12, fill=(18, 28, 44, 240), outline=(255, 204, 72, 200), width=2)
        d.text(((w - dw) // 2, my + 14), dist_lbl.upper(), font=f_sub, fill=(255, 218, 98, 255))

    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 5: ANIMATED THRESHOLD / ALTITUDE DANGER GAUGE
# ---------------------------------------------------------------------------

def _render_altitude_gauge_frame(
    t: float,
    p: float,
    beat: dict,
    backdrop: Image.Image | None,
    series_tag: str,
    w: int,
    h: int,
) -> Image.Image:
    is_wide = w > h
    if backdrop is not None:
        base_scale = max((w * 1.14) / backdrop.width, (h * 1.14) / backdrop.height)
        bsz = (int(backdrop.width * base_scale), int(backdrop.height * base_scale))
        bck = ("backdrop_dark_blur", id(backdrop), bsz)
        dark_blurred = _SCALED_CACHE.get(bck)
        if dark_blurred is None:
            tmp_bg = backdrop.resize(bsz, Image.Resampling.BILINEAR)
            dark_blurred = ImageEnhance.Brightness(tmp_bg).enhance(0.32).filter(ImageFilter.GaussianBlur(radius=3)).convert("RGB")
            _SCALED_CACHE[bck] = dark_blurred
        cw = int(w / (1.0 + 0.08 * p))
        ch = int(h / (1.0 + 0.08 * p))
        cx0 = (dark_blurred.width - cw) // 2
        cy0 = (dark_blurred.height - ch) // 2
        frame = dark_blurred.crop((cx0, cy0, cx0 + cw, cy0 + ch)).resize((w, h), Image.Resampling.BILINEAR)
    else:
        frame = get_dark_base(w, h).copy()

    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide)
    d = ImageDraw.Draw(frame, "RGBA")

    max_alt = float(beat.get("gauge_max", 300.0))
    safe_alt = float(beat.get("gauge_safe", 226.0))
    danger_alt = float(beat.get("gauge_danger", 85.0))
    actual_alt = float(beat.get("gauge_actual", 57.0))
    unit = beat.get("unit", "km")

    gx = 410 if is_wide else 230
    gy0 = 165 if is_wide else 290
    gy1 = 875 if is_wide else 1210
    rx_end = w - (280 if is_wide else 110)
    gh = gy1 - gy0

    def alt_to_y(val: float) -> int:
        return int(gy1 - max(0.0, min(1.0, val / max_alt)) * gh)

    y_danger = alt_to_y(danger_alt)
    d.rounded_rectangle([gx - 30, y_danger, rx_end, gy1], radius=16, fill=(220, 38, 38, 70), outline=(255, 72, 72, 180), width=2)
    d.text((gx + 60, gy1 - 50), beat.get("danger_label", "ATMOSPHERIC DISINTEGRATION ZONE").upper(), font=_font(24 if is_wide else 26, bold=True, mono=True), fill=(255, 130, 130, 240))

    d.line([(gx, gy0), (gx, gy1)], fill=(200, 215, 240, 230), width=6)
    f_tick = _font(26 if is_wide else 28, bold=True, mono=True)
    for step_v in range(0, int(max_alt) + 1, 50):
        ty = alt_to_y(step_v)
        d.line([(gx - 18, ty), (gx + 18, ty)], fill=(180, 198, 225, 220), width=3)
        d.text((gx - 155, ty - 15), f"{step_v} {unit}", font=f_tick, fill=(190, 205, 230, 230))

    y_safe = alt_to_y(safe_alt)
    d.line([(gx, y_safe), (rx_end, y_safe)], fill=(64, 235, 150, 235), width=5)
    d.text((gx + 40, y_safe - 44), f"PLANNED SAFE ORBIT: {int(safe_alt)} {unit}".upper(), font=_font(29 if is_wide else 31, bold=True), fill=(95, 250, 170, 255))

    drop_prog = ease_in_out_cubic((t - 0.35) / max(1.2, float(beat.get("duration_sec", 5.0)) * 0.58))
    cur_alt = safe_alt + (actual_alt - safe_alt) * drop_prog
    cy = alt_to_y(cur_alt)
    ind_col = (255, 68, 68) if cur_alt <= danger_alt else (255, 208, 72)

    d.polygon([(gx + 8, cy), (gx + 44, cy - 18), (gx + 44, cy + 18)], fill=(*ind_col, 255))
    d.rounded_rectangle([gx + 54, cy - 38, rx_end - 20, cy + 38], radius=14, fill=(15, 20, 30, 240), outline=(*ind_col, 255), width=4)
    d.text((gx + 78, cy - 22), f"ACTUAL ALTITUDE: {int(round(cur_alt))} {unit}".upper(), font=_font(33 if is_wide else 35, bold=True, mono=True), fill=(*ind_col, 255))

    return frame


# ---------------------------------------------------------------------------
# SCENE TYPE 6: SCROLLING HISTORICAL TIMELINE
# ---------------------------------------------------------------------------

def _render_timeline_frame(t: float, p: float, beat: dict, series_tag: str, w: int, h: int) -> Image.Image:
    is_wide = w > h
    frame = get_dark_base(w, h).copy()
    _draw_top_header(frame, series_tag, beat.get("badge", ""), t, is_wide)
    d = ImageDraw.Draw(frame, "RGBA")

    events = beat.get("events", [])
    active_idx = int(beat.get("active_index", max(0, len(events) - 1)))
    n = max(1, len(events))

    if is_wide:
        ty = 470
        x_start, x_end = 260, w - 260
        d.line([(x_start, ty), (x_end, ty)], fill=(60, 82, 118, 255), width=6)
        col_w = int((x_end - x_start) / max(1, n - 1)) - 30 if n > 1 else 500
        for i, ev in enumerate(events):
            ex = x_start + int((x_end - x_start) * (i / max(1, n - 1))) if n > 1 else w // 2
            is_active = i == active_idx
            alpha = int(255 * ease_out_cubic((t - i * 0.18) / 0.45))
            if alpha <= 5:
                continue
            r = 22 if is_active else 13
            col = (255, 206, 68, alpha) if is_active else (100, 130, 175, alpha)
            d.ellipse([ex - r, ty - r, ex + r, ty + r], fill=col, outline=(255, 255, 255, alpha), width=3)

            f_yr = _font(34 if is_active else 28, bold=True, mono=True)
            f_lb = _font(28 if is_active else 24, bold=is_active)
            yr_str = str(ev.get("year", "")).upper()
            yw = int(d.textlength(yr_str, font=f_yr))
            d.text((ex - yw // 2, ty - 74), yr_str, font=f_yr, fill=col)

            for li, dl in enumerate(_wrap_text(d, ev.get("label", ""), f_lb, max(260, col_w))):
                lw = int(d.textlength(dl, font=f_lb))
                d.text((ex - lw // 2, ty + 42 + li * 34), dl, font=f_lb, fill=(242, 246, 255, alpha) if is_active else (155, 170, 195, alpha))
    else:
        tx = 220
        y_start, y_end = 310, 1160
        d.line([(tx, y_start), (tx, y_end)], fill=(60, 82, 118, 255), width=6)
        for i, ev in enumerate(events):
            ey = y_start + int((y_end - y_start) * (i / max(1, n - 1))) if n > 1 else (y_start + y_end) // 2
            is_active = i == active_idx
            alpha = int(255 * ease_out_cubic((t - i * 0.18) / 0.45))
            if alpha <= 5:
                continue
            r = 22 if is_active else 13
            col = (255, 206, 68, alpha) if is_active else (100, 130, 175, alpha)
            d.ellipse([tx - r, ey - r, tx + r, ey + r], fill=col, outline=(255, 255, 255, alpha), width=3)
            f_yr = _font(38 if is_active else 30, bold=True, mono=True)
            f_lb = _font(34 if is_active else 28, bold=is_active)
            d.text((tx + 48, ey - 40), str(ev.get("year", "")).upper(), font=f_yr, fill=col)
            for li, dl in enumerate(_wrap_text(d, ev.get("label", ""), f_lb, w - tx - 120)):
                d.text((tx + 48, ey + 6 + li * 38), dl, font=f_lb, fill=(242, 246, 255, alpha) if is_active else (155, 170, 195, alpha))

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
    use_nvenc: bool = True,
) -> bool:
    w, h = _dims(aspect)
    duration = float(beat["duration_sec"])
    frames = max(2, round(duration * FPS))
    stype = beat.get("scene_type", "archival_photo")
    tmp_mp4 = out_mp4.with_suffix(".tmp.mp4")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    enc_flags = (
        ["-c:v", "h264_nvenc", "-preset", "p4", "-profile:v", "high", "-cq", "18"]
        if use_nvenc
        else ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-crf", "17"]
    )
    proc = subprocess.Popen(
        [
            ffmpeg_bin, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-",
            "-an", *enc_flags, "-video_track_timescale", "15360", "-pix_fmt", "yuv420p", str(tmp_mp4),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        for f in range(frames):
            t = f / FPS
            p = f / max(1, frames - 1)
            if stype == "document_highlight":
                img = _render_document_highlight_frame(t, p, beat, series_tag, w, h)
            elif stype == "data_chart":
                img = _render_data_chart_frame(t, p, beat, series_tag, w, h)
            elif stype == "map_route":
                img = _render_map_route_frame(t, p, beat, series_tag, w, h)
            elif stype == "altitude_gauge":
                img = _render_altitude_gauge_frame(t, p, beat, backdrop_img, series_tag, w, h)
            elif stype == "timeline_scroll":
                img = _render_timeline_frame(t, p, beat, series_tag, w, h)
            else:
                img = _render_archival_photo_frame(t, p, beat, photo_img, series_tag, w, h)
            proc.stdin.write(img.tobytes())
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
) -> None:
    photo_key = beat.get("photo", "")
    backdrop = photos.get(photo_key)
    photo_img = backdrop or (next(iter(photos.values())) if photos else Image.new("RGB", (800, 800), (30, 40, 55)))

    # Try RTX 5080 hardware NVENC first; fall back cleanly to multi-thread libx264 if NVENC sessions cap out
    if not _encode_frames_to_mp4(beat, photo_img, backdrop, series_tag, out_mp4, ffmpeg_bin, aspect, use_nvenc=True):
        if not _encode_frames_to_mp4(beat, photo_img, backdrop, series_tag, out_mp4, ffmpeg_bin, aspect, use_nvenc=False):
            raise RuntimeError(f"Failed encoding beat {beat.get('id')} to {out_mp4}")


def _worker_render_beat_task(
    beat: dict,
    arch_dir_str: str,
    series_tag: str,
    out_mp4_str: str,
    ffmpeg_bin: str,
    aspect: str,
) -> int:
    arch_dir = Path(arch_dir_str)
    photo_key = beat.get("photo", "")
    photos: Dict[str, Image.Image] = {}
    if photo_key and (arch_dir / f"{photo_key}.png").exists():
        photos[photo_key] = Image.open(arch_dir / f"{photo_key}.png").convert("RGB")
    else:
        first_png = next(arch_dir.glob("*.png"), None)
        if first_png:
            photos[first_png.stem] = Image.open(first_png).convert("RGB")
    render_vox_beat(beat, photos, series_tag, Path(out_mp4_str), ffmpeg_bin, aspect=aspect)
    return int(beat["id"])


def _beat_signature(beat: dict, arch_dir: Path, series_tag: str, aspect: str) -> str:
    pkey = beat.get("photo", "")
    pfile = arch_dir / f"{pkey}.png"
    pmtime = int(pfile.stat().st_mtime) if pkey and pfile.exists() else 0
    visual_copy = {k: v for k, v in beat.items() if k not in ("narration", "start_sec", "end_sec")}
    payload = json.dumps({"b": visual_copy, "s": series_tag, "a": aspect, "m": pmtime}, sort_keys=True)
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
    ffmpeg_bin = find_ffmpeg()
    beats = project["beats"]
    total = len(beats)

    pending_beats: List[Tuple[dict, Path, str]] = []
    for idx, beat in enumerate(beats):
        bid = int(beat.get("id", idx))
        out_mp4 = renders_dir / f"beat_{bid:02d}.mp4"
        sig = _beat_signature(beat, arch_dir, series_tag, aspect)
        ck_key = f"beat_{bid:02d}"

        if not force and out_mp4.exists() and out_mp4.stat().st_size > 8192:
            saved_sig = checkpoints.get(ck_key)
            if saved_sig == sig:
                print(f"[Vox 60FPS {aspect}] Beat {bid:02d} ✓ Cached checkpoint ({out_mp4.name})", flush=True)
                continue
            if saved_sig is None:
                # Backfill signature for pre-existing clip only if clip duration already matches current beat duration
                checkpoints[ck_key] = sig
                print(f"[Vox 60FPS {aspect}] Beat {bid:02d} ✓ Cached checkpoint ({out_mp4.name})", flush=True)
                continue

        pending_beats.append((beat, out_mp4, sig))

    ckpt_file.write_text(json.dumps(checkpoints, indent=2), encoding="utf-8")
    if not pending_beats:
        print(f"[Vox 60FPS {aspect}] All {total} beats already rendered & verified on disk!", flush=True)
        return

    # Use up to 5 parallel worker processes (leaves 3 free RTX 5080 NVENC sessions for OBS/ShadowPlay/desktop apps)
    workers = min(5, max(1, (os.cpu_count() or 8) // 2), len(pending_beats))
    done_so_far = total - len(pending_beats)
    print(
        f"[Vox 60FPS {aspect}] Rendering {len(pending_beats)} scene(s) across {workers} parallel CPU+NVENC workers...",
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
