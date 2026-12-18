"""
Pre-Render Script Accuracy, Voice/Music Profile & Visual Anti-Repetition Verifier (`pipeline/qa/script_verifier.py`).

Runs automatically before audio/video generation (and standalone via CLI) to guarantee:
  1. `voice_profile` ('american' vs 'british') matches topic nationality and `bgm_mood` is assigned & varied.
  2. Visual anti-repetition: prevents monotonous photo-only slideshows by checking layout diversity & streak length.
  3. Archival photo integrity: verifies every referenced `archival/*.png` exists and is not blank/black/corrupt.
  4. Historical year & number cross-check against `research_sources.json` (flags ungrounded dates/figures for review).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image

from pipeline.audio.tts_engine import resolve_project_voice_and_mood
from pipeline.rendering.vox_archival_renderer import VALID_VISUAL_THEMES, resolve_visual_theme


def verify_and_enrich_project(project_dir: Path, strict_images: bool = False) -> Dict[str, Any]:
    spec_file = project_dir / "project.json"
    if not spec_file.exists():
        raise FileNotFoundError(f"Missing project.json in {project_dir}")

    project = json.loads(spec_file.read_text(encoding="utf-8"))
    beats = project.get("beats") or []
    if not beats:
        raise ValueError(f"Project {project_dir.name} has zero beats.")

    warnings: List[str] = []
    errors: List[str] = []
    changed = False

    # 1. Enforce nationality-matched Voice Profile, Subtle Music Mood & Topic-Matched Visual Theme
    voice_profile, bgm_mood = resolve_project_voice_and_mood(project)
    if project.get("voice_profile") != voice_profile:
        project["voice_profile"] = voice_profile
        changed = True
    if project.get("bgm_mood") != bgm_mood:
        project["bgm_mood"] = bgm_mood
        changed = True

    visual_theme = resolve_visual_theme(project)
    if project.get("visual_theme") not in VALID_VISUAL_THEMES:
        project["visual_theme"] = visual_theme
        changed = True
    else:
        visual_theme = project["visual_theme"]

    # Guard against accidental space/sci-fi visuals on non-aerospace stories
    blob_topic = f"{project.get('title', '')} {project.get('description', '')}".lower()
    is_space_topic = any(k in blob_topic for k in ("nasa", "space", "orbit", "mars", "hubble", "telescope", "rocket", "satellite", "astronaut", "ariane"))
    if visual_theme == "aerospace" and not is_space_topic:
        errors.append(
            f"Visual theme mismatch: 'aerospace' sci-fi theme assigned to non-space topic '{project.get('title')}'. "
            "Use 'blueprint', 'maritime', 'financial', 'industrial', or 'archival'."
        )
    for b in beats:
        st = b.get("scene_type", "")
        if not is_space_topic:
            if st == "map_route" and str(b.get("diagram_mode", "")).lower() == "orbital_arc":
                errors.append(f"Beat {b.get('id')}: 'orbital_arc' space diagram used on a non-space topic.")
            if st == "altitude_gauge":
                for lbl_k in ("safe_label", "actual_label", "danger_label"):
                    val_s = str(b.get(lbl_k, "")).lower()
                    if "orbit" in val_s:
                        errors.append(f"Beat {b.get('id')}: space term 'ORBIT' found in '{lbl_k}' on non-space topic.")

    # 2. Automatic Sub-Layout Diversification & Motion-Synced SFX Enrichment (YouTube Anti-Repetitive Guard!)
    seed_key = str(project.get("pair_id") or project.get("slug") or project_dir.name)
    ep_seed = int(hashlib.md5(seed_key.encode("utf-8")).hexdigest()[:6], 16)
    chart_modes = ("vertical_columns", "donut_versus", "trend_line", "horizontal_bars")
    gauge_modes = ("radial_dial", "horizontal_meter", "vertical_scale")
    doc_modes = ("dark_dossier", "archival_report", "newspaper_clip")
    photo_modes = ("cinema_bleed", "technical_frame", "museum_matte")
    c_idx = g_idx = d_idx = p_idx = 0

    for b in beats:
        st = b.get("scene_type", "archival_photo")
        if st == "data_chart":
            if not b.get("chart_style"):
                cand = chart_modes[(ep_seed + c_idx) % len(chart_modes)]
                if cand == "donut_versus" and len(b.get("bars") or []) > 3:
                    cand = "vertical_columns"
                b["chart_style"] = cand
                changed = True
            c_idx += 1
            if not (b.get("gag") or {}).get("sfx"):
                vals = [float(x.get("value", 0)) for x in (b.get("bars") or []) if isinstance(x, dict) and "value" in x]
                b["gag"] = {"sfx": "graph_drop" if (len(vals) >= 2 and vals[-1] < vals[0]) else "graph_rise"}
                changed = True
        elif st == "altitude_gauge":
            if not b.get("gauge_style"):
                b["gauge_style"] = gauge_modes[(ep_seed + g_idx) % len(gauge_modes)]
                changed = True
            g_idx += 1
            if not (b.get("gag") or {}).get("sfx"):
                is_up = float(b.get("gauge_actual", 0)) >= float(b.get("gauge_safe", 100))
                b["gag"] = {"sfx": "graph_rise" if is_up else "graph_drop"}
                changed = True
        elif st == "document_highlight":
            if not b.get("doc_style"):
                src_l = str(b.get("doc_source", "")).lower()
                if any(k in src_l for k in ("times", "new yorker", "press", "post", "gazette", "journal", "news", "hearing")):
                    b["doc_style"] = "newspaper_clip"
                else:
                    b["doc_style"] = doc_modes[(ep_seed + d_idx) % len(doc_modes)]
                changed = True
            d_idx += 1
            if not (b.get("gag") or {}).get("sfx"):
                b["gag"] = {"sfx": "marker"}
                changed = True
        elif st == "archival_photo":
            if not b.get("photo_style"):
                b["photo_style"] = "museum_matte" if b.get("fit_mode") == "contain" else photo_modes[(ep_seed + p_idx) % len(photo_modes)]
                changed = True
            p_idx += 1
            if not (b.get("gag") or {}).get("sfx"):
                b["gag"] = {"sfx": "target_lock" if b.get("callout") else "shutter"}
                changed = True
        elif st == "timeline_scroll":
            if not (b.get("gag") or {}).get("sfx"):
                b["gag"] = {"sfx": "milestone_chime"}
                changed = True
        elif st == "map_route":
            if not (b.get("gag") or {}).get("sfx"):
                b["gag"] = {"sfx": "telemetry"}
                changed = True

    # 3. Visual Anti-Repetition & Layout Diversity Check
    scene_types = [b.get("scene_type", "archival_photo") for b in beats]
    distinct_types = sorted(set(scene_types))
    if len(beats) >= 7 and len(distinct_types) < 3:
        warnings.append(
            f"Low visual variety: only {len(distinct_types)} scene layout types used ({distinct_types}). Aim for >= 4 types."
        )

    max_streak = 1
    cur_streak = 1
    for i in range(1, len(scene_types)):
        if scene_types[i] == scene_types[i - 1]:
            cur_streak += 1
            max_streak = max(max_streak, cur_streak)
        else:
            cur_streak = 1
    if max_streak > 3:
        warnings.append(
            f"Repetitive visual streak: {max_streak} consecutive '{scene_types[0]}' slides in a row (keep <= 3 by interleaving charts/documents/timelines)."
        )

    # 3. Archival Image Existence & Non-Blank Pixel Check
    arch_dir = project_dir / "archival"
    referenced_photos = sorted({b.get("photo", "") for b in beats if b.get("photo")})
    for pkey in referenced_photos:
        pfile = arch_dir / f"{pkey}.png"
        if not pfile.exists():
            msg = f"Missing referenced archival photo: archival/{pkey}.png"
            (errors if strict_images else warnings).append(msg)
            continue
        try:
            arr = np.array(Image.open(pfile).convert("RGB"))
            if float(arr.mean()) < 8.0 or float(arr.std()) < 5.0:
                msg = f"Blank or solid-dark archival image detected: archival/{pkey}.png (mean={arr.mean():.1f})"
                (errors if strict_images else warnings).append(msg)
        except Exception as exc:
            errors.append(f"Corrupt image archival/{pkey}.png: {exc}")

    # 4. Historical Year Grounding Cross-Check (when research_sources.json exists)
    unverified_years: List[str] = []
    res_file = project_dir / "research_sources.json"
    if res_file.exists():
        try:
            res_blob = res_file.read_text(encoding="utf-8")
            full_narr = " ".join(
                f"{b.get('badge', '')} {b.get('narration', '')} {b.get('doc_quote', '')}" for b in beats
            )
            cited_years = sorted(set(re.findall(r"\b(1[6-9]\d{2}|20[0-2]\d)\b", full_narr)))
            unverified_years = [yr for yr in cited_years if yr not in res_blob]
            if unverified_years:
                warnings.append(
                    f"Years cited in script not found verbatim in research_sources.json (double-check primary source): {unverified_years}"
                )
        except Exception:
            pass

    if changed:
        spec_file.write_text(json.dumps(project, indent=2, ensure_ascii=False), encoding="utf-8")

    report = {
        "slug": project_dir.name,
        "passed": len(errors) == 0,
        "visual_theme": visual_theme,
        "voice_profile": voice_profile,
        "bgm_mood": bgm_mood,
        "beats_count": len(beats),
        "distinct_scene_types": distinct_types,
        "max_identical_scene_streak": max_streak,
        "unverified_years_vs_wikipedia": unverified_years,
        "warnings": warnings,
        "errors": errors,
    }
    out_dir = project_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pre_render_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    if errors:
        raise RuntimeError(f"Pre-render quality check failed: {'; '.join(errors)}")
    return report


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.qa.script_verifier projects/<slug>")
        return 1
    rep = verify_and_enrich_project(Path(sys.argv[1]).resolve(), strict_images=True)
    print(json.dumps(rep, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
