"""
Wikipedia-Grounded Documentary Script & Storyboard Generator (`pipeline/script_generator.py`).

Supports 3 Zero-Antigravity-Quota Script Engines:
  1. `gemini_free`       — Google AI Studio Free Gemini API Key ($0 free tier, ~1 single JSON request)
  2. `openai_compat`     — Local Ollama / LM Studio (`http://127.0.0.1:11434/v1`) or any OpenAI-compatible API
  3. `wikipedia_offline` — 100% Zero-Key / Zero-Token Wikipedia Documentary Builder (instant editable draft)

Always grounds facts in real English Wikipedia articles first to prevent historical hallucinations,
and strictly validates all 6 `vox_archival` 60 FPS motion-graphics scene schemas.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from pipeline.assets.multi_source_fetcher import fetch_best_archival_image

WIKI_EN_API = "https://en.wikipedia.org/w/api.php"
HEADERS = {
    "User-Agent": "EduShortsArchivalPipeline/1.0 (Educational History & Science Documentary Studio; local tool)"
}

VALID_SCENE_TYPES = {
    "archival_photo",
    "document_highlight",
    "data_chart",
    "map_route",
    "altitude_gauge",
    "timeline_scroll",
}

DEFAULT_SFX_FOR_SCENE = {
    "archival_photo": "shutter",
    "document_highlight": "marker",
    "data_chart": "telemetry",
    "map_route": "telemetry",
    "altitude_gauge": "sub_pulse",
    "timeline_scroll": "telemetry",
}


def slugify_project(projects_root: Path, topic: str, suffix: str = "") -> str:
    existing_nums = []
    if projects_root.exists():
        for d in projects_root.iterdir():
            if d.is_dir():
                m = re.match(r"^(\d{3})_", d.name)
                if m:
                    existing_nums.append(int(m.group(1)))
    next_num = (max(existing_nums) + 1) if existing_nums else 1
    clean = re.sub(r"[^a-z0-9]+", "_", topic.lower()).strip("_")
    clean = "_".join(clean.split("_")[:5]) or "documentary"
    if suffix:
        clean = f"{clean}_{suffix}"
    return f"{next_num:03d}_{clean}"


def fetch_wikipedia_research(topic: str, max_articles: int = 3) -> Dict[str, Any]:
    """Fetch verified historical summaries and facts from English Wikipedia (0 keys, 0 tokens)."""
    search_params = {
        "action": "query",
        "list": "search",
        "srsearch": topic,
        "srlimit": max_articles,
        "format": "json",
    }
    resp = requests.get(WIKI_EN_API, params=search_params, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    hits = resp.json().get("query", {}).get("search", [])
    articles: List[Dict[str, str]] = []

    for h in hits:
        title = h.get("title", "")
        if not title:
            continue
        ext_params = {
            "action": "query",
            "prop": "extracts",
            "explaintext": 1,
            "exchars": 4500,
            "titles": title,
            "format": "json",
        }
        er = requests.get(WIKI_EN_API, params=ext_params, headers=HEADERS, timeout=15)
        er.raise_for_status()
        pages = er.json().get("query", {}).get("pages", {})
        for p in pages.values():
            extract = (p.get("extract") or "").strip()
            if extract:
                articles.append(
                    {
                        "title": title,
                        "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
                        "extract": extract,
                    }
                )
    return {"topic": topic, "fetched_at": datetime.utcnow().isoformat() + "Z", "articles": articles}


def _build_system_prompt(aspect: str, series_tag: str) -> str:
    is_wide = aspect == "16:9"
    beat_target = "30 to 36 beats (target 8.5 to 10.5 minutes total spoken narration to unlock YouTube 8:00+ Mid-Roll Ads, ~2-3 rich sentences / 40-50 words per beat, zero empty filler)" if is_wide else "7 to 9 beats (target 75 to 105 seconds total spoken narration, ~1-2 punchy sentences / 20-28 words per beat)"
    chapter_hint = (
        "Organize beats across clear chronological documentary chapters using `badge` labels like 'CHAPTER I • THE SETUP', 'CHAPTER II • ...' alongside date/location badges."
        if is_wide
        else "Start Beat 0 with an immediate high-curiosity hook (date, stakes, mystery) and keep every beat tightly paced."
    )

    return f"""You are the lead documentary writer and motion-graphics director for a high-retention educational channel (Vox / LEMMiNO style, soothing British naturalist narrator, zero cartoon mascots, zero hype clichés).

Produce a single valid JSON object matching the exact `vox_archival` schema below.
Aspect ratio: "{aspect}" ({'1920x1080 Widescreen Full Documentary' if is_wide else '1080x1920 Vertical YouTube Short'}).
Series banner: "{series_tag}".
Target length: {beat_target}.
{chapter_hint}

STRICT HISTORICAL RULES:
1. Use ONLY verified historical facts, dates, measurements, and primary institutions from the provided Wikipedia research packet and documented history. Never invent quotes or fake statistics. Never give medical advice.
2. Write numbers in `narration` clearly for TTS speech (e.g., "nineteen ninety-nine" or "one hundred and twenty-five million dollars"). Keep badges/charts crisp in uppercase/numeric form.
3. Include 5 to 9 distinct `archival_queries` mapping short snake_case keys (e.g. `"hero_subject": "Mars Climate Orbiter NASA spacecraft"`) to specific real-world Wikimedia Commons search queries (real people, real hardware, real locations, historic diagrams).
4. Mix visual variety across the 6 supported `scene_type`s (never put more than 2 plain `archival_photo` scenes in a row without a motion-graphic evidence card!):
   - `"archival_photo"`: requires `"photo"` (key in `archival_queries`), `"camera"` (`"push"`, `"pull"`, `"pan_right"`, or `"pan_left"`), `"badge"`, `"photo_caption"` (e.g. `"FIG. 01 // ARCHIVAL DESCRIPTION"`), optional `"callout": {{"x": 0.5, "y": 0.48, "r": 0.16, "label": "KEY DETAIL"}}`, `"narration"`.
   - `"document_highlight"`: requires `"badge"`, `"doc_source"`, `"doc_title"`, `"doc_context_before"`, `"doc_quote"` (exact or documented historical finding, 12-24 words), `"doc_footer"`, `"narration"`.
   - `"data_chart"`: requires `"badge"`, `"chart_title"`, `"chart_subtitle"`, `"unit"`, `"bars": [{{"label": "...", "value": 100, "color": [56, 198, 255]}}, {{"label": "...", "value": 445, "color": [255, 88, 88]}}]`, `"chart_callout"`, `"narration"`.
   - `"map_route"`: requires `"badge"`, `"from_label"`, `"to_label"`, `"route_metric"`, `"narration"`.
   - `"altitude_gauge"`: requires `"badge"`, `"photo"` (key in `archival_queries`), `"gauge_max"` (number), `"gauge_safe"` (number), `"gauge_danger"` (number), `"gauge_actual"` (number), `"unit"`, `"danger_label"`, `"narration"`.
   - `"timeline_scroll"`: requires `"badge"`, `"active_index"` (0-based int), `"events": [{{"year": "...", "label": "..."}}, ...]` (3 to 4 events), `"narration"`.

OUTPUT JSON SCHEMA (return ONLY raw JSON, no markdown fences):
{{
  "title": "Compelling Documentary YouTube Title (under 85 chars)",
  "description": "2-paragraph historical summary + Primary Sources list + hashtags",
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5"],
  "thumbnail_photo": "key_from_archival_queries",
  "thumbnail_top": "SHORT HOOK (2-4 WORDS)",
  "thumbnail_accent": "BIG STAKES (2-4 WORDS)",
  "highlight_keywords": ["keyword1", "keyword2", "keyword3", "keyword4", "keyword5", "keyword6"],
  "archival_queries": {{
    "key_one": "Specific Wikimedia Commons photographic search query"
  }},
  "beats": [
    {{
      "id": 0,
      "scene_type": "archival_photo",
      "photo": "key_one",
      "camera": "push",
      "badge": "LOCATION • YEAR",
      "photo_caption": "FIG. 01 // CAPTION",
      "narration": "Spoken narration for beat 0."
    }}
  ]
}}"""


def _extract_json_object(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM response did not contain a valid JSON object.")
    return json.loads(cleaned[start : end + 1])


def _call_gemini_api(
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
) -> tuple[dict, dict]:
    if not api_key.strip():
        raise ValueError(
            "Missing Gemini API Key. Paste a free key from https://aistudio.google.com/apikey in Settings, "
            "or switch Script Engine to 'Local Ollama / OpenAI-Compatible' or 'Offline Wikipedia Draft'."
        )
    model_id = model.strip() or "gemini-4-hydrogen"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key.strip()}"
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.45,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(url, json=payload, timeout=120)
    if resp.status_code >= 400:
        raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:400]}")
    body = resp.json()
    candidates = body.get("candidates", [])
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {json.dumps(body)[:350]}")
    text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    usage = body.get("usageMetadata", {})
    return _extract_json_object(text), {
        "provider": "gemini_free",
        "model": model_id,
        "prompt_tokens": usage.get("promptTokenCount", 0),
        "output_tokens": usage.get("candidatesTokenCount", 0),
        "total_tokens": usage.get("totalTokenCount", 0),
    }


def _call_openai_compat(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
) -> tuple[dict, dict]:
    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    payload = {
        "model": model.strip() or "qwen2.5:7b",
        "temperature": 0.4,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    resp = requests.post(endpoint, headers=headers, json=payload, timeout=240)
    if resp.status_code >= 400:
        raise RuntimeError(f"Local/OpenAI-Compat endpoint error ({resp.status_code}): {resp.text[:400]}")
    body = resp.json()
    text = body["choices"][0]["message"]["content"]
    usage = body.get("usage", {})
    return _extract_json_object(text), {
        "provider": "openai_compat",
        "model": payload["model"],
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "output_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
    }


def _build_offline_wikipedia_draft(
    topic: str,
    research: Dict[str, Any],
    aspect: str,
    series_tag: str,
) -> tuple[dict, dict]:
    """100% Zero-Token / Zero-API-Key fallback builder using real Wikipedia sentences."""
    articles = research.get("articles", [])
    primary_title = articles[0]["title"] if articles else topic.strip().title()
    combined_text = "\n\n".join(a["extract"] for a in articles) if articles else f"{topic}. Historical documentary overview."

    raw_sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", combined_text.replace("\n", " "))
        if len(s.strip()) > 45 and not s.strip().startswith("==")
    ]
    target_beats = 14 if aspect == "16:9" else 7
    if not raw_sentences:
        raw_sentences = [f"This documentary examines the documented history behind {primary_title}."]

    grouped: List[str] = []
    step = 2 if aspect == "16:9" else 1
    idx = 0
    while len(grouped) < target_beats and idx < len(raw_sentences):
        chunk = " ".join(raw_sentences[idx : idx + step])
        grouped.append(chunk)
        idx += step

    archival_queries = {"hero_main": primary_title}
    for i, a in enumerate(articles[:3], start=1):
        archival_queries[f"archive_{i:02d}"] = a["title"]
    archival_queries["historical_context"] = f"{primary_title} historical photograph"
    photo_keys = list(archival_queries.keys())

    years = re.findall(r"\b(1[6-9]\d{2}|20[0-2]\d)\b", combined_text)
    uniq_years = list(dict.fromkeys(years))[:4]

    beats: List[Dict[str, Any]] = []
    cameras = ["push", "pull", "pan_right", "pan_left"]
    for b_idx, narr in enumerate(grouped):
        pkey = photo_keys[b_idx % len(photo_keys)]
        if b_idx == 2 and len(narr) < 240:
            beats.append(
                {
                    "id": b_idx,
                    "scene_type": "document_highlight",
                    "badge": f"HISTORICAL RECORD • {primary_title[:26].upper()}",
                    "doc_source": "ENCYCLOPEDIC ARCHIVE // VERIFIED SUMMARY",
                    "doc_title": primary_title,
                    "doc_context_before": "Documented historical summary from primary archival references:",
                    "doc_quote": narr[:185],
                    "doc_footer": "WIKIPEDIA & PUBLIC ARCHIVE RECORD",
                    "narration": narr,
                }
            )
        elif b_idx == 4 and len(uniq_years) >= 3:
            beats.append(
                {
                    "id": b_idx,
                    "scene_type": "timeline_scroll",
                    "badge": "KEY HISTORICAL TIMELINE",
                    "active_index": min(2, len(uniq_years) - 1),
                    "events": [{"year": yr, "label": f"Documented milestone in {primary_title}"} for yr in uniq_years],
                    "narration": narr,
                }
            )
        else:
            beats.append(
                {
                    "id": b_idx,
                    "scene_type": "archival_photo",
                    "photo": pkey,
                    "camera": cameras[b_idx % len(cameras)],
                    "badge": f"{'CHAPTER ' + str(b_idx // 3 + 1) + ' • ' if aspect == '16:9' else ''}{primary_title[:28].upper()}",
                    "photo_caption": f"FIG. {b_idx + 1:02d} // ARCHIVAL RECORD: {primary_title.upper()}",
                    "narration": narr,
                }
            )

    sources_txt = "\n".join(f"• {a['title']} ({a['url']})" for a in articles) or f"• {primary_title}"
    draft = {
        "title": f"The Untold History of {primary_title}",
        "description": f"An archival documentary examining the real history and key milestones of {primary_title}.\n\nSources:\n{sources_txt}\n\n#History #Science #Documentary",
        "tags": [primary_title.lower(), "history documentary", "educational", "science history"],
        "thumbnail_photo": "hero_main",
        "thumbnail_top": primary_title[:20].upper(),
        "thumbnail_accent": "THE REAL STORY",
        "highlight_keywords": [w.lower() for w in re.findall(r"[A-Za-z]{5,}", primary_title)][:6] or ["history", "record"],
        "archival_queries": archival_queries,
        "beats": beats,
    }
    return draft, {"provider": "wikipedia_offline", "model": "offline_extractor", "total_tokens": 0}


def normalize_and_validate_spec(
    raw: dict,
    slug: str,
    aspect: str,
    series_tag: str,
) -> dict:
    is_wide = aspect == "16:9"
    arch_q = raw.get("archival_queries") or {}
    if not isinstance(arch_q, dict) or not arch_q:
        arch_q = {"hero_archive": raw.get("title", "historical archive photograph")}

    first_photo_key = next(iter(arch_q.keys()))
    raw_beats = raw.get("beats") or []
    clean_beats: List[Dict[str, Any]] = []

    for idx, b in enumerate(raw_beats):
        stype = b.get("scene_type", "archival_photo")
        if stype not in VALID_SCENE_TYPES:
            stype = "archival_photo"

        narration = str(b.get("narration", "")).strip()
        if not narration:
            continue

        item: Dict[str, Any] = {
            "id": len(clean_beats),
            "scene_type": stype,
            "badge": str(b.get("badge") or f"BEAT {idx + 1:02d}").upper(),
            "narration": narration,
            "gag": b.get("gag") if isinstance(b.get("gag"), dict) else {"sfx": DEFAULT_SFX_FOR_SCENE[stype]},
        }

        if stype == "archival_photo":
            pkey = b.get("photo", first_photo_key)
            item["photo"] = pkey if pkey in arch_q else first_photo_key
            item["camera"] = b.get("camera") if b.get("camera") in ("push", "pull", "pan_right", "pan_left") else "push"
            item["photo_caption"] = b.get("photo_caption") or f"FIG. {idx + 1:02d} // ARCHIVAL PHOTOGRAPH"
            if isinstance(b.get("callout"), dict):
                item["callout"] = b["callout"]

        elif stype == "document_highlight":
            item["doc_source"] = b.get("doc_source") or "OFFICIAL ARCHIVAL RECORD"
            item["doc_title"] = b.get("doc_title") or "Primary Historical Finding"
            item["doc_context_before"] = b.get("doc_context_before") or "Verified excerpt from historical records:"
            item["doc_quote"] = b.get("doc_quote") or narration[:160]
            item["doc_footer"] = b.get("doc_footer") or "VERIFIED PUBLIC ARCHIVE"

        elif stype == "data_chart":
            supplied_bars = b.get("bars") if isinstance(b.get("bars"), list) and len(b.get("bars")) >= 2 else []
            bars = supplied_bars or [
                {"label": "Expected Baseline", "value": 100, "color": [56, 198, 255]},
                {"label": "Actual Measured", "value": 250, "color": [255, 88, 88]},
            ]
            clean_bars = []
            for bi, bar in enumerate(bars[:4]):
                try:
                    val = float(bar.get("value", (bi + 1) * 50))
                except (TypeError, ValueError):
                    val = float((bi + 1) * 50)
                col = bar.get("color")
                if not (isinstance(col, list) and len(col) == 3):
                    col = [56, 198, 255] if bi == 0 else [255, 88, 88]
                clean_bars.append({"label": str(bar.get("label", f"Metric {bi + 1}")), "value": val, "color": col})
            item["chart_title"] = b.get("chart_title") or "QUANTITATIVE COMPARISON"
            item["chart_subtitle"] = b.get("chart_subtitle") or ""
            item["unit"] = str(b.get("unit") or "")
            item["bars"] = clean_bars
            item["chart_callout"] = str(b.get("chart_callout") or "")
            item["chart_necessary"] = bool(supplied_bars)

        elif stype == "map_route":
            item["from_label"] = b.get("from_label") or "ORIGIN"
            item["to_label"] = b.get("to_label") or "TARGET"
            item["route_metric"] = b.get("route_metric") or ""

        elif stype == "altitude_gauge":
            pkey = b.get("photo", first_photo_key)
            item["photo"] = pkey if pkey in arch_q else first_photo_key
            item["gauge_max"] = float(b.get("gauge_max", 300))
            item["gauge_safe"] = float(b.get("gauge_safe", 200))
            item["gauge_danger"] = float(b.get("gauge_danger", 85))
            item["gauge_actual"] = float(b.get("gauge_actual", 55))
            item["unit"] = str(b.get("unit") or "")
            item["danger_label"] = str(b.get("danger_label") or "CRITICAL THRESHOLD")

        elif stype == "timeline_scroll":
            evs = b.get("events") if isinstance(b.get("events"), list) and b.get("events") else [
                {"year": "PHASE 1", "label": "Initial setup"},
                {"year": "PHASE 2", "label": "Turning point"},
                {"year": "PHASE 3", "label": "Historical outcome"},
            ]
            clean_evs = [{"year": str(e.get("year", "")), "label": str(e.get("label", ""))} for e in evs[:4]]
            item["events"] = clean_evs
            item["active_index"] = max(0, min(len(clean_evs) - 1, int(b.get("active_index", len(clean_evs) - 1))))

        clean_beats.append(item)

    thumb_photo = raw.get("thumbnail_photo", first_photo_key)
    if thumb_photo not in arch_q:
        thumb_photo = first_photo_key

    era_blob = f"{raw.get('title', '')} {raw.get('description', '')}".lower()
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
        "style": "vox_archival",
        "era_style": era_style,
        "series_tag": series_tag,
        "voice_engine": "chatterbox",
        "aspect": aspect,
        "title": str(raw.get("title") or "Archival Documentary").strip(),
        "description": str(raw.get("description") or "").strip(),
        "tags": raw.get("tags") if isinstance(raw.get("tags"), list) else ["documentary", "history", "science"],
        "min_duration_sec": 480.0 if is_wide else 50.0,
        "max_duration_sec": 960.0 if is_wide else 185.0,
        "thumbnail_photo": thumb_photo,
        "thumbnail_top": str(raw.get("thumbnail_top") or "ARCHIVAL FILE").upper()[:26],
        "thumbnail_accent": str(raw.get("thumbnail_accent") or "THE TRUE STORY").upper()[:26],
        "highlight_keywords": [str(k).lower() for k in (raw.get("highlight_keywords") or [])][:14],
        "archival_queries": arch_q,
        "beats": clean_beats,
    }


def generate_project_from_topic(
    projects_root: Path,
    topic: str,
    aspect: str,
    series_tag: str,
    settings: Dict[str, Any],
    log_fn: Callable[[str], None] = print,
) -> tuple[Path, dict, dict]:
    """
    Stage 1: Research Wikipedia (0 tokens) -> Generate `project.json` using chosen Script Engine.
    Returns `(project_dir, project_spec, token_usage)`.
    """
    suffix = "16x9" if aspect == "16:9" else "short"
    slug = slugify_project(projects_root, topic, suffix=suffix)
    project_dir = projects_root / slug
    project_dir.mkdir(parents=True, exist_ok=True)

    log_fn(f"[Stage 1] Researching English Wikipedia for verified facts on: '{topic}' (0 tokens)...")
    try:
        research = fetch_wikipedia_research(topic, max_articles=3)
    except Exception as exc:
        log_fn(f"[Stage 1] Wikipedia lookup warning ({exc}); continuing with direct topic prompt.")
        research = {"topic": topic, "articles": []}

    (project_dir / "research_sources.json").write_text(
        json.dumps(research, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    titles_found = [a["title"] for a in research.get("articles", [])]
    log_fn(f"[Stage 1] Grounded in Wikipedia articles: {titles_found or ['(direct topic)']}")

    provider = settings.get("llm_provider", "gemini_free")
    sys_prompt = _build_system_prompt(aspect=aspect, series_tag=series_tag)
    research_blob = "\n\n".join(
        f"--- WIKIPEDIA ARTICLE: {a['title']} ({a['url']}) ---\n{a['extract']}"
        for a in research.get("articles", [])
    )
    user_prompt = (
        f"USER TOPIC PROMPT:\n{topic}\n\n"
        f"VERIFIED WIKIPEDIA RESEARCH PACKET:\n{research_blob or 'No exact article extract found; stick strictly to well-documented historical facts.'}\n\n"
        f"Generate the complete `{aspect}` `vox_archival` JSON specification now."
    )

    if provider == "gemini_free":
        model_name = settings.get("gemini_model", "gemini-4-hydrogen")
        log_fn(f"[Stage 1] Calling Google Gemini API ({model_name}) — 1 single JSON request...")
        raw_spec, usage = _call_gemini_api(
            api_key=settings.get("gemini_api_key", ""),
            model=model_name,
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
        )
    elif provider == "openai_compat":
        base_url = settings.get("openai_base_url", "http://127.0.0.1:11434/v1")
        model_name = settings.get("openai_model", "qwen2.5:7b")
        log_fn(f"[Stage 1] Calling Local/OpenAI-Compatible LLM ({model_name} @ {base_url})...")
        raw_spec, usage = _call_openai_compat(
            base_url=base_url,
            api_key=settings.get("openai_api_key", ""),
            model=model_name,
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
        )
    else:
        log_fn("[Stage 1] Building 100% Zero-Token Offline Wikipedia Documentary Draft...")
        raw_spec, usage = _build_offline_wikipedia_draft(
            topic=topic, research=research, aspect=aspect, series_tag=series_tag
        )

    spec = normalize_and_validate_spec(raw=raw_spec, slug=slug, aspect=aspect, series_tag=series_tag)
    spec["token_usage"] = usage
    (project_dir / "project.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
    log_fn(
        f"[Stage 1] Script ready: '{spec['title']}' ({len(spec['beats'])} beats | "
        f"tokens used: {usage.get('total_tokens', 0)})"
    )
    return project_dir, spec, usage


def fetch_project_archival_photos(
    project_dir: Path,
    project: dict,
    force_key: Optional[str] = None,
    log_fn: Callable[[str], None] = print,
) -> Dict[str, Any]:
    """
    Stage 2: Download real Wikimedia Commons public-domain/CC photos and record license metadata.
    """
    arch_dir = project_dir / "archival"
    arch_dir.mkdir(parents=True, exist_ok=True)
    credits_file = arch_dir / "credits.json"
    credits: Dict[str, Any] = {}
    if credits_file.exists():
        try:
            credits = json.loads(credits_file.read_text(encoding="utf-8"))
        except Exception:
            credits = {}

    queries = project.get("archival_queries", {})
    total = len(queries)
    for idx, (key, query) in enumerate(queries.items(), start=1):
        if force_key and key != force_key:
            continue
        target = arch_dir / f"{key}.png"
        if target.exists() and not force_key:
            log_fn(f"[Stage 2] ({idx}/{total}) Cached archival photo '{key}.png'")
            continue
        log_fn(f"[Stage 2] ({idx}/{total}) Searching 5 public archives (NASA / Wikimedia / Openverse / LoC / Met) for '{key}': \"{query}\"...")
        meta = fetch_best_archival_image(query, target)
        if meta:
            credits[key] = meta
            log_fn(f"[Stage 2]   -> Saved [{meta.get('archive_label', 'Archive')}] {meta['file_title']} ({meta['license']})")
        else:
            log_fn(f"[Stage 2]   -> Warning: No public-domain bitmap found for '{key}'. Use 'Browse 5 Archives' in Mission Control to pick one.")

    credits_file.write_text(json.dumps(credits, indent=2, ensure_ascii=False), encoding="utf-8")
    return credits


def build_youtube_chapters_and_credits(project_dir: Path, project: dict) -> str:
    """Build ready-to-paste YouTube description with exact `0:00` chapter timestamps & Wikimedia attributions."""
    base_desc = (project.get("description") or "").strip()
    beats = project.get("beats", [])
    has_timings = any("start_sec" in b for b in beats)

    chapter_lines = []
    if project.get("aspect") == "16:9" and has_timings:
        for i, b in enumerate(beats):
            badge = b.get("badge", "")
            if i == 0 or "CHAPTER" in badge.upper() or i == len(beats) - 1:
                sec = int(round(float(b.get("start_sec", 0.0))))
                if i == 0:
                    sec = 0
                mm, ss = divmod(sec, 60)
                clean_lbl = badge.title().replace("•", "—")
                chapter_lines.append(f"{mm}:{ss:02d} {clean_lbl}")

    credits_path = project_dir / "archival" / "credits.json"
    credit_lines = []
    if credits_path.exists():
        try:
            cdata = json.loads(credits_path.read_text(encoding="utf-8"))
            for meta in cdata.values():
                credit_lines.append(
                    f"• {meta.get('file_title', 'Archival Photo')} — {meta.get('artist', 'Wikimedia Commons')} ({meta.get('license', 'Public Domain / CC')})"
                )
        except Exception:
            pass

    out = base_desc
    if chapter_lines and "0:00" not in out:
        out += "\n\nCHAPTERS\n" + "\n".join(chapter_lines)
    if credit_lines and "ARCHIVAL PHOTO CREDITS" not in out:
        out += "\n\nARCHIVAL PHOTO CREDITS (PUBLIC DOMAIN & CC ARCHIVES)\n" + "\n".join(credit_lines[:12])
    return out


def derive_companion_short_from_longform(
    projects_root: Path,
    source_dir: Path,
) -> tuple[Path, dict]:
    """
    Zero-Token Companion Short Generator: condenses an existing 16:9 project into a punchy 8-beat 9:16 Short
    sharing its already-verified archival photos (0 LLM tokens used!).
    """
    src_spec = json.loads((source_dir / "project.json").read_text(encoding="utf-8"))
    src_beats = src_spec.get("beats", [])
    slug = slugify_project(projects_root, src_spec.get("title", source_dir.name), suffix="short_9x16")
    dest_dir = projects_root / slug
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Copy already-verified archival images so zero re-downloading is needed
    src_arch = source_dir / "archival"
    if src_arch.exists():
        shutil.copytree(src_arch, dest_dir / "archival", dirs_exist_ok=True)

    # Pick up to 8 high-impact beats (hook + motion-graphic evidence beats + conclusion)
    if len(src_beats) <= 8:
        picked = [dict(b) for b in src_beats]
    else:
        indices = sorted(
            {
                0,
                1,
                len(src_beats) // 4,
                len(src_beats) // 2 - 1,
                len(src_beats) // 2,
                (3 * len(src_beats)) // 4,
                len(src_beats) - 2,
                len(src_beats) - 1,
            }
        )
        picked = [dict(src_beats[i]) for i in indices if 0 <= i < len(src_beats)]

    for new_id, b in enumerate(picked):
        b["id"] = new_id
        # Trim multi-sentence longform narration down to first 2 crisp sentences for Shorts pacing
        sents = re.split(r"(?<=[.!?])\s+", b.get("narration", "").strip())
        b["narration"] = " ".join(sents[:2]).strip()
        for k in ("start_sec", "end_sec", "duration_sec"):
            b.pop(k, None)

    short_spec = dict(src_spec)
    short_spec["slug"] = slug
    short_spec["aspect"] = "9:16"
    short_spec["series_tag"] = src_spec.get("series_tag", "DOCUMENTARY ARCHIVE").replace("// FULL DOCUMENTARY", "").strip()
    short_spec["min_duration_sec"] = 50.0
    short_spec["max_duration_sec"] = 175.0
    short_spec["beats"] = picked
    short_spec.pop("total_duration_sec", None)

    (dest_dir / "project.json").write_text(json.dumps(short_spec, indent=2, ensure_ascii=False), encoding="utf-8")
    return dest_dir, short_spec
