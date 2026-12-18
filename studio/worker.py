"""
Subprocess Pipeline Worker (`studio/worker.py`).

Executes Zero-Token local GPU stages (Single or Dual-Pair `16:9` + `9:16`), 5-Archive photo fetches,
and YouTube Private uploads in an isolated OS process tree so `supervisor.py` can hard-kill it in <0.3s.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, Optional

from pipeline.config import CREDENTIALS_DIR, PROJECTS_DIR
from pipeline.scripting.script_generator import (
    derive_companion_short_from_longform,
    fetch_project_archival_photos,
    generate_project_from_topic,
)
from run_pipeline import (
    is_master_output_up_to_date,
    load_project,
    save_project,
    stage_assemble_and_qa,
    stage_audio_and_captions,
    stage_render_visuals,
    stage_upload_youtube,
)

SETTINGS_PATH = CREDENTIALS_DIR / "studio_settings.json"


def load_settings() -> Dict[str, Any]:
    defaults: Dict[str, Any] = {
        "llm_provider": "wikipedia_offline",
        "gemini_api_key": "",
        "gemini_model": "gemini-4-hydrogen",
        "openai_base_url": "http://127.0.0.1:11434/v1",
        "openai_api_key": "",
        "openai_model": "qwen2.5:14b",
        "pause_between_stages": False,
        "visual_image_motion": "still",
        "visual_callouts": "off",
        "visual_charts": "necessary",
    }
    if SETTINGS_PATH.exists():
        try:
            defaults.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return defaults


def _render_single_project(
    proj_dir: Path,
    label_prefix: str = "",
    pct_base: int = 20,
    pct_span: int = 78,
    pause_between_stages: bool = False,
) -> Optional[dict]:
    p1 = pct_base + int(pct_span * 0.06)
    p2 = pct_base + int(pct_span * 0.44)
    p3 = pct_base + int(pct_span * 0.86)

    voice_done = (proj_dir / "audio" / "voiceover.wav").exists() and (proj_dir / "subtitles" / "captions.ass").exists()
    spec = load_project(proj_dir)
    beats_total = len(spec.get("beats", []))
    beats_done = sum(1 for i, b in enumerate(spec.get("beats", [])) if (proj_dir / "renders" / f"beat_{int(b.get('id', i)):02d}.mp4").exists())
    all_beats_done = beats_total > 0 and beats_done >= beats_total

    print(
        f"@@STEP|3|{p1}|{label_prefix}Creating voiceover and subtitles...|"
        f"Up Next: {label_prefix}60 FPS Motion Graphics",
        flush=True,
    )
    print(f"@@PCT_RANGE|{p1}|{max(p1 + 2, p2 - 2)}", flush=True)
    stage_audio_and_captions(proj_dir)
    if not voice_done and pause_between_stages:
        print(
            f"@@WAITING_APPROVAL|{p2}|Voiceover & subtitles saved for {proj_dir.name}!|"
            f"Listen to the voiceover preview below, then click Continue to animate scenes.",
            flush=True,
        )
        return None

    print(
        f"@@STEP|4|{p2}|{label_prefix}Animating 60 FPS scenes (multi-core + RTX 5080 NVENC)...|"
        f"Up Next: {label_prefix}Final video assembly",
        flush=True,
    )
    print(f"@@PCT_RANGE|{p2}|{max(p2 + 2, p3 - 2)}", flush=True)
    stage_render_visuals(proj_dir)
    if not all_beats_done and pause_between_stages:
        print(
            f"@@WAITING_APPROVAL|{p3}|All {beats_total} animated scenes saved for {proj_dir.name}!|"
            f"Preview scenes in the Script tab, or click Continue to assemble the final video.",
            flush=True,
        )
        return None

    print(
        f"@@STEP|5|{p3}|{label_prefix}Finishing final MP4 (-14 LUFS) & thumbnail...|"
        f"Up Next: Ready to watch",
        flush=True,
    )
    print(f"@@PCT_RANGE|{p3}|{min(99, pct_base + pct_span)}", flush=True)
    return stage_assemble_and_qa(proj_dir)


def run_worker(args: argparse.Namespace) -> int:
    action = args.action
    settings = load_settings()

    # Optional standalone dual-pair generator (for offline testing / teacher demo)
    if action == "new_dual_topic":
        print(
            "@@STEP|1|10|Researching English Wikipedia & building 10-min 16:9 Full Documentary script...|"
            "Up Next: Generating paired 9:16 YouTube Short & fetching 5-archive photos",
            flush=True,
        )
        long_dir, long_spec, usage = generate_project_from_topic(
            projects_root=PROJECTS_DIR,
            topic=args.topic,
            aspect="16:9",
            series_tag=args.series_tag,
            settings=settings,
            log_fn=lambda m: print(m, flush=True),
        )
        print(
            f"@@TOKENS|{usage.get('total_tokens', 0)}|{usage.get('provider', '')}|{usage.get('model', '')}",
            flush=True,
        )

        print(
            "@@STEP|2|24|Fetching public-domain photos across 5 archives (NASA / Wikimedia / Openverse / LoC / Met)...|"
            "Up Next: Deriving paired 9:16 Short & pausing for your GO approval",
            flush=True,
        )
        fetch_project_archival_photos(long_dir, long_spec, log_fn=lambda m: print(m, flush=True))

        short_dir, short_spec = derive_companion_short_from_longform(PROJECTS_DIR, long_dir)
        pair_id = f"pair_{long_dir.name}"
        long_spec["pair_id"] = pair_id
        long_spec["companion_slug"] = short_dir.name
        short_spec["pair_id"] = pair_id
        short_spec["companion_slug"] = long_dir.name
        save_project(long_dir, long_spec)
        save_project(short_dir, short_spec)

        print(f"@@PAIR|{long_dir.name}|{short_dir.name}", flush=True)
        if args.pause_for_review:
            print(
                "@@WAITING_APPROVAL|35|Dual Scripts (16:9 + 9:16) & 5-Archive Photos ready!|"
                "Inspect/edit both tabs below, then click 'GO — Render Both Videos (0 Tokens)'.",
                flush=True,
            )
            return 0

        args.project_slug = long_dir.name
        args.companion_slug = short_dir.name
        action = "render_pair"

    proj_dir = PROJECTS_DIR / args.project_slug
    if not proj_dir.exists():
        raise FileNotFoundError(f"Project folder does not exist: {proj_dir}")

    if action == "fetch_archival":
        print(
            "@@STEP|2|25|Searching 5 public-domain archives (NASA, Wikimedia, Openverse, LoC, Met)...|"
            "Up Next: Ready for visual photo inspection",
            flush=True,
        )
        spec = load_project(proj_dir)
        if args.photo_key and args.photo_query:
            spec.setdefault("archival_queries", {})[args.photo_key] = args.photo_query
            save_project(proj_dir, spec)
        fetch_project_archival_photos(
            proj_dir, spec, force_key=args.photo_key or None, log_fn=lambda m: print(m, flush=True)
        )
        print("@@DONE|100|5-Archive photographs updated.", flush=True)
        return 0

    if action == "render_pair":
        spec_a = load_project(proj_dir)
        comp_slug = args.companion_slug or spec_a.get("companion_slug", "")
        comp_dir = (PROJECTS_DIR / comp_slug) if comp_slug else None

        # Order so 16:9 renders first and 9:16 Short renders second (or single if no companion)
        if comp_dir and comp_dir.exists():
            spec_b = load_project(comp_dir)
            if spec_a.get("aspect") == "9:16" and spec_b.get("aspect") == "16:9":
                first_dir, second_dir = comp_dir, proj_dir
            else:
                first_dir, second_dir = proj_dir, comp_dir

            pause_stages = bool(settings.get("pause_between_stages", False))
            first_up_to_date = is_master_output_up_to_date(first_dir) and not args.force_rebuild
            second_up_to_date = is_master_output_up_to_date(second_dir) and not args.force_rebuild

            # If user explicitly clicked Rebuild when both were already up to date, re-verify/re-master the active slug
            if first_up_to_date and second_up_to_date:
                if proj_dir == first_dir:
                    first_up_to_date = False
                else:
                    second_up_to_date = False

            if not first_up_to_date:
                print(f"@@ACTIVE_SLUG|{first_dir.name}", flush=True)
                qa1 = _render_single_project(first_dir, label_prefix="[1/2 • Full Video] ", pct_base=10, pct_span=45, pause_between_stages=pause_stages)
                if qa1 is None:
                    return 0
            else:
                qa1 = {"passed": True}

            if not second_up_to_date:
                print(f"@@ACTIVE_SLUG|{second_dir.name}", flush=True)
                qa2 = _render_single_project(second_dir, label_prefix="[2/2 • Short] ", pct_base=55, pct_span=43, pause_between_stages=pause_stages)
                if qa2 is None:
                    return 0
            else:
                qa2 = {"passed": True}

            ok_both = qa1.get("passed", False) and qa2.get("passed", False)
            print(f"@@ACTIVE_SLUG|{first_dir.name}", flush=True)
            print(
                f"@@DONE|100|Both 16:9 Full Video & 9:16 Short rendered! QA: {'ALL PASSED' if ok_both else 'CHECK WARNINGS'}.",
                flush=True,
            )
            return 0
        else:
            action = "render_full"

    if action == "render_full":
        print(f"@@ACTIVE_SLUG|{proj_dir.name}", flush=True)
        qa = _render_single_project(proj_dir, label_prefix="", pct_base=20, pct_span=78, pause_between_stages=bool(settings.get("pause_between_stages", False)))
        if qa is None:
            return 0
        passed = qa.get("passed", False)
        print(f"@@DONE|100|Video render complete! QA {'PASSED (60 FPS)' if passed else 'FINISHED WITH WARNINGS'}.", flush=True)
        return 0

    if action == "stage_audio":
        print("@@STEP|3|45|Synthesizing British documentary voiceover, ambient score & Whisper captions...|Up Next: Audio preview ready", flush=True)
        stage_audio_and_captions(proj_dir)
        print("@@DONE|100|Voiceover, score, SFX & captions updated.", flush=True)
        return 0

    if action == "stage_visuals":
        print("@@STEP|4|60|Rendering 60.0 FPS Vox Archival & Motion-Graphics beats...|Up Next: Re-assemble master MP4", flush=True)
        stage_render_visuals(proj_dir)
        print("@@DONE|100|60 FPS visual beats rendered.", flush=True)
        return 0

    if action == "stage_assemble":
        print("@@STEP|5|85|Mastering final MP4 (-14 LUFS), thumbnail & 9-frame QA sheet...|Up Next: Output ready", flush=True)
        stage_assemble_and_qa(proj_dir)
        print("@@DONE|100|Master MP4, thumbnail & QA sheet updated.", flush=True)
        return 0

    if action == "upload_youtube":
        print(f"@@STEP|5|80|Uploading {proj_dir.name} to YouTube Studio as '{args.privacy}' (0 tokens)...|Up Next: Generating YouTube Studio edit link", flush=True)
        res = stage_upload_youtube(proj_dir, privacy=args.privacy)
        print(f"@@DONE|100|Uploaded to YouTube ({args.privacy})! Edit in Studio: {res.get('studio_url')}", flush=True)
        return 0

    if action == "upload_pair":
        spec_a = load_project(proj_dir)
        comp_slug = args.companion_slug or spec_a.get("companion_slug", "")
        comp_dir = (PROJECTS_DIR / comp_slug) if comp_slug else None
        if comp_dir and comp_dir.exists():
            spec_b = load_project(comp_dir)
            first_dir, second_dir = (comp_dir, proj_dir) if (spec_a.get("aspect") == "9:16" and spec_b.get("aspect") == "16:9") else (proj_dir, comp_dir)
            print(f"@@ACTIVE_SLUG|{first_dir.name}", flush=True)
            print(f"@@STEP|5|35|[1/2] Uploading 16:9 Full Video ({first_dir.name}) as '{args.privacy}'...|Up Next: Uploading 9:16 Companion Short", flush=True)
            r1 = stage_upload_youtube(first_dir, privacy=args.privacy)
            print(f"@@ACTIVE_SLUG|{second_dir.name}", flush=True)
            print(f"@@STEP|5|75|[2/2] Uploading 9:16 Short ({second_dir.name}) as '{args.privacy}'...|Up Next: Both YouTube Studio links ready", flush=True)
            r2 = stage_upload_youtube(second_dir, privacy=args.privacy)
            print(f"@@ACTIVE_SLUG|{first_dir.name}", flush=True)
            print(
                f"@@DONE|100|Both videos uploaded as '{args.privacy}'! Full: {r1.get('studio_url')} • Short: {r2.get('studio_url')}",
                flush=True,
            )
            return 0
        res = stage_upload_youtube(proj_dir, privacy=args.privacy)
        print(f"@@DONE|100|Uploaded to YouTube ({args.privacy})! Edit in Studio: {res.get('studio_url')}", flush=True)
        return 0

    raise ValueError(f"Unknown worker action: {action}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Mission Control Subprocess Worker")
    parser.add_argument("--action", required=True)
    parser.add_argument("--project-slug", default="")
    parser.add_argument("--companion-slug", default="")
    parser.add_argument("--topic", default="")
    parser.add_argument("--series-tag", default="DOCUMENTARY FEATURE")
    parser.add_argument("--pause-for-review", action="store_true")
    parser.add_argument("--photo-key", default="")
    parser.add_argument("--photo-query", default="")
    parser.add_argument("--privacy", default="private")
    parser.add_argument("--force-rebuild", action="store_true")
    args = parser.parse_args()

    try:
        return run_worker(args)
    except Exception as exc:
        err_type = type(exc).__name__
        clean_msg = str(exc).replace("\n", " ")[:240]
        print(f"@@ERROR|{err_type}|{clean_msg}", flush=True)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
