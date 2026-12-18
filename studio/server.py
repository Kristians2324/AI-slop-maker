"""
Mission Control HTTP & REST Server (`studio/server.py`).

Serves `studio/static/` (`index.html`, `styles.css`, `app.js`) and exposes endpoints for:
  • Real-time Agent <-> Browser Telemetry (`/api/status`, `/api/agent/push`)
  • Dual-Format (`16:9` + `9:16`) Project Inspection & Editing (`/api/projects/...`)
  • Interactive 5-Archive Visual Asset Browser & Local Photo Upload (`/api/archives/search`, `/api/projects/{slug}/photos/...`)
  • Zero-Token Local GPU Rendering & `<0.3s` Emergency Cancel (`/api/jobs/...`)
  • Local YouTube OAuth Status & 1-Click Private Upload (`/api/youtube/...`)
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, Optional

from aiohttp import web
from PIL import Image
import requests

from pipeline.assets.multi_source_fetcher import (
    download_candidate_to_png,
    search_archives,
)
from pipeline.config import ASSETS_DIR, CREDENTIALS_DIR, PROJECTS_DIR, WORKSPACE_DIR
from pipeline.distribution.youtube_uploader import check_youtube_auth_health
from pipeline.qa.system_doctor import clean_workspace_temp_caches, run_system_doctor
from pipeline.scripting.script_generator import (
    build_youtube_chapters_and_credits,
    derive_companion_short_from_longform,
)
from run_pipeline import is_master_output_up_to_date
from studio.supervisor import SUPERVISOR
from studio.worker import SETTINGS_PATH, load_settings

STATIC_DIR = Path(__file__).resolve().parent / "static"
SECRET_MASK = "********"


def public_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    public = dict(settings)
    for key in ("gemini_api_key", "openai_api_key"):
        public[key] = SECRET_MASK if str(settings.get(key, "")).strip() else ""
    return public


def save_settings(new_data: Dict[str, Any]) -> Dict[str, Any]:
    merged = load_settings()
    for k in ("llm_provider", "gemini_model", "openai_base_url", "openai_model"):
        if k in new_data:
            merged[k] = str(new_data[k]).strip()
    for k in ("gemini_api_key", "openai_api_key"):
        if k in new_data:
            value = str(new_data[k]).strip()
            if value != SECRET_MASK:
                merged[k] = value
    if "pause_between_stages" in new_data:
        merged["pause_between_stages"] = bool(new_data["pause_between_stages"])
    for k in ("visual_image_motion", "visual_callouts", "visual_charts"):
        if k in new_data:
            merged[k] = str(new_data[k]).strip()
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged


def inspect_project(project_dir: Path) -> Optional[Dict[str, Any]]:
    spec_path = project_dir / "project.json"
    if not spec_path.exists():
        return None
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except Exception:
        return None

    slug = project_dir.name
    aspect = spec.get("aspect", "9:16")
    out_dir = project_dir / "output"
    arch_dir = project_dir / "archival"
    renders_dir = project_dir / "renders"
    audio_dir = project_dir / "audio"

    master_16x9 = out_dir / "final_video_16x9.mp4"
    master_short = out_dir / "final_short.mp4"
    final_video_rel = None
    if aspect == "16:9" and master_16x9.exists():
        final_video_rel = f"/projects/{slug}/output/final_video_16x9.mp4?t={int(master_16x9.stat().st_mtime)}"
    elif master_short.exists():
        final_video_rel = f"/projects/{slug}/output/final_short.mp4?t={int(master_short.stat().st_mtime)}"

    thumb_p = out_dir / "thumbnail.png"
    qa_sheet_p = out_dir / "qa_contact_sheet.jpg"
    qa_rep_p = out_dir / "qa_report.json"
    yt_rec_p = out_dir / "youtube_upload_receipt.json"
    voice_p = audio_dir / "voiceover.wav"

    qa_report = None
    if qa_rep_p.exists():
        try:
            qa_report = json.loads(qa_rep_p.read_text(encoding="utf-8"))
        except Exception:
            pass

    yt_receipt = None
    if yt_rec_p.exists():
        try:
            yt_receipt = json.loads(yt_rec_p.read_text(encoding="utf-8"))
        except Exception:
            pass

    credits_map = {}
    cred_p = arch_dir / "credits.json"
    if cred_p.exists():
        try:
            credits_map = json.loads(cred_p.read_text(encoding="utf-8"))
        except Exception:
            pass

    photos_status = []
    for key, query in (spec.get("archival_queries") or {}).items():
        img_file = arch_dir / f"{key}.png"
        photos_status.append(
            {
                "key": key,
                "query": query,
                "exists": img_file.exists(),
                "url": f"/projects/{slug}/archival/{key}.png?t={int(img_file.stat().st_mtime)}" if img_file.exists() else None,
                "credit": credits_map.get(key),
            }
        )

    beats_out = []
    for idx, b in enumerate(spec.get("beats", [])):
        bid = int(b.get("id", idx))
        clip_p = renders_dir / f"beat_{bid:02d}.mp4"
        b_copy = dict(b)
        b_copy["clip_ready"] = clip_p.exists()
        b_copy["clip_url"] = f"/projects/{slug}/renders/beat_{bid:02d}.mp4?t={int(clip_p.stat().st_mtime)}" if clip_p.exists() else None
        beats_out.append(b_copy)

    companion_slug = spec.get("companion_slug", "")
    companion_exists = bool(companion_slug and (PROJECTS_DIR / companion_slug / "project.json").exists())
    companion_has_video = False
    if companion_exists:
        c_out = PROJECTS_DIR / companion_slug / "output"
        companion_has_video = (c_out / "final_video_16x9.mp4").exists() or (c_out / "final_short.mp4").exists()

    needs_rebuild = bool(final_video_rel) and not is_master_output_up_to_date(project_dir)
    era_blob = f"{spec.get('title', '')} {spec.get('description', '')}".lower()
    era_style = str(spec.get("era_style", "")).strip().lower()
    if not era_style:
        if any(k in era_blob for k in ("vasa", "1628", "seventeenth", "17th century", "age of sail")):
            era_style = "seventeenth-century"
        elif any(k in era_blob for k in ("1978", "1970s", "citicorp")):
            era_style = "late-modern-1970s"
        elif any(k in era_blob for k in ("1999", "1990", "hubble", "mars climate", "nasa")):
            era_style = "late-modern-1990s"
        elif any(k in era_blob for k in ("apollo", "moon", "spaceflight", "orbital", "rocket")):
            era_style = "space-age"
        else:
            era_style = "contemporary"

    return {
        "slug": slug,
        "pair_id": spec.get("pair_id", ""),
        "companion_slug": companion_slug if companion_exists else "",
        "companion_has_video": companion_has_video,
        "needs_rebuild": needs_rebuild,
        "title": spec.get("title", slug),
        "aspect": aspect,
        "style": spec.get("style", "vox_archival"),
        "era_style": era_style,
        "series_tag": spec.get("series_tag", ""),
        "description": spec.get("description", ""),
        "youtube_ready_description": build_youtube_chapters_and_credits(project_dir, spec),
        "tags": spec.get("tags", []),
        "thumbnail_photo": spec.get("thumbnail_photo", ""),
        "thumbnail_top": spec.get("thumbnail_top", ""),
        "thumbnail_accent": spec.get("thumbnail_accent", ""),
        "total_duration_sec": spec.get("total_duration_sec"),
        "beats_count": len(beats_out),
        "rendered_beats_count": sum(1 for b in beats_out if b["clip_ready"]),
        "beats": beats_out,
        "photos": photos_status,
        "voiceover_url": f"/projects/{slug}/audio/voiceover.wav?t={int(voice_p.stat().st_mtime)}" if voice_p.exists() else None,
        "final_video_url": final_video_rel,
        "thumbnail_url": f"/projects/{slug}/output/thumbnail.png?t={int(thumb_p.stat().st_mtime)}" if thumb_p.exists() else None,
        "qa_sheet_url": f"/projects/{slug}/output/qa_contact_sheet.jpg?t={int(qa_sheet_p.stat().st_mtime)}" if qa_sheet_p.exists() else None,
        "qa_report": qa_report,
        "youtube_receipt": yt_receipt,
    }


routes = web.RouteTableDef()


@routes.get("/")
async def index_page(_req: web.Request) -> web.FileResponse:
    return web.FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@routes.get("/api/status")
async def api_status(_req: web.Request) -> web.Response:
    return web.json_response(SUPERVISOR.to_dict())


@routes.post("/api/agent/push")
async def api_agent_push(req: web.Request) -> web.Response:
    body = await req.json()
    state = SUPERVISOR.apply_agent_push(body)
    return web.json_response(state)


@routes.post("/api/error/dismiss")
async def api_dismiss_error(_req: web.Request) -> web.Response:
    SUPERVISOR.dismiss_error()
    return web.json_response({"ok": True})


@routes.post("/api/logs/clear")
async def api_clear_logs(_req: web.Request) -> web.Response:
    SUPERVISOR.clear_logs()
    return web.json_response({"ok": True})


@routes.get("/api/settings")
async def api_get_settings(_req: web.Request) -> web.Response:
    return web.json_response(public_settings(load_settings()))


@routes.post("/api/settings")
async def api_save_settings(req: web.Request) -> web.Response:
    body = await req.json()
    saved = save_settings(body)
    return web.json_response({"ok": True, "settings": public_settings(saved)})


def _extract_ai_json(raw_text: str) -> Dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The AI returned no JSON object.")
    return json.loads(cleaned[start:end + 1])


def _set_json_path(target: Dict[str, Any], field: Any, value: Any) -> bool:
    if not isinstance(field, str) or not field or field.startswith(".") or field.endswith("."):
        return False
    parts = field.split(".")
    if any(not part or part in ("__", "id") for part in parts):
        return False
    current = target
    for part in parts[:-1]:
        if not isinstance(current, dict):
            return False
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    current[parts[-1]] = value
    return True


def _call_copilot(settings: Dict[str, Any], system_prompt: str, user_prompt: str) -> Dict[str, Any]:
    provider = settings.get("llm_provider", "wikipedia_offline")
    if provider == "gemini_free":
        api_key = str(settings.get("gemini_api_key", "")).strip()
        if not api_key:
            raise ValueError("Add a Gemini API key in Settings before using AI Copilot.")
        model = str(settings.get("gemini_model", "")).strip() or "gemini-1.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.35, "responseMimeType": "application/json"},
        }
        resp = requests.post(url, json=payload, timeout=120)
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:400]}")
        body = resp.json()
        candidates = body.get("candidates", [])
        if not candidates:
            raise RuntimeError(f"Gemini returned no response: {json.dumps(body)[:350]}")
        text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
        return _extract_ai_json(text)
    if provider == "openai_compat":
        base_url = str(settings.get("openai_base_url", "http://127.0.0.1:11434/v1")).rstrip("/")
        endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        api_key = str(settings.get("openai_api_key", "")).strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": str(settings.get("openai_model", "")).strip() or "qwen2.5:14b",
            "temperature": 0.35,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = requests.post(endpoint, headers=headers, json=payload, timeout=240)
        if resp.status_code >= 400:
            raise RuntimeError(f"OpenAI-compatible API error ({resp.status_code}): {resp.text[:400]}")
        text = resp.json()["choices"][0]["message"]["content"]
        return _extract_ai_json(text)
    raise ValueError("AI Copilot needs Gemini or an OpenAI-compatible provider. Choose one in Settings.")


@routes.get("/api/projects/{slug}/copilot/history")
async def api_copilot_history(req: web.Request) -> web.Response:
    proj_dir = PROJECTS_DIR / req.match_info["slug"]
    history_path = proj_dir / ".ai_chat.json"
    history = []
    if history_path.exists():
        try:
            history = json.loads(history_path.read_text(encoding="utf-8"))
        except Exception:
            history = []
    return web.json_response({"messages": history[-40:]})


@routes.post("/api/projects/{slug}/copilot/chat")
async def api_copilot_chat(req: web.Request) -> web.Response:
    slug = req.match_info["slug"]
    proj_dir = PROJECTS_DIR / slug
    sp = proj_dir / "project.json"
    if not sp.exists():
        return web.json_response({"error": "Project not found"}, status=404)
    body = await req.json()
    message = str(body.get("message", "")).strip()
    if not message:
        return web.json_response({"error": "Enter a message."}, status=400)

    spec = json.loads(sp.read_text(encoding="utf-8"))
    beats = spec.get("beats", [])
    requested_target = body.get("target_scene")
    if requested_target is not None:
        try:
            requested_target = int(requested_target)
        except (TypeError, ValueError):
            requested_target = None
    if requested_target is not None and not (0 <= requested_target < len(beats)):
        requested_target = None
    if requested_target is None:
        import re
        target_match = re.search(r"\bscene\s+#?\s*(\d+)\b", message, re.I)
        if target_match:
            candidate = int(target_match.group(1)) - 1
            if 0 <= candidate < len(beats):
                requested_target = candidate

    history_path = proj_dir / ".ai_chat.json"
    recent_history = []
    if history_path.exists():
        try:
            recent_history = json.loads(history_path.read_text(encoding="utf-8"))[-12:]
        except Exception:
            recent_history = []
    project_context = {k: v for k, v in spec.items() if k != "beats"}
    beats_context = [dict(beat) for beat in spec.get("beats", [])]
    scene_mode_instruction = ""
    if requested_target is not None:
        scene_mode_instruction = (
            f" SCENE EDIT MODE IS ACTIVE for scene {requested_target + 1} (zero-based index {requested_target}). "
            "Every scene edit in this request must use set_scene with exactly that index. "
            "Interpret the request directly; do not merely discuss options or ask for clarification unless essential."
        )
    system_prompt = (
        "You edit an existing video project. Return ONLY one JSON object. "
        "Schema: {\"reply\":\"brief user-facing summary\",\"changes\":[...]}. "
        "The latest user request is an imperative instruction. Follow it rather than answering with advice. "
        "If it can be satisfied by editing fields in the supplied project or scene, emit the corresponding changes instead of a no-op. "
        "For an underspecified creative request, make a reasonable direct edit and describe what you changed. "
        "Allowed operations: set_project (field and value), set_scene (index, field, and value), "
        "add_scene (scene object), delete_scene (index), and move_scene (from and to). "
        "Fields may be any editable project or scene JSON field; use dotted paths for nested fields (for example gag.sfx). "
        "Do not edit identity/structural fields slug, pair_id, companion_slug, beats, or scene id. "
        "Set_project may edit metadata and production settings, including voice_profile, bgm_mood, aspect, tags, thumbnails, durations, archival_queries, and highlight_keywords. "
        "Set_scene may edit all editable scene fields, including scene_type, narration, timing, camera, photo, badge, captions, charts, gauges, gag, and visual styles. "
        "Use valid chart styles vertical_columns/donut_versus/trend_line/horizontal_bars and gauge styles radial_dial/horizontal_meter/vertical_scale. "
        "Preserve factual accuracy and valid JSON types. Do not claim an edit unless it is in changes."
        + scene_mode_instruction
    )
    user_prompt = json.dumps({
        "request": message,
        "target_scene": requested_target,
        "recent_conversation": recent_history,
        "project": project_context,
        "beats": beats_context,
    }, ensure_ascii=False)

    try:
        result = await asyncio.get_running_loop().run_in_executor(
            None, _call_copilot, load_settings(), system_prompt, user_prompt
        )
    except Exception as exc:
        return web.json_response({"error": str(exc)}, status=400)

    applied = []
    protected_project_fields = {"slug", "pair_id", "companion_slug", "beats"}
    for change in result.get("changes", []) if isinstance(result.get("changes", []), list) else []:
        if not isinstance(change, dict):
            continue
        operation = change.get("operation")
        if operation == "set_project":
            if requested_target is not None:
                continue
            field = change.get("field")
            root = str(field).split(".", 1)[0] if isinstance(field, str) else ""
            if root in protected_project_fields:
                continue
            if _set_json_path(spec, field, change.get("value")):
                applied.append(f"{field} updated")
        elif operation == "set_scene":
            try:
                index = int(change.get("index"))
            except (TypeError, ValueError):
                continue
            if requested_target is not None:
                index = requested_target
            field = change.get("field")
            if isinstance(field, str) and field.split(".", 1)[0] == "id":
                continue
            beats = spec.get("beats", [])
            if 0 <= index < len(beats) and _set_json_path(beats[index], field, change.get("value")):
                applied.append(f"scene {index + 1} {field} updated")
        elif operation == "add_scene" and isinstance(change.get("scene"), dict):
            scene = dict(change["scene"])
            scene.pop("id", None)
            beats = spec.setdefault("beats", [])
            scene["id"] = len(beats)
            beats.append(scene)
            applied.append(f"scene {len(beats)} added")
        elif operation == "delete_scene":
            try:
                index = int(change.get("index"))
            except (TypeError, ValueError):
                continue
            beats = spec.get("beats", [])
            if 0 <= index < len(beats):
                beats.pop(index)
                for i, beat in enumerate(beats):
                    beat["id"] = i
                applied.append(f"scene {index + 1} deleted")
        elif operation == "move_scene":
            try:
                source = int(change.get("from"))
                target = int(change.get("to"))
            except (TypeError, ValueError):
                continue
            beats = spec.get("beats", [])
            if 0 <= source < len(beats) and 0 <= target < len(beats):
                beat = beats.pop(source)
                beats.insert(target, beat)
                for i, item in enumerate(beats):
                    item["id"] = i
                applied.append(f"scene moved from {source + 1} to {target + 1}")

    if applied:
        sp.write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
        out_dir = proj_dir / "output"
        if out_dir.exists():
            (out_dir / "master_checkpoint.json").write_text(json.dumps({"sig": "dirty_after_ai_edit"}), encoding="utf-8")

    reply = str(result.get("reply", "")).strip() or ("Applied requested changes." if applied else "No changes were applied.")
    history_path = proj_dir / ".ai_chat.json"
    history = []
    if history_path.exists():
        try:
            history = json.loads(history_path.read_text(encoding="utf-8"))
        except Exception:
            history = []
    history.extend([
        {"role": "user", "content": message},
        {"role": "assistant", "content": reply, "applied": applied},
    ])
    history_path.write_text(json.dumps(history[-40:], indent=2, ensure_ascii=False), encoding="utf-8")
    return web.json_response({"reply": reply, "applied": applied, "project": inspect_project(proj_dir)})


@routes.get("/api/sfx")
async def api_list_sfx(_req: web.Request) -> web.Response:
    sfx_dir = ASSETS_DIR / "sfx_library"
    items = []
    if sfx_dir.exists():
        for p in sorted(sfx_dir.glob("*.wav")):
            items.append({"name": p.stem, "url": f"/assets/sfx_library/{p.name}"})
    return web.json_response({"sfx": items})


@routes.get("/api/youtube/status")
async def api_youtube_status(_req: web.Request) -> web.Response:
    loop = asyncio.get_running_loop()
    health = await loop.run_in_executor(None, check_youtube_auth_health)
    return web.json_response(health)


@routes.post("/api/youtube/open_guide")
async def api_youtube_open_guide(_req: web.Request) -> web.Response:
    CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
    guide = WORKSPACE_DIR / "YOUTUBE_SETUP_GUIDE.md"
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", str(CREDENTIALS_DIR.resolve())])
        if guide.exists():
            os.startfile(str(guide.resolve()))  # type: ignore[attr-defined]
    return web.json_response({"ok": True})


@routes.get("/api/doctor")
async def api_system_doctor(_req: web.Request) -> web.Response:
    loop = asyncio.get_running_loop()
    report = await loop.run_in_executor(None, run_system_doctor)
    return web.json_response(report)


@routes.post("/api/cleanup_temp")
async def api_cleanup_temp(_req: web.Request) -> web.Response:
    if SUPERVISOR.is_busy():
        return web.json_response({"error": "Wait until the current build finishes before cleaning temp files."}, status=409)
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, clean_workspace_temp_caches)
    return web.json_response({"ok": True, **result})


@routes.post("/api/youtube/auth")
async def api_youtube_auth(_req: web.Request) -> web.Response:
    if not (CREDENTIALS_DIR / "client_secrets.json").exists():
        return web.json_response(
            {"error": "Missing credentials/client_secrets.json. Follow the step-by-step YouTube OAuth guide first."},
            status=400,
        )
    subprocess.Popen([sys.executable, str(WORKSPACE_DIR / "run_pipeline.py"), "--auth-youtube"], cwd=str(WORKSPACE_DIR))
    return web.json_response({"ok": True, "message": "Opened Google sign-in in your browser."})


@routes.get("/api/projects")
async def api_list_projects(_req: web.Request) -> web.Response:
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for d in sorted(PROJECTS_DIR.iterdir(), reverse=True):
        if not d.is_dir():
            continue
        sp = d / "project.json"
        if not sp.exists():
            continue
        try:
            raw = json.loads(sp.read_text(encoding="utf-8"))
            has_vid = (d / "output" / "final_short.mp4").exists() or (d / "output" / "final_video_16x9.mp4").exists()
            items.append(
                {
                    "slug": d.name,
                    "pair_id": raw.get("pair_id", ""),
                    "companion_slug": raw.get("companion_slug", ""),
                    "title": raw.get("title", d.name),
                    "aspect": raw.get("aspect", "9:16"),
                    "duration_sec": raw.get("total_duration_sec"),
                    "beats_count": len(raw.get("beats", [])),
                    "has_video": has_vid,
                }
            )
        except Exception:
            continue
    return web.json_response({"projects": items})


@routes.get("/api/projects/{slug}")
async def api_get_project(req: web.Request) -> web.Response:
    slug = req.match_info["slug"]
    info = inspect_project(PROJECTS_DIR / slug)
    if not info:
        return web.json_response({"error": "Project not found"}, status=404)
    return web.json_response(info)


@routes.post("/api/projects/{slug}/save")
async def api_save_project(req: web.Request) -> web.Response:
    slug = req.match_info["slug"]
    proj_dir = PROJECTS_DIR / slug
    sp = proj_dir / "project.json"
    if not sp.exists():
        return web.json_response({"error": "Project not found"}, status=404)

    body = await req.json()
    spec = json.loads(sp.read_text(encoding="utf-8"))

    for field in ("title", "description", "series_tag", "aspect", "thumbnail_photo", "thumbnail_top", "thumbnail_accent"):
        if field in body:
            spec[field] = body[field]

    if "beats" in body and isinstance(body["beats"], list):
        existing_by_id = {int(b.get("id", i)): b for i, b in enumerate(spec.get("beats", []))}
        updated_beats = []
        for idx, incoming in enumerate(body["beats"]):
            bid = int(incoming.get("id", idx))
            merged = dict(existing_by_id.get(bid, {}))
            for k in ("badge", "scene_type", "photo", "narration", "photo_caption", "doc_quote", "chart_title"):
                if k in incoming and incoming[k] is not None:
                    merged[k] = incoming[k]
            merged["id"] = idx
            updated_beats.append(merged)
        spec["beats"] = updated_beats

    sp.write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
    # Ensure master_checkpoint marks dirty if a rendered video already existed before this edit
    if (proj_dir / "output").exists():
        (proj_dir / "output" / "master_checkpoint.json").write_text(json.dumps({"sig": "dirty_after_edit"}), encoding="utf-8")
    return web.json_response({"ok": True, "project": inspect_project(proj_dir)})


# ---------------------------------------------------------------------------
# 5-ARCHIVE VISUAL SEARCH & 1-CLICK PHOTO SWAP / LOCAL UPLOAD
# ---------------------------------------------------------------------------

@routes.get("/api/archives/search")
async def api_search_archives(req: web.Request) -> web.Response:
    query = req.query.get("q", "").strip()
    source = req.query.get("source", "all").strip()
    if not query:
        return web.json_response({"results": []})
    loop = asyncio.get_running_loop()
    results = await loop.run_in_executor(None, lambda: search_archives(query, source=source, limit_per_source=4))
    return web.json_response({"query": query, "source": source, "results": results})


def _sync_photo_to_companion(proj_dir: Path, key: str, dest_png: Path, credit_meta: dict) -> None:
    try:
        spec = json.loads((proj_dir / "project.json").read_text(encoding="utf-8"))
        comp_slug = spec.get("companion_slug", "")
        if not comp_slug:
            return
        comp_dir = PROJECTS_DIR / comp_slug
        comp_spec_p = comp_dir / "project.json"
        if not comp_spec_p.exists():
            return
        comp_spec = json.loads(comp_spec_p.read_text(encoding="utf-8"))
        if key in (comp_spec.get("archival_queries") or {}):
            comp_arch = comp_dir / "archival"
            comp_arch.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest_png, comp_arch / f"{key}.png")
            c_cred_p = comp_arch / "credits.json"
            c_creds = json.loads(c_cred_p.read_text(encoding="utf-8")) if c_cred_p.exists() else {}
            c_creds[key] = credit_meta
            c_cred_p.write_text(json.dumps(c_creds, indent=2, ensure_ascii=False), encoding="utf-8")
            if (comp_dir / "output").exists():
                (comp_dir / "output" / "master_checkpoint.json").write_text(json.dumps({"sig": "dirty_after_photo_swap"}), encoding="utf-8")
    except Exception:
        pass


@routes.post("/api/projects/{slug}/photos/{key}/select")
async def api_select_archive_photo(req: web.Request) -> web.Response:
    slug = req.match_info["slug"]
    key = req.match_info["key"]
    proj_dir = PROJECTS_DIR / slug
    if not (proj_dir / "project.json").exists():
        return web.json_response({"error": "Project not found"}, status=404)

    candidate = await req.json()
    dest_png = proj_dir / "archival" / f"{key}.png"
    loop = asyncio.get_running_loop()
    try:
        meta = await loop.run_in_executor(None, lambda: download_candidate_to_png(candidate, dest_png))
    except Exception as exc:
        return web.json_response({"error": f"Failed to download selected image: {exc}"}, status=400)

    cred_p = proj_dir / "archival" / "credits.json"
    creds = json.loads(cred_p.read_text(encoding="utf-8")) if cred_p.exists() else {}
    creds[key] = meta
    cred_p.write_text(json.dumps(creds, indent=2, ensure_ascii=False), encoding="utf-8")
    if (proj_dir / "output").exists():
        (proj_dir / "output" / "master_checkpoint.json").write_text(json.dumps({"sig": "dirty_after_photo_swap"}), encoding="utf-8")
    _sync_photo_to_companion(proj_dir, key, dest_png, meta)

    SUPERVISOR.add_log(f"[Archival] Updated '{key}.png' from {meta['archive_label']} ({meta['license']})", level="ASSET")
    return web.json_response({"ok": True, "credit": meta, "project": inspect_project(proj_dir)})


@routes.post("/api/projects/{slug}/photos/{key}/upload")
async def api_upload_local_photo(req: web.Request) -> web.Response:
    slug = req.match_info["slug"]
    key = req.match_info["key"]
    proj_dir = PROJECTS_DIR / slug
    if not (proj_dir / "project.json").exists():
        return web.json_response({"error": "Project not found"}, status=404)

    reader = await req.multipart()
    part = await reader.next()
    if part is None:
        return web.json_response({"error": "No image file uploaded"}, status=400)
    raw_bytes = await part.read(decode=False)

    try:
        pil_img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        if max(pil_img.width, pil_img.height) > 1920:
            pil_img.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
        dest_png = proj_dir / "archival" / f"{key}.png"
        dest_png.parent.mkdir(parents=True, exist_ok=True)
        pil_img.save(dest_png, "PNG")
    except Exception as exc:
        return web.json_response({"error": f"Invalid image file: {exc}"}, status=400)

    meta = {
        "archive": "local_upload",
        "archive_label": "User Local Upload",
        "file_title": part.filename or f"{key}.png",
        "license": "User Provided Asset",
        "artist": "Creator Upload",
        "source_url": "local",
        "local_path": str(dest_png),
    }
    cred_p = proj_dir / "archival" / "credits.json"
    creds = json.loads(cred_p.read_text(encoding="utf-8")) if cred_p.exists() else {}
    creds[key] = meta
    cred_p.write_text(json.dumps(creds, indent=2, ensure_ascii=False), encoding="utf-8")
    if (proj_dir / "output").exists():
        (proj_dir / "output" / "master_checkpoint.json").write_text(json.dumps({"sig": "dirty_after_photo_swap"}), encoding="utf-8")
    _sync_photo_to_companion(proj_dir, key, dest_png, meta)

    SUPERVISOR.add_log(f"[Archival] Uploaded custom image '{meta['file_title']}' for '{key}'", level="ASSET")
    return web.json_response({"ok": True, "project": inspect_project(proj_dir)})


# ---------------------------------------------------------------------------
# WORKER JOB LAUNCH, CANCEL & HELPER ROUTES
# ---------------------------------------------------------------------------

@routes.post("/api/jobs/run_stage")
async def api_run_stage(req: web.Request) -> web.Response:
    body = await req.json()
    slug = str(body.get("slug", "")).strip()
    action = str(body.get("action", "render_full")).strip()
    if not slug or not (PROJECTS_DIR / slug).exists():
        return web.json_response({"error": "Valid project slug required."}, status=400)

    cli = ["--action", action, "--project-slug", slug]
    if body.get("companion_slug"):
        cli.extend(["--companion-slug", str(body["companion_slug"])])
    if body.get("photo_key"):
        cli.extend(["--photo-key", str(body["photo_key"]), "--photo-query", str(body.get("photo_query", ""))])
    if body.get("privacy"):
        cli.extend(["--privacy", str(body["privacy"])])
    if body.get("force_rebuild"):
        cli.append("--force-rebuild")

    try:
        await SUPERVISOR.start_worker(cli, initial_slug=slug, action_meta=body)
    except RuntimeError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    return web.json_response({"ok": True})


@routes.post("/api/jobs/create_standalone")
async def api_create_standalone(req: web.Request) -> web.Response:
    body = await req.json()
    topic = str(body.get("topic", "")).strip()
    if not topic:
        return web.json_response({"error": "Enter a topic first."}, status=400)

    cli = [
        "--action", "new_dual_topic",
        "--topic", topic,
        "--series-tag", str(body.get("series_tag", "DOCUMENTARY FEATURE")),
    ]
    if body.get("pause_for_review", True):
        cli.append("--pause-for-review")

    try:
        await SUPERVISOR.start_worker(cli, action_meta=body)
    except RuntimeError as exc:
        return web.json_response({"error": str(exc)}, status=409)
    return web.json_response({"ok": True})


@routes.post("/api/jobs/cancel")
async def api_cancel_job(_req: web.Request) -> web.Response:
    st = SUPERVISOR.cancel_now()
    return web.json_response({"ok": True, "status": st})


@routes.post("/api/projects/{slug}/derive_short")
async def api_derive_short(req: web.Request) -> web.Response:
    slug = req.match_info["slug"]
    src_dir = PROJECTS_DIR / slug
    if not (src_dir / "project.json").exists():
        return web.json_response({"error": "Source project not found"}, status=404)
    new_dir, short_spec = derive_companion_short_from_longform(PROJECTS_DIR, src_dir)
    src_spec = json.loads((src_dir / "project.json").read_text(encoding="utf-8"))
    pair_id = src_spec.get("pair_id") or f"pair_{slug}"
    src_spec["pair_id"] = pair_id
    src_spec["companion_slug"] = new_dir.name
    short_spec["pair_id"] = pair_id
    short_spec["companion_slug"] = slug
    (src_dir / "project.json").write_text(json.dumps(src_spec, indent=2, ensure_ascii=False), encoding="utf-8")
    (new_dir / "project.json").write_text(json.dumps(short_spec, indent=2, ensure_ascii=False), encoding="utf-8")
    SUPERVISOR.active_slug = new_dir.name
    return web.json_response({"ok": True, "new_slug": new_dir.name})


def _rmtree_windows_safe(target_dir: Path) -> int:
    """Delete a project directory reliably on Windows even if read-only bits or brief WebView media handles exist."""
    freed = 0
    if not target_dir.exists():
        return 0
    for f in target_dir.rglob("*"):
        if f.is_file():
            try:
                freed += f.stat().st_size
            except OSError:
                pass

    def _on_rm_error(func, path, _exc_info):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass

    for attempt in range(4):
        shutil.rmtree(target_dir, onerror=_on_rm_error)
        if not target_dir.exists():
            break
        time.sleep(0.18 * (attempt + 1))

    if target_dir.exists():
        raise PermissionError(f"Windows is still holding a file lock inside {target_dir.name}. Pause video playback and try again.")
    return freed


def _prune_deleted_from_channel_memory(deleted_tokens: set[str]) -> None:
    """Remove deleted episode ledger rows from local CHANNEL_MEMORY.md (if present) so rejected episodes aren't locked out."""
    mem_path = WORKSPACE_DIR / "CHANNEL_MEMORY.md"
    if not mem_path.exists():
        return
    tokens = {t.strip() for t in deleted_tokens if t and len(t.strip()) > 3}
    if not tokens:
        return
    try:
        lines = mem_path.read_text(encoding="utf-8").splitlines()
        kept = []
        changed = False
        for line in lines:
            if line.lstrip().startswith("|") and any(tok in line for tok in tokens):
                changed = True
                continue
            kept.append(line)
        if changed:
            mem_path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    except Exception:
        pass


@routes.post("/api/projects/{slug}/delete")
async def api_delete_project(req: web.Request) -> web.Response:
    if SUPERVISOR.is_busy():
        return web.json_response(
            {"error": "Stop or wait for the current build to finish before deleting a project."},
            status=409,
        )

    slug = req.match_info["slug"].strip()
    proj_dir = (PROJECTS_DIR / slug).resolve()
    projects_root = PROJECTS_DIR.resolve()
    if proj_dir.parent != projects_root or not proj_dir.exists() or not proj_dir.is_dir():
        return web.json_response({"error": "Project not found."}, status=404)

    try:
        body = await req.json()
    except Exception:
        body = {}
    delete_pair = bool(body.get("delete_pair", True))

    targets = [proj_dir]
    tokens = {slug}
    sp = proj_dir / "project.json"
    if sp.exists():
        try:
            spec = json.loads(sp.read_text(encoding="utf-8"))
            if spec.get("pair_id"):
                tokens.add(str(spec["pair_id"]))
            comp_slug = str(spec.get("companion_slug") or "").strip()
            if delete_pair and comp_slug:
                comp_dir = (PROJECTS_DIR / comp_slug).resolve()
                if comp_dir.parent == projects_root and comp_dir.exists() and comp_dir.is_dir():
                    targets.append(comp_dir)
                    tokens.add(comp_slug)
        except Exception:
            pass

    loop = asyncio.get_running_loop()
    try:
        freed_bytes = 0
        deleted_slugs = []
        for tdir in targets:
            freed_bytes += await loop.run_in_executor(None, _rmtree_windows_safe, tdir)
            deleted_slugs.append(tdir.name)
        await loop.run_in_executor(None, _prune_deleted_from_channel_memory, tokens)
    except Exception as exc:
        return web.json_response({"error": str(exc)}, status=500)

    if SUPERVISOR.active_slug in deleted_slugs:
        SUPERVISOR.active_slug = ""
    if any(v in deleted_slugs for v in (SUPERVISOR.paired_slugs or {}).values()):
        SUPERVISOR.paired_slugs = {}
    if SUPERVISOR.state in ("waiting_approval", "completed"):
        SUPERVISOR.state = "idle"
    SUPERVISOR._persist()
    SUPERVISOR.add_log(
        f"[Deleted] Removed {', '.join(deleted_slugs)} ({round(freed_bytes / (1024 * 1024), 1)} MB freed)",
        level="WARN",
    )
    return web.json_response(
        {
            "ok": True,
            "deleted_slugs": deleted_slugs,
            "freed_mb": round(freed_bytes / (1024 * 1024), 1),
        }
    )


@routes.post("/api/projects/{slug}/open_folder")
async def api_open_folder(req: web.Request) -> web.Response:
    slug = req.match_info["slug"]
    target = PROJECTS_DIR / slug / "output"
    if not target.exists():
        target = PROJECTS_DIR / slug
    if target.exists() and os.name == "nt":
        subprocess.Popen(["explorer.exe", str(target.resolve())])
    return web.json_response({"ok": True})


def build_web_app() -> web.Application:
    app = web.Application(client_max_size=40 * 1024 * 1024)
    app.add_routes(routes)
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    app.router.add_static("/static/", path=str(STATIC_DIR), show_index=False)
    app.router.add_static("/projects/", path=str(PROJECTS_DIR), show_index=False)
    app.router.add_static("/assets/", path=str(ASSETS_DIR), show_index=False)
    return app
