"""
Async Job, Telemetry & Process-Tree Supervisor (`studio/supervisor.py`).

Coordinates:
  1. Live Co-Pilot Telemetry pushed by Antigravity (`Gemini 4 Carbon`) during Stage 1 & 2
  2. Human-in-the-Loop `[ GO ]` / `[ CANCEL ]` Approval Checkpoints
  3. Zero-Token Local RTX 5080 Subprocess Rendering (single or Dual-Pair `16:9` + `9:16`)
  4. Instant `<0.3s` `psutil` Process-Tree Termination + Structured Bug/Error Diagnostics
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from pipeline.config import CREDENTIALS_DIR, PROJECTS_DIR, WORKSPACE_DIR

STATE_SNAPSHOT_PATH = CREDENTIALS_DIR / "mission_control_state.json"


class MissionControlSupervisor:
    def __init__(self) -> None:
        self.proc: Optional[asyncio.subprocess.Process] = None
        self.state: str = "idle"  # idle | agent_working | waiting_approval | running | completed | cancelled | error
        self.stage_num: int = 0
        self.progress_pct: int = 0
        self.current_step: str = "Mission Control Ready — waiting for next topic or render command."
        self.next_step: str = "Give Antigravity a topic (or select a project on the left)."
        self.active_slug: str = ""
        self.paired_slugs: Dict[str, str] = {}  # {"long_slug": "...", "short_slug": "..."}
        self.cancel_requested: bool = False
        self.tokens_used: int = 0
        self.token_meta: str = "0 render tokens (100% local RTX 5080)"
        self.last_error: Optional[Dict[str, Any]] = None
        self.logs: List[Dict[str, str]] = []
        self.started_at: float = 0.0
        self.last_action: Dict[str, Any] = {}
        self._pct_floor: int = 8
        self._pct_ceil: int = 95
        self._load_persisted_slug()
        self._persist()

    def _load_persisted_slug(self) -> None:
        if STATE_SNAPSHOT_PATH.exists():
            try:
                prev = json.loads(STATE_SNAPSHOT_PATH.read_text(encoding="utf-8"))
                self.active_slug = str(prev.get("active_slug") or "")
                if isinstance(prev.get("paired_slugs"), dict):
                    self.paired_slugs = prev["paired_slugs"]
            except Exception:
                pass

    def is_worker_running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def is_busy(self) -> bool:
        return self.is_worker_running() or self.state == "agent_working"

    def add_log(self, text: str, level: str = "INFO") -> None:
        ts = time.strftime("%H:%M:%S")
        upper = text.upper()
        if level == "INFO":
            if "ERROR" in upper or "TRACEBACK" in upper or "EXCEPTION" in upper:
                level = "ERROR"
            elif "WARN" in upper:
                level = "WARN"
            elif text.startswith("[Stage") or text.startswith("[Video"):
                level = "STAGE"
            elif "[Archival]" in text or "Archive]" in text:
                level = "ASSET"
            elif "COMPLETE" in upper or "PASSED" in upper or "UPLOADED!" in upper:
                level = "DONE"
        self.logs.append({"ts": ts, "level": level, "text": text})
        if len(self.logs) > 400:
            self.logs = self.logs[-400:]

    def clear_logs(self) -> None:
        self.logs = []
        self._persist()

    def dismiss_error(self) -> None:
        self.last_error = None
        if self.state == "error":
            self.state = "idle"
        self._persist()

    def apply_agent_push(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Receive live step/checkpoint telemetry from Antigravity via `studio/agent_bridge.py`."""
        if payload.get("reset_cancel"):
            self.cancel_requested = False
            self.last_error = None
            if not self.started_at:
                self.started_at = time.time()

        if "state" in payload:
            self.state = str(payload["state"])
            if self.state == "agent_working" and not self.started_at:
                self.started_at = time.time()
            elif self.state in ("waiting_approval", "completed", "idle"):
                self.started_at = 0.0

        if "stage_num" in payload:
            self.stage_num = int(payload["stage_num"])
        if "progress_pct" in payload:
            self.progress_pct = int(payload["progress_pct"])
        if "current_step" in payload:
            self.current_step = str(payload["current_step"])
        if "next_step" in payload:
            self.next_step = str(payload["next_step"])
        if "active_slug" in payload and payload["active_slug"]:
            self.active_slug = str(payload["active_slug"])
        if "paired_slugs" in payload and isinstance(payload["paired_slugs"], dict):
            self.paired_slugs = payload["paired_slugs"]
            if not self.active_slug:
                self.active_slug = self.paired_slugs.get("long_slug") or self.paired_slugs.get("short_slug") or ""
        if "log" in payload and payload["log"]:
            self.add_log(str(payload["log"]), level=str(payload.get("log_level", "STAGE")))
        if "error" in payload and isinstance(payload["error"], dict):
            self.last_error = payload["error"]
            self.state = "error"

        self._persist()
        return self.to_dict()

    async def start_worker(
        self,
        cli_args: List[str],
        initial_slug: str = "",
        action_meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        if self.is_worker_running():
            raise RuntimeError("A local render worker is already running. Click STOP / CANCEL first.")

        self.cancel_requested = False
        self.last_error = None
        self.state = "running"
        self.stage_num = 3
        self.progress_pct = 8
        self.current_step = "Launching local RTX 5080 pipeline worker (0 tokens)..."
        self.next_step = "Synthesizing British documentary voiceover & timestamps"
        if initial_slug:
            self.active_slug = initial_slug
        if action_meta:
            self.last_action = action_meta
        self.started_at = time.time()

        py_bin = Path(sys.executable).with_name("python.exe")
        if not py_bin.exists():
            py_bin = Path(sys.executable)

        cmd = [str(py_bin), "-u", "-m", "studio.worker", *cli_args]
        self.add_log(f"Worker started: {' '.join(cli_args)}", level="STAGE")
        self._persist()

        # BELOW_NORMAL_PRIORITY_CLASS keeps Windows desktop/browser/games 100% responsive while still using full spare CPU+GPU cores
        creation_flags = (
            (subprocess.CREATE_NO_WINDOW | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000))
            if os.name == "nt"
            else 0
        )
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        self.proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(WORKSPACE_DIR),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            limit=1024 * 1024,
            env=env,
            creationflags=creation_flags,
        )
        asyncio.create_task(self._consume_worker_stdout(self.proc))

    async def _consume_worker_stdout(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        traceback_lines: List[str] = []
        capturing_tb = False
        active_prefix = ""
        buf = b""

        def _handle_line(line: str) -> None:
            nonlocal capturing_tb, active_prefix
            if not line:
                return

            if line.startswith("@@ACTIVE_SLUG|"):
                self.active_slug = line.split("|", 1)[1].strip()
                self._persist()
                return

            if line.startswith("@@PAIR|"):
                _, l_slug, s_slug = line.split("|", 2)
                self.paired_slugs = {"long_slug": l_slug.strip(), "short_slug": s_slug.strip()}
                if l_slug.strip():
                    self.active_slug = l_slug.strip()
                self._persist()
                return

            if line.startswith("@@TOKENS|"):
                parts = line.split("|")
                self.tokens_used = int(parts[1] or 0)
                prov = parts[2] if len(parts) > 2 else ""
                mod = parts[3] if len(parts) > 3 else ""
                self.token_meta = (
                    f"{self.tokens_used:,} script tokens ({prov}: {mod}) • 0 render tokens"
                    if self.tokens_used
                    else "0 tokens (100% local RTX 5080)"
                )
                return

            if line.startswith("@@PCT_RANGE|"):
                _, lo, hi = line.split("|", 2)
                self._pct_floor = int(lo)
                self._pct_ceil = max(self._pct_floor + 2, int(hi))
                return

            if line.startswith("@@STEP|"):
                # @@STEP|<stage_num>|<pct>|<current_step>|<next_step>
                parts = line.split("|", 4)
                self.stage_num = int(parts[1])
                self.progress_pct = int(parts[2])
                self._pct_floor = self.progress_pct
                self.current_step = parts[3]
                m_pref = re.match(r"^(\[[12]/2[^\]]*\]\s*)", self.current_step)
                active_prefix = m_pref.group(1) if m_pref else ""
                self.next_step = parts[4] if len(parts) > 4 else ""
                self.add_log(self.current_step, level="STAGE")
                self._persist()
                return

            if line.startswith("@@WAITING_APPROVAL|"):
                _, pct, cur, nxt = (line.split("|", 3) + [""])[:4]
                self.state = "waiting_approval"
                self.stage_num = 2
                self.progress_pct = int(pct)
                self.current_step = cur
                self.next_step = nxt or "Click 'GO — Render Videos' after reviewing scripts & photos"
                self.started_at = 0.0
                self.add_log(cur, level="DONE")
                self._persist()
                return

            if line.startswith("@@DONE|"):
                _, pct, msg = line.split("|", 2)
                self.state = "completed"
                self.stage_num = 5
                self.progress_pct = int(pct)
                self.current_step = msg
                self.next_step = "Ready for preview or YouTube Private Upload!"
                self.started_at = 0.0
                self.add_log(msg, level="DONE")
                self._persist()
                return

            if line.startswith("@@ERROR|"):
                _, err_title, err_detail = (line.split("|", 2) + [""])[:3]
                capturing_tb = True
                self.last_error = {
                    "title": err_title,
                    "detail": err_detail,
                    "traceback": "",
                    "failed_action": self.last_action,
                    "timestamp": time.strftime("%H:%M:%S"),
                }
                self.add_log(f"{err_title}: {err_detail}", level="ERROR")
                return

            if capturing_tb:
                traceback_lines.append(line)
                if self.last_error is not None:
                    self.last_error["traceback"] = "\n".join(traceback_lines[-35:])

            # Granular live TTS voiceover scene counter (interpolates progress bar smoothly across Stage 3)
            m_tts = re.search(r"\[TTS Progress\] Beat (\d+)/(\d+)", line)
            if m_tts:
                done_n, tot_n = int(m_tts.group(1)), max(1, int(m_tts.group(2)))
                self.stage_num = 3
                span = max(2, self._pct_ceil - self._pct_floor)
                self.progress_pct = min(99, self._pct_floor + int(span * (done_n / tot_n)))
                self.current_step = f"{active_prefix}Synthesizing voiceover — Scene {done_n} of {tot_n}"
                return

            # Granular live 60 FPS beat counter (supports parallel multi-core worker completion lines)
            m_par = re.search(r"\[Vox 60FPS (.*?)\] Beat \d+ finished \((\d+)/(\d+) complete\)", line)
            if m_par:
                aspect_lbl, done_n, tot_n = m_par.group(1), int(m_par.group(2)), max(1, int(m_par.group(3)))
                self.stage_num = 4
                span = max(2, self._pct_ceil - self._pct_floor)
                self.progress_pct = min(99, self._pct_floor + int(span * (done_n / tot_n)))
                self.current_step = f"{active_prefix}Rendering 60 FPS Motion Graphics ({aspect_lbl}) — Beat {done_n} of {tot_n}"
                self.next_step = "Up Next: -14 LUFS Master Assembly, Thumbnail & 9-Frame QA Audit"

            # Granular live Final Assembly & QA progress (prevents multi-minute progress freeze during Stage 5!)
            m_asm = re.search(r"\[Master Progress\] (\d+)%\|(.*)$", line)
            if m_asm:
                sub_pct = max(0, min(100, int(m_asm.group(1))))
                sub_label = m_asm.group(2).strip()
                self.stage_num = 5
                span = max(2, self._pct_ceil - self._pct_floor)
                self.progress_pct = min(99, self._pct_floor + int(span * (sub_pct / 100.0)))
                if sub_label:
                    self.current_step = f"{active_prefix}{sub_label}"
                return

            self.add_log(line)

        try:
            while True:
                chunk = await proc.stdout.read(8192)
                if not chunk:
                    if buf:
                        _handle_line(buf.decode("utf-8", errors="replace").strip())
                        buf = b""
                    break
                buf += chunk
                # Split on both \n and \r so carriage-return progress bars never overflow 64KB readline()
                while True:
                    idx_n = buf.find(b"\n")
                    idx_r = buf.find(b"\r")
                    if idx_n == -1 and idx_r == -1:
                        if len(buf) > 131072:
                            _handle_line(buf.decode("utf-8", errors="replace").strip())
                            buf = b""
                        break
                    cut = idx_n if idx_r == -1 else (idx_r if idx_n == -1 else min(idx_n, idx_r))
                    raw_line = buf[:cut]
                    # Consume \r\n as a single newline
                    if cut + 1 < len(buf) and buf[cut : cut + 2] == b"\r\n":
                        buf = buf[cut + 2 :]
                    else:
                        buf = buf[cut + 1 :]
                    clean = raw_line.decode("utf-8", errors="replace").rstrip()
                    if clean:
                        _handle_line(clean)
        except Exception as exc:
            self.add_log(f"[Supervisor Stream Warning] {type(exc).__name__}: {exc}", level="WARN")
        finally:
            rc = await proc.wait()
            self.started_at = 0.0
            if self.state == "cancelled":
                self._persist()
                return

            if self.state not in ("waiting_approval", "completed"):
                if rc == 0 and not self.last_error:
                    self.state = "completed"
                    self.progress_pct = 100
                    self.current_step = "Pipeline run finished."
                    self.next_step = "Ready."
                else:
                    self.state = "error"
                    if not self.last_error:
                        self.last_error = {
                            "title": f"Worker Process Exited (Code {rc})",
                            "detail": "Inspect the red console lines below for exact diagnostic output.",
                            "traceback": "\n".join(x["text"] for x in self.logs[-20:]),
                            "failed_action": self.last_action,
                            "timestamp": time.strftime("%H:%M:%S"),
                        }
                    self.current_step = f"Stopped due to error: {self.last_error['title']}"
                    self.next_step = "Fix issue or click 'Retry Failed Stage' in the Error Banner."
            self._persist()

    def cancel_now(self) -> Dict[str, Any]:
        """Instant emergency stop: kills entire OS process tree (<0.3s) AND flags Antigravity agent to halt."""
        self.cancel_requested = True
        killed_count = 0

        if self.proc and self.proc.returncode is None:
            pid = self.proc.pid
            try:
                parent = psutil.Process(pid)
                for child in parent.children(recursive=True):
                    try:
                        child.kill()
                        killed_count += 1
                    except psutil.NoSuchProcess:
                        pass
                parent.kill()
                killed_count += 1
            except psutil.NoSuchProcess:
                pass

        self.state = "cancelled"
        self.started_at = 0.0
        self.current_step = f"STOPPED BY USER — Terminated {killed_count} local process(es) & flagged agent to halt."
        self.next_step = "Edit script/photos or click GO whenever ready to resume."
        self.add_log(self.current_step, level="WARN")
        self._persist()
        return self.to_dict()

    def _persist(self) -> None:
        try:
            CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
            STATE_SNAPSHOT_PATH.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        except Exception:
            pass

    def to_dict(self) -> Dict[str, Any]:
        elapsed = round(time.time() - self.started_at, 1) if self.started_at else 0.0
        return {
            "state": self.state,
            "is_busy": self.is_busy(),
            "is_worker_running": self.is_worker_running(),
            "stage_num": self.stage_num,
            "progress_pct": self.progress_pct,
            "current_step": self.current_step,
            "next_step": self.next_step,
            "active_slug": self.active_slug,
            "paired_slugs": self.paired_slugs,
            "cancel_requested": self.cancel_requested,
            "tokens_used": self.tokens_used,
            "token_meta": self.token_meta,
            "elapsed_sec": elapsed,
            "last_error": self.last_error,
            "logs": self.logs[-160:],
        }


SUPERVISOR = MissionControlSupervisor()
