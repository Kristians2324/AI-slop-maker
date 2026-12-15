"""
Co-Pilot Live Telemetry Bridge (`studio/agent_bridge.py`).

Used by Antigravity (`Gemini 4 Carbon`) to push real-time steps, logs, Dual-Video pairs (`16:9` + `9:16`),
and human `[ GO ]` / `[ CANCEL ]` checkpoints straight onto the user's running Mission Control UI (`http://127.0.0.1:8765`),
and to check whether the user clicked `[ CANCEL ]` or encountered any rendering bug.

CLI Usage:
  .venv\\Scripts\\python.exe -m studio.agent_bridge push --stage 1 --pct 15 --step "Writing 10-min 16:9 script" --next "Writing 90s 9:16 Short" --log "Drafting Chapter I..."
  .venv\\Scripts\\python.exe -m studio.agent_bridge gate --long-slug 008_topic_16x9 --short-slug 009_topic_short --msg "Dual Scripts & 5-Archive Photos ready! Click GO to render."
  .venv\\Scripts\\python.exe -m studio.agent_bridge status
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict

import requests

from pipeline.config import CREDENTIALS_DIR, WORKSPACE_DIR

DEFAULT_URL = "http://127.0.0.1:8765"
STATE_SNAPSHOT_PATH = CREDENTIALS_DIR / "mission_control_state.json"


def _is_studio_listening(host: str = "127.0.0.1", port: int = 8765) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex((host, port)) == 0


def ensure_studio_open_on_demand(base_url: str = DEFAULT_URL) -> bool:
    """Launch Documentary Studio (`pythonw.exe studio_app.py`) ONLY on active push/gate if not already open."""
    if _is_studio_listening():
        return True
    pyw = WORKSPACE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    py = WORKSPACE_DIR / ".venv" / "Scripts" / "python.exe"
    exe = pyw if pyw.exists() else (py if py.exists() else Path(sys.executable))
    app_script = WORKSPACE_DIR / "studio_app.py"
    if not app_script.exists():
        return False
    try:
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        subprocess.Popen([str(exe), str(app_script)], cwd=str(WORKSPACE_DIR), creationflags=flags)
        for _ in range(25):
            if _is_studio_listening():
                return True
            time.sleep(0.12)
    except Exception:
        pass
    return _is_studio_listening()


def push_to_mission_control(payload: Dict[str, Any], base_url: str = DEFAULT_URL, auto_launch: bool = True) -> Dict[str, Any]:
    """Push live state to the user's open Documentary Studio app (auto-opening on demand, or persisting to disk)."""
    if auto_launch and not _is_studio_listening():
        ensure_studio_open_on_demand(base_url)
    try:
        resp = requests.post(f"{base_url}/api/agent/push", json=payload, timeout=2.5)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        # Fallback if web UI isn't running yet: update state snapshot on disk
        CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
        cur: Dict[str, Any] = {}
        if STATE_SNAPSHOT_PATH.exists():
            try:
                cur = json.loads(STATE_SNAPSHOT_PATH.read_text(encoding="utf-8"))
            except Exception:
                cur = {}
        cur.update(payload)
        STATE_SNAPSHOT_PATH.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        return cur


def get_mission_control_status(base_url: str = DEFAULT_URL) -> Dict[str, Any]:
    try:
        resp = requests.get(f"{base_url}/api/status", timeout=3)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        if STATE_SNAPSHOT_PATH.exists():
            return json.loads(STATE_SNAPSHOT_PATH.read_text(encoding="utf-8"))
        return {"state": "offline", "cancel_requested": False}


def main() -> int:
    parser = argparse.ArgumentParser(description="Antigravity <-> Mission Control Live Telemetry Bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_push = sub.add_parser("push")
    p_push.add_argument("--state", default="agent_working")
    p_push.add_argument("--stage", type=int, default=1)
    p_push.add_argument("--pct", type=int, default=15)
    p_push.add_argument("--step", required=True)
    p_push.add_argument("--next", default="")
    p_push.add_argument("--slug", default="")
    p_push.add_argument("--log", default="")
    p_push.add_argument("--reset-cancel", action="store_true")
    p_push.add_argument("--no-launch", action="store_true")

    p_gate = sub.add_parser("gate")
    p_gate.add_argument("--long-slug", required=True)
    p_gate.add_argument("--short-slug", default="")
    p_gate.add_argument("--msg", default="Dual Scripts (10-min 16:9 + 90s Short) & 5-Archive Photos ready!")
    p_gate.add_argument("--no-launch", action="store_true")

    sub.add_parser("status")

    args = parser.parse_args()
    if args.cmd == "status":
        st = get_mission_control_status()
        print(json.dumps(st, indent=2))
        return 2 if st.get("cancel_requested") else 0

    if args.cmd == "push":
        res = push_to_mission_control(
            {
                "state": args.state,
                "stage_num": args.stage,
                "progress_pct": args.pct,
                "current_step": args.step,
                "next_step": args.next,
                "active_slug": args.slug,
                "log": args.log or args.step,
                "reset_cancel": args.reset_cancel,
            },
            auto_launch=not args.no_launch,
        )
        if res.get("cancel_requested"):
            print("CANCEL_REQUESTED_BY_USER", file=sys.stderr)
            return 2
        print(f"Pushed step: {args.step}")
        return 0

    if args.cmd == "gate":
        res = push_to_mission_control(
            {
                "state": "waiting_approval",
                "stage_num": 2,
                "progress_pct": 35,
                "current_step": args.msg,
                "next_step": "Everything is automated & verified — click 'Render Episode (16:9 + Short)' whenever you're ready.",
                "active_slug": args.long_slug,
                "paired_slugs": {"long_slug": args.long_slug, "short_slug": args.short_slug},
                "log": f"[Checkpoint] {args.msg}",
            },
            auto_launch=not args.no_launch,
        )
        print(f"Mission Control Gate active for pair: {args.long_slug} + {args.short_slug}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
