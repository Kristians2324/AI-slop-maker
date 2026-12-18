from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional

import requests


def extract_ai_json(raw_text: str) -> Dict[str, Any]:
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


def set_json_path(target: Dict[str, Any], field: Any, value: Any) -> bool:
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


def call_copilot(settings: Dict[str, Any], system_prompt: str, user_prompt: str) -> Dict[str, Any]:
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
        return extract_ai_json(text)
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
        return extract_ai_json(text)
    raise ValueError("AI Copilot needs Gemini or an OpenAI-compatible provider. Choose one in Settings.")


def resolve_scene_target(message: str, requested_target: Any, beat_count: int) -> Optional[int]:
    if requested_target is not None:
        try:
            index = int(requested_target)
        except (TypeError, ValueError):
            index = -1
        if 0 <= index < beat_count:
            return index
    match = re.search(r"\bscene\s+#?\s*(\d+)\b", message, re.I)
    if match:
        index = int(match.group(1)) - 1
        if 0 <= index < beat_count:
            return index
    return None


def apply_changes(spec: Dict[str, Any], result: Dict[str, Any], target_scene: Optional[int]) -> list[str]:
    applied: list[str] = []
    protected_project_fields = {"slug", "pair_id", "companion_slug", "beats"}
    beats = spec.get("beats", [])
    for change in result.get("changes", []) if isinstance(result.get("changes", []), list) else []:
        if not isinstance(change, dict):
            continue
        operation = change.get("operation")
        if operation == "set_project":
            if target_scene is not None:
                continue
            field = change.get("field")
            root = str(field).split(".", 1)[0] if isinstance(field, str) else ""
            if root in protected_project_fields:
                continue
            if set_json_path(spec, field, change.get("value")):
                applied.append(f"{field} updated")
        elif operation == "set_scene":
            try:
                index = int(change.get("index"))
            except (TypeError, ValueError):
                continue
            if target_scene is not None:
                index = target_scene
            field = change.get("field")
            if isinstance(field, str) and field.split(".", 1)[0] == "id":
                continue
            if 0 <= index < len(beats) and set_json_path(beats[index], field, change.get("value")):
                applied.append(f"scene {index + 1} {field} updated")
        elif operation == "add_scene" and isinstance(change.get("scene"), dict):
            scene = dict(change["scene"])
            scene.pop("id", None)
            scene["id"] = len(beats)
            beats.append(scene)
            applied.append(f"scene {len(beats)} added")
        elif operation == "delete_scene":
            try:
                index = int(change.get("index"))
            except (TypeError, ValueError):
                continue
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
            if 0 <= source < len(beats) and 0 <= target < len(beats):
                beat = beats.pop(source)
                beats.insert(target, beat)
                for i, item in enumerate(beats):
                    item["id"] = i
                applied.append(f"scene moved from {source + 1} to {target + 1}")
    return applied

