"""Basalt process lifecycle, telemetry parser, GPU guard-poller, and auto-fixes."""

from __future__ import annotations

import atexit
import collections
import json
import os
import re
import shlex
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DEFAULT_CONFIG, load_config, save_config
from .hardware import detect_hardware, get_cached_gpu_state, poll_gpu_nvidia_smi
from .optimizer import _auto_compact_window, recommend_flags
from .paths import engine_executable_name, get_engine_binary, get_models_dir, is_valid_engine_dir

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _fetch_json(url: str, timeout: float = 0.8) -> Optional[Any]:
    """Fetch and decode JSON from a localhost endpoint without raising."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status >= 400:
                return None
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def parse_quant_label(filename: str) -> str:
    """Extract a readable quantization tag from a .basalt filename."""
    stem = Path(filename).stem
    patterns = (
        r"(NVFP4-DQ\d+(?:_K)?)",
        r"(NVFP4-MX\d+)",
        r"(NVFP4-F\d+)",
        r"(NVFP4)",
        r"(MXFP4)",
        r"(UD-IQ\d+_[A-Z]+)",
        r"(UD-Q\d+_K_[A-Z]+)",
        r"(IQ\d+_[A-Z]+)",
        r"(Q\d+_K_[A-Z]+)",
        r"(Q\d+_\d+)",
        r"(F8|FP8|BF16|F16)",
    )
    for pat in patterns:
        m = re.search(pat, stem, re.IGNORECASE)
        if m:
            return m.group(1).upper()
    return "BASALT"


def build_command(cfg: Dict[str, Any]) -> List[str]:
    """Construct the exact `basalt serve` command line from *cfg*."""
    engine_dir = str(cfg.get("engine_dir") or "").strip()
    exe = get_engine_binary(engine_dir) if engine_dir else Path("bin") / engine_executable_name()

    model_name = str(cfg.get("model") or "").strip()
    model_path = Path(model_name)
    if not model_path.is_absolute() and engine_dir:
        model_path = Path(engine_dir) / "models" / model_name

    cmd = [str(exe), "serve", str(model_path)]

    kv = str(cfg.get("kv") or "int8").strip()
    if kv:
        cmd += ["--kv", kv]

    cmd += ["--max-context", str(int(cfg.get("max_context", 262144)))]
    cmd += ["--max-running", str(int(cfg.get("max_running", 1)))]

    ans_room = str(cfg.get("answer_room") or "16384").strip()
    if ans_room and ans_room.lower() != "auto":
        cmd += ["--answer-room", ans_room]

    vision = str(cfg.get("vision") or "dynamic").strip()
    if vision and vision.lower() != "off":
        cmd += ["--vision", vision]

    cmd += ["--vram-reserve-mib", str(int(cfg.get("vram_reserve_mib", 2048)))]

    if cfg.get("resident_experts"):
        cmd.append("--resident-experts")

    extra = str(cfg.get("extra_args") or "").strip()
    extra_tokens = shlex.split(extra) if extra else []

    def _has_flag(flag: str) -> bool:
        prefix = flag + "="
        return any(tok == flag or tok.startswith(prefix) for tok in extra_tokens)

    if cfg.get("vram_elastic", False) and not _has_flag("--vram-elastic"):
        cmd.append("--vram-elastic")

    if cfg.get("fit_max_tokens", True) and not _has_flag("--fit-max-tokens"):
        cmd.append("--fit-max-tokens")

    ple_io = str(cfg.get("ple_io") or "").strip().lower()
    if ple_io in ("ram", "direct") and not _has_flag("--ple-io"):
        cmd += ["--ple-io", ple_io]

    conv_mib = int(cfg.get("conversation_cache_mib", 0) or 0)
    if conv_mib > 0:
        if not _has_flag("--conversation-cache-mib"):
            cmd += ["--conversation-cache-mib", str(conv_mib)]
        conv_slots = int(cfg.get("conversation_cache_slots", 16) or 16)
        if conv_slots > 0 and not _has_flag("--conversation-cache-slots"):
            cmd += ["--conversation-cache-slots", str(conv_slots)]

    conv_disk_mib = int(cfg.get("conversation_cache_disk_mib", 0) or 0)
    if conv_disk_mib > 0 and not _has_flag("--conversation-cache-disk-mib"):
        cmd += ["--conversation-cache-disk-mib", str(conv_disk_mib)]

    cmd += ["--port", str(int(cfg.get("port", 8080)))]

    alias = str(cfg.get("alias") or "").strip()
    if alias:
        cmd += ["--alias", alias]

    if extra_tokens:
        cmd += extra_tokens

    return cmd


def format_cli_preview(cfg: Dict[str, Any]) -> str:
    """Return a readable CLI string for UI preview & copying."""
    cmd = build_command(cfg)
    if os.name == "nt":
        return subprocess.list2cmdline(cmd)
    return shlex.join(cmd)


class BasaltManager:
    """Manages the basalt.exe child process, log parsing, telemetry, and GPU polling."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.config: Dict[str, Any] = load_config()
        self.proc: Optional[subprocess.Popen[str]] = None
        self.started_at: Optional[float] = None
        self.logs: collections.deque = collections.deque(maxlen=600)
        self.requests: collections.deque = collections.deque(maxlen=150)
        self.active_by_slot: Dict[str, Dict[str, Any]] = {}
        self.req_seq = 0
        self.detected_issues: Dict[str, str] = {}
        self.external_running = False
        self._stop_threads = False
        self.telemetry = self._empty_telemetry()
        self._metrics_raw: Optional[Dict[str, Any]] = None
        self._slots_raw: Optional[List[Dict[str, Any]]] = None
        self._props_raw: Optional[Dict[str, Any]] = None
        self._props_port: int = -1
        self._last_ctx_used: int = 0
        self.speed_history: collections.deque = collections.deque(maxlen=40)
        self._speed_seeded: bool = False
        self._energy_last_ts: Optional[float] = None
        self._energy_gpu_wh: float = 0.0
        self._energy_wall_wh: float = 0.0
        self._energy_active_s: float = 0.0
        self._energy_samples: int = 0
        self._energy_gpu_w_sum: float = 0.0
        self._energy_wall_w_sum: float = 0.0

        # Avoid spawning nvidia-smi on startup if an external Basalt server is actively inferring or queued
        port = int(self.config.get("port", 8080))
        pre_metrics = _fetch_json(f"http://127.0.0.1:{port}/metrics", timeout=0.5)
        pre_busy = self._metrics_indicates_busy(pre_metrics)

        models_dir = get_models_dir(self.config.get("engine_dir"))
        self.hardware = detect_hardware(models_dir=models_dir, skip_nvidia_smi=pre_busy)
        self.gpu = self._gpu_dict_from_hw(self.hardware, paused=pre_busy)
        if isinstance(pre_metrics, dict):
            self._metrics_raw = pre_metrics
            self._apply_metrics_gpu_locked(pre_metrics)

        atexit.register(self.stop)
        threading.Thread(target=self._gpu_poll_loop, daemon=True).start()
        threading.Thread(target=self._health_poll_loop, daemon=True).start()

    @staticmethod
    def _gpu_dict_from_hw(hw: Dict[str, Any], paused: bool = False) -> Dict[str, Any]:
        return {
            "name": hw.get("gpu_name", "Detecting GPU..."),
            "compute_cap": hw.get("compute_cap", ""),
            "is_blackwell": bool(hw.get("is_blackwell", False)),
            "vram_used_mib": int(hw.get("vram_used_mib", 0)),
            "vram_total_mib": int(hw.get("vram_total_mib", 24576)),
            "vram_free_mib": int(hw.get("vram_free_mib", 0)),
            "util_pct": int(hw.get("util_pct", 0)),
            "temp_c": int(hw.get("temp_c", 0)),
            "power_w": float(hw.get("power_w", 0.0)),
            "cuda_version": hw.get("cuda_version", ""),
            "cuda_13_ok": bool(hw.get("cuda_13_ok", False)),
            "ok": bool(hw.get("nvidia_smi_ok", False)),
            "polling_paused": paused,
        }

    @staticmethod
    def _empty_telemetry() -> Dict[str, Any]:
        return {
            "stage": "stopped",
            "model_loaded": False,
            "weights_info": "",
            "kv_info": "",
            "slots_info": "",
            "live_tps": 0.0,
            "last_tg_tps": 0.0,
            "last_pp_tps": 0.0,
            "acc_pct": 0,
            "dl": 0.0,
            "hit_pct": 0.0,
            "pcie_pct": 0.0,
            "total_requests": 0,
            "error_count": 0,
            "ttft_sum": 0.0,
            "ttft_count": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "last_error": "",
        }

    def _append_log(self, line: str, level: str = "info") -> None:
        ts = time.strftime("%H:%M:%S")
        with self.lock:
            self.logs.append({"ts": ts, "level": level, "text": line})

    def _get_or_create_active_req(self, slot: str) -> Dict[str, Any]:
        req = self.active_by_slot.get(slot)
        if req is None:
            self.req_seq += 1
            req = {
                "id": self.req_seq,
                "ts": time.strftime("%H:%M:%S"),
                "slot": slot,
                "status": "in_flight",
                "phase": "reading",
                "pp_total": 0,
                "pp_cached": 0,
                "pp_tps": 0.0,
                "tg": 0,
                "tg_cap": 0,
                "tg_tps": 0.0,
                "ttft_s": 0.0,
                "acc_pct": 0,
                "dl": 0.0,
                "hit_pct": 0.0,
                "pcie_pct": 0.0,
                "prompt_ms": 0.0,
                "decode_ms": 0.0,
                "duration_s": 0.0,
                "cache_hit_pct": 0.0,
                "end": "",
                "error": "",
            }
            self.active_by_slot[slot] = req
            self.requests.appendleft(req)
        return req

    def _record_issue_if_matched(self, line: str) -> None:
        low = line.lower()
        if ("kv pool" in low and ("no room" in low or "would pass" in low or "failed" in low)) or (
            "loan is still out" in low
        ):
            self.detected_issues["kv_no_room"] = line.strip()
        elif ("--fit-max-tokens" in low) or (
            "exceeds the context" in low and "max tokens" in low
        ):
            self.detected_issues["context_overflow"] = line.strip()
        elif ("--vision" in low or "images=off" in low or "image input" in low) and (
            "error" in low or "400" in low or "off" in low
        ):
            self.detected_issues["vision_400"] = line.strip()
        elif "device wait timed out" in low:
            self.detected_issues["wddm_paging"] = line.strip()
        elif "unicodeencodeerror" in low or "cp874" in low or "charmap" in low:
            self.detected_issues["cp874_utf8"] = line.strip()

    def _parse_line(self, line: str) -> str:
        low = line.lower()
        with self.lock:
            self._record_issue_if_matched(line)

        # Loaded weights summary: [server] loaded   19.4GiB 7.8s  cuda0=18.9GiB ram=0.5GiB
        m_loaded = re.search(
            r"loaded\s+([\d.]+GiB).*?(cuda0=[\d.]+GiB)(?:\s+(ram=[\d.]+GiB))?", line
        )
        if m_loaded:
            parts = [m_loaded.group(1), m_loaded.group(2)]
            if m_loaded.group(3):
                parts.append(m_loaded.group(3))
            with self.lock:
                self.telemetry["weights_info"] = " · ".join(parts)
                self.telemetry["model_loaded"] = True
                self.telemetry["stage"] = "ready"
            return "done"

        # KV summary: [server] kv       0.1/3.0GiB cuda0 elastic slots=1
        m_kv = re.search(r"\[server\]\s+kv\s+(.+)$", line)
        if m_kv:
            with self.lock:
                self.telemetry["kv_info"] = m_kv.group(1).strip()
                self.telemetry["model_loaded"] = True
                self.telemetry["stage"] = "ready"
            return "done"

        # Slots summary: [server] slots    slots 1 × up to 262144 ctx, others queue
        m_slots = re.search(r"\[server\]\s+slots\s+(.+)$", line)
        if m_slots:
            with self.lock:
                self.telemetry["slots_info"] = m_slots.group(1).strip()
                self.telemetry["model_loaded"] = True
                self.telemetry["stage"] = "ready"
            return "done"

        if "[server] error:" in low or "unicodeencodeerror" in low or "traceback" in low:
            with self.lock:
                self.telemetry["last_error"] = line.strip()
            return "error"

        if "warning:" in low:
            return "warn"

        # Prompt read: [server] s1 read  pp=72625/108504 7530t/s 10s
        m_read = re.search(r"\b(s\d+)\s+read\s+pp=(\d+)/(\d+)\s+([\d.]+)t/s", line)
        if m_read:
            slot = m_read.group(1)
            with self.lock:
                req = self._get_or_create_active_req(slot)
                req["phase"] = "prefill"
                req["pp_total"] = int(m_read.group(3))
                req["pp_tps"] = float(m_read.group(4))
                self.telemetry["stage"] = "prefill"
                self.telemetry["last_pp_tps"] = float(m_read.group(4))
            return "info"

        # Live decode: [server] live | s1 tg=1601/32000 265.8t/s | total 266t/s
        m_live = re.search(
            r"live\s*\|\s*(s\d+)\s+tg=(\d+)/(\d+)(?:\s+([\d.]+)t/s)?.*?total\s+([\d.]+)t/s",
            line,
        )
        if m_live:
            slot = m_live.group(1)
            tps = float(m_live.group(4) or m_live.group(5))
            with self.lock:
                req = self._get_or_create_active_req(slot)
                req["phase"] = "decoding"
                req["tg"] = int(m_live.group(2))
                req["tg_cap"] = int(m_live.group(3))
                req["tg_tps"] = tps
                self.telemetry["stage"] = "decoding"
                self.telemetry["live_tps"] = tps
            return "live"

        # Done line: [server] s1 done  pp=44/0c 0.3s  tg=226 184.0t/s acc=64% dl=1.7  ttft=0.3s  end=stop  hit=100.0%  pcie=0.1%
        if " done " in line and "pp=" in line:
            m_slot = re.search(r"\b(s\d+)\s+done\b", line)
            slot = m_slot.group(1) if m_slot else "s1"
            with self.lock:
                req = self._get_or_create_active_req(slot)
                m_pp = re.search(r"pp=(\d+)/(\d+)c(?:\s+([\d.]+)s)?(?:\s+([\d.]+)t/s)?", line)
                if m_pp:
                    req["pp_total"] = int(m_pp.group(1))
                    req["pp_cached"] = int(m_pp.group(2))
                    if m_pp.group(3):
                        req["prompt_ms"] = round(float(m_pp.group(3)) * 1000.0, 1)
                    if m_pp.group(4):
                        req["pp_tps"] = float(m_pp.group(4))
                        self.telemetry["last_pp_tps"] = float(m_pp.group(4))
                    if req["pp_total"] > 0:
                        req["cache_hit_pct"] = round(
                            (req["pp_cached"] / req["pp_total"]) * 100.0, 1
                        )
                m_tg = re.search(r"tg=(\d+)(?:\s+([\d.]+)t/s)?", line)
                if m_tg:
                    req["tg"] = int(m_tg.group(1))
                    if m_tg.group(2):
                        req["tg_tps"] = float(m_tg.group(2))
                        self.telemetry["last_tg_tps"] = float(m_tg.group(2))
                        self.telemetry["live_tps"] = float(m_tg.group(2))
                if req["tg"] > 0 and req["tg_tps"] > 0:
                    req["decode_ms"] = round((req["tg"] / req["tg_tps"]) * 1000.0, 1)
                if req["prompt_ms"] > 0 or req["decode_ms"] > 0:
                    req["duration_s"] = round((req["prompt_ms"] + req["decode_ms"]) / 1000.0, 2)
                m_acc = re.search(r"acc=(\d+)%", line)
                if m_acc:
                    req["acc_pct"] = int(m_acc.group(1))
                    self.telemetry["acc_pct"] = int(m_acc.group(1))
                m_dl = re.search(r"dl=([\d.]+)", line)
                if m_dl:
                    req["dl"] = float(m_dl.group(1))
                    self.telemetry["dl"] = float(m_dl.group(1))
                m_ttft = re.search(r"ttft=([\d.]+)s", line)
                if m_ttft:
                    req["ttft_s"] = float(m_ttft.group(1))
                    self.telemetry["ttft_sum"] += float(m_ttft.group(1))
                    self.telemetry["ttft_count"] += 1
                m_hit = re.search(r"hit=([\d.]+)%", line)
                if m_hit:
                    req["hit_pct"] = float(m_hit.group(1))
                    self.telemetry["hit_pct"] = float(m_hit.group(1))
                m_pcie = re.search(r"pcie=([\d.]+)%", line)
                if m_pcie:
                    req["pcie_pct"] = float(m_pcie.group(1))
                    self.telemetry["pcie_pct"] = float(m_pcie.group(1))
                m_end = re.search(r"end=(\w+)", line)
                end_reason = m_end.group(1) if m_end else "stop"
                req["end"] = end_reason

                self.telemetry["total_requests"] += 1
                self.telemetry["tokens_in"] += req["pp_total"]
                self.telemetry["tokens_out"] += req["tg"]

                if end_reason == "error":
                    req["status"] = "error"
                    req["phase"] = "failed"
                    req["error"] = self.telemetry["last_error"] or "Request failed"
                    self.telemetry["error_count"] += 1
                else:
                    req["status"] = "completed"
                    req["phase"] = end_reason

                self.active_by_slot.pop(slot, None)
                if not self.active_by_slot:
                    self.telemetry["stage"] = "ready"
            return "error" if end_reason == "error" else "done"

        return "info"

    def _read_output(self, proc: subprocess.Popen[str]) -> None:
        try:
            assert proc.stdout is not None
            for raw in iter(proc.stdout.readline, ""):
                if not raw:
                    break
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                lvl = self._parse_line(line)
                self._append_log(line, lvl)
        except Exception as exc:
            self._append_log(f"[studio] log reader stopped: {exc}", "warn")
        finally:
            code = proc.poll()
            with self.lock:
                if self.proc is proc:
                    self.proc = None
                    self.started_at = None
                    self.active_by_slot.clear()
                    self.telemetry["stage"] = "stopped"
                    self.telemetry["model_loaded"] = False
            self._append_log(f"[studio] basalt.exe exited (code={code})", "warn")

    @staticmethod
    def _metrics_indicates_busy(metrics: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(metrics, dict):
            return False
        live = metrics.get("live")
        if not isinstance(live, dict):
            return False
        if str(live.get("state") or "") in ("loading", "reading", "generating"):
            return True
        try:
            if int(live.get("queued") or 0) > 0:
                return True
        except (TypeError, ValueError):
            pass
        return False

    def _is_basalt_busy_locked(self) -> bool:
        if self.telemetry["stage"] in ("starting", "prefill", "decoding"):
            return True
        if self._metrics_indicates_busy(self._metrics_raw):
            return True
        if isinstance(self._slots_raw, list) and any(
            isinstance(s, dict) and s.get("is_processing") for s in self._slots_raw
        ):
            return True
        return False

    def _reset_energy_locked(self) -> None:
        self._energy_last_ts = None
        self._energy_gpu_wh = 0.0
        self._energy_wall_wh = 0.0
        self._energy_active_s = 0.0
        self._energy_samples = 0
        self._energy_gpu_w_sum = 0.0
        self._energy_wall_w_sum = 0.0

    def reset_energy(self) -> Dict[str, Any]:
        """Reset accumulated session energy and cost counters."""
        with self.lock:
            self._reset_energy_locked()
            snap_energy = self._compute_energy_snapshot(
                cfg=self.config,
                gpu_w=0.0,
                reachable=False,
                totals_prompt=0,
                totals_written=0,
                gpu_wh=0.0,
                wall_wh=0.0,
                active_s=0.0,
                samples=0,
                gpu_w_sum=0.0,
                wall_w_sum=0.0,
            )
        return {"ok": True, "energy": snap_energy}

    def _integrate_energy_sample_locked(
        self, power_w: float, now_ts: Optional[float] = None
    ) -> None:
        """Integrate NVML GPU board power into Wh using clamped dt (<=10s) for sleep safety."""
        if power_w <= 0.0:
            self._energy_last_ts = None
            return
        now = time.monotonic() if now_ts is None else float(now_ts)
        overhead_w = float(self.config.get("system_overhead_w", 65))
        psu_eff = max(0.50, min(1.00, float(self.config.get("psu_efficiency", 0.90))))
        wall_w = (power_w + overhead_w) / psu_eff

        self._energy_samples += 1
        self._energy_gpu_w_sum += power_w
        self._energy_wall_w_sum += wall_w

        if self._energy_last_ts is not None:
            raw_dt = now - self._energy_last_ts
            if raw_dt > 0.0:
                dt = min(10.0, raw_dt)
                self._energy_active_s += dt
                self._energy_gpu_wh += power_w * (dt / 3600.0)
                self._energy_wall_wh += wall_w * (dt / 3600.0)

        self._energy_last_ts = now

    @staticmethod
    def _compute_energy_snapshot(
        cfg: Dict[str, Any],
        gpu_w: float,
        reachable: bool,
        totals_prompt: int,
        totals_written: int,
        gpu_wh: float,
        wall_wh: float,
        active_s: float,
        samples: int,
        gpu_w_sum: float,
        wall_w_sum: float,
    ) -> Dict[str, Any]:
        overhead_w = int(cfg.get("system_overhead_w", 65))
        psu_eff = max(0.50, min(1.00, float(cfg.get("psu_efficiency", 0.90))))
        rate = max(0.0, float(cfg.get("electricity_rate_kwh", 0.15)))
        currency = str(cfg.get("electricity_currency") or "$").strip()[:4] or "$"

        live_gpu_w = round(float(gpu_w), 1) if (reachable and gpu_w > 0.0) else 0.0
        est_wall_w = round((live_gpu_w + overhead_w) / psu_eff, 1) if live_gpu_w > 0.0 else 0.0
        avg_gpu_w = round(gpu_w_sum / samples, 1) if samples > 0 else live_gpu_w
        avg_wall_w = round(wall_w_sum / samples, 1) if samples > 0 else est_wall_w

        est_wall_kwh = wall_wh / 1000.0
        est_cost = est_wall_kwh * rate
        est_cost_gpu_only = (gpu_wh / 1000.0) * rate
        total_tokens = max(0, int(totals_prompt or 0) + int(totals_written or 0))
        cost_per_million = (
            (est_cost / (total_tokens / 1_000_000.0))
            if (total_tokens > 0 and est_cost > 0.0)
            else 0.0
        )
        live_cost_per_hour = (est_wall_w / 1000.0) * rate if est_wall_w > 0.0 else 0.0
        has_power_data = bool((reachable and live_gpu_w > 0.0) or wall_wh > 0.0 or samples > 0)

        return {
            "gpu_w": live_gpu_w,
            "est_wall_w": est_wall_w,
            "avg_gpu_w": avg_gpu_w,
            "avg_wall_w": avg_wall_w,
            "gpu_wh": round(gpu_wh, 2),
            "est_wall_wh": round(wall_wh, 2),
            "est_wall_kwh": round(est_wall_kwh, 4),
            "active_seconds": int(round(active_s)),
            "rate_per_kwh": round(rate, 4),
            "currency": currency,
            "system_overhead_w": overhead_w,
            "psu_efficiency": round(psu_eff, 3),
            "est_cost": round(est_cost, 4),
            "est_cost_gpu_only": round(est_cost_gpu_only, 4),
            "cost_per_million_tokens": round(cost_per_million, 4),
            "total_tokens_counted": total_tokens,
            "live_cost_per_hour": round(live_cost_per_hour, 4),
            "has_power_data": has_power_data,
        }

    def _apply_metrics_gpu_locked(self, metrics: Dict[str, Any]) -> None:
        hw_m = metrics.get("hardware")
        if not isinstance(hw_m, dict):
            return
        gpus = hw_m.get("gpus")
        if not isinstance(gpus, list) or not gpus or not isinstance(gpus[0], dict):
            return
        g0 = gpus[0]
        used_b = int(g0.get("mem_used") or 0)
        tot_b = int(g0.get("mem_total") or 0)
        if tot_b > 0:
            used_mib = used_b // (1024 * 1024)
            tot_mib = tot_b // (1024 * 1024)
            self.gpu["vram_used_mib"] = used_mib
            self.gpu["vram_total_mib"] = tot_mib
            self.gpu["vram_free_mib"] = max(0, tot_mib - used_mib)
        if g0.get("util") is not None:
            self.gpu["util_pct"] = int(round(float(g0["util"])))
        if g0.get("temp") is not None:
            self.gpu["temp_c"] = int(round(float(g0["temp"])))
        if g0.get("power") is not None:
            self.gpu["power_w"] = round(float(g0["power"]), 1)
        self.gpu["ok"] = True

    def _record_speed_sample_locked(
        self,
        metrics: Dict[str, Any],
        slots: Optional[List[Dict[str, Any]]],
    ) -> None:
        now_i = int(time.time())
        live = metrics.get("live") if isinstance(metrics.get("live"), dict) else {}
        hist = metrics.get("history") if isinstance(metrics.get("history"), dict) else {}

        if not self._speed_seeded and not self.speed_history:
            tok_hist = hist.get("tok_s") if isinstance(hist.get("tok_s"), list) else []
            pp_hist = (
                hist.get("prefill_tok_s_mean")
                if isinstance(hist.get("prefill_tok_s_mean"), list)
                else []
            )
            tail_n = min(len(tok_hist), 39)
            if tail_n > 0:
                tok_slice = tok_hist[-tail_n:]
                pp_slice = pp_hist[-tail_n:] if len(pp_hist) >= tail_n else [0.0] * tail_n
                for idx, tv in enumerate(tok_slice):
                    pv = pp_slice[idx] if idx < len(pp_slice) else 0.0
                    self.speed_history.append(
                        {
                            "ts": now_i - (tail_n - idx) * 2,
                            "decode_tps": round(float(tv or 0.0), 1),
                            "prefill_tps": round(float(pv or 0.0), 1),
                            "queued": 0,
                        }
                    )
            self._speed_seeded = True

        active_slot_tps = [
            float(s.get("tok_s") or 0.0)
            for s in (slots or [])
            if isinstance(s, dict) and s.get("is_processing") and float(s.get("tok_s") or 0.0) > 0
        ]
        dec_tps = 0.0
        if active_slot_tps:
            dec_tps = sum(active_slot_tps)
        elif float(live.get("tok_s") or 0.0) > 0:
            dec_tps = float(live["tok_s"])

        pp_tps = float(live.get("prefill_tok_s_mean") or 0.0)
        if pp_tps <= 0 and isinstance(hist.get("prefill_tok_s_mean"), list) and hist["prefill_tok_s_mean"]:
            pp_tps = float(hist["prefill_tok_s_mean"][-1] or 0.0)
        if pp_tps <= 0:
            pp_tps = float(self.telemetry.get("last_pp_tps") or 0.0)

        queued = int(live.get("queued") or 0)
        self.speed_history.append(
            {
                "ts": now_i,
                "decode_tps": round(dec_tps, 1),
                "prefill_tps": round(pp_tps, 1),
                "queued": queued,
            }
        )

    @staticmethod
    def _pick_active_slot(slots: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
        if not isinstance(slots, list) or not slots:
            return None
        for s in slots:
            if isinstance(s, dict) and s.get("is_processing"):
                return s
        return slots[0] if isinstance(slots[0], dict) else None

    def _gpu_poll_loop(self) -> None:
        while not self._stop_threads:
            time.sleep(8.0)
            if self._stop_threads:
                break
            with self.lock:
                busy = self._is_basalt_busy_locked()
                models_dir = get_models_dir(self.config.get("engine_dir"))
            if busy:
                with self.lock:
                    self.gpu["polling_paused"] = True
                continue
            hw = detect_hardware(models_dir=models_dir, skip_nvidia_smi=False)
            with self.lock:
                self.hardware = hw
                self.gpu = self._gpu_dict_from_hw(hw, paused=False)

    def _health_poll_loop(self) -> None:
        while not self._stop_threads:
            with self.lock:
                port = int(self.config.get("port", 8080))
                need_props = self._props_raw is None or self._props_port != port
            managed = self.is_running()
            alive = False
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.8) as resp:
                    alive = resp.status < 500
            except Exception:
                alive = False

            metrics_data = None
            slots_data = None
            props_data = None
            if alive:
                base = f"http://127.0.0.1:{port}"
                m_raw = _fetch_json(f"{base}/metrics", timeout=0.8)
                if isinstance(m_raw, dict):
                    metrics_data = m_raw
                s_raw = _fetch_json(f"{base}/slots", timeout=0.8)
                if isinstance(s_raw, list):
                    slots_data = s_raw
                if need_props:
                    p_raw = _fetch_json(f"{base}/props", timeout=0.8)
                    if isinstance(p_raw, dict):
                        props_data = p_raw

            with self.lock:
                self.external_running = (not managed) and alive
                if alive:
                    if metrics_data is not None:
                        self._metrics_raw = metrics_data
                        self._apply_metrics_gpu_locked(metrics_data)
                        self._record_speed_sample_locked(metrics_data, slots_data)
                        hw_m = metrics_data.get("hardware")
                        gpus_m = hw_m.get("gpus") if isinstance(hw_m, dict) else None
                        p_w = (
                            float(gpus_m[0].get("power") or 0.0)
                            if (isinstance(gpus_m, list) and gpus_m and isinstance(gpus_m[0], dict))
                            else 0.0
                        )
                        self._integrate_energy_sample_locked(p_w)
                    if slots_data is not None:
                        self._slots_raw = slots_data
                        s0 = self._pick_active_slot(slots_data)
                        if s0:
                            cu = int(s0.get("ctx_used") or 0)
                            if cu > 0:
                                self._last_ctx_used = cu
                    if props_data is not None:
                        self._props_raw = props_data
                        self._props_port = port
                    if (
                        managed
                        and self.telemetry["stage"] == "starting"
                        and self.telemetry["model_loaded"]
                    ):
                        self.telemetry["stage"] = "ready"
                else:
                    self._metrics_raw = None
                    self._slots_raw = None
                    self._props_raw = None
                    self._props_port = -1
                    self._last_ctx_used = 0
                    self._speed_seeded = False
                    self._energy_last_ts = None
            time.sleep(2.0)

    def refresh_hardware(self, force_gpu_poll: bool = True) -> Dict[str, Any]:
        """Return fresh hardware details, skipping nvidia-smi if inference is active."""
        with self.lock:
            busy = self._is_basalt_busy_locked()
            models_dir = get_models_dir(self.config.get("engine_dir"))
        skip_smi = (not force_gpu_poll) or busy
        hw = detect_hardware(models_dir=models_dir, skip_nvidia_smi=skip_smi)
        with self.lock:
            self.hardware = hw
            self.gpu = self._gpu_dict_from_hw(hw, paused=skip_smi)
            if isinstance(self._metrics_raw, dict):
                self._apply_metrics_gpu_locked(self._metrics_raw)
        return hw

    def list_models(self) -> List[Dict[str, Any]]:
        """List local .basalt models in the linked engine's models/ folder."""
        with self.lock:
            engine_dir = self.config.get("engine_dir", "")
        models_dir = get_models_dir(engine_dir)
        if not models_dir or not models_dir.is_dir():
            return []
        items: List[Dict[str, Any]] = []
        for p in sorted(models_dir.glob("*.basalt")):
            try:
                size_bytes = p.stat().st_size
            except OSError:
                size_bytes = 0
            items.append(
                {
                    "name": p.name,
                    "size_bytes": size_bytes,
                    "size_gib": round(size_bytes / (1024.0 ** 3), 2),
                    "quant": parse_quant_label(p.name),
                }
            )
        return items

    def update_config(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        """Merge and persist configuration changes."""
        with self.lock:
            merged = dict(self.config)
            merged.update(patch)
            self.config = save_config(merged)
            return dict(self.config)

    def link_engine(self, engine_dir: str) -> Dict[str, Any]:
        """Validate and link an existing Basalt engine directory."""
        clean = str(Path(engine_dir).resolve()) if engine_dir else ""
        if not is_valid_engine_dir(clean):
            return {"ok": False, "error": f"bin/basalt(.exe) not found inside: {engine_dir}"}
        cfg = self.update_config({"engine_dir": clean})
        models = self.list_models()
        if models and not any(m["name"] == cfg.get("model") for m in models):
            cfg = self.update_config({"model": models[0]["name"]})
        self.refresh_hardware(force_gpu_poll=False)
        return {"ok": True, "engine_dir": cfg["engine_dir"], "models": models}

    def apply_workload_mode(self, mode: str, reload_if_running: bool = False) -> Dict[str, Any]:
        """Compute and save hardware-optimal flags for *mode*, optionally reloading."""
        hw = self.refresh_hardware(force_gpu_poll=False)
        with self.lock:
            selected_model = self.config.get("model")
            ultra_model = str(self.config.get("ultracode_model") or "claude-opus-5-5")
        rec = recommend_flags(mode, hw, selected_model=selected_model, ultracode_model=ultra_model)
        patch = {"workload_mode": rec["mode"], **rec["flags"]}
        new_cfg = self.update_config(patch)
        restarted = False
        if reload_if_running and self.is_running():
            res = self.restart()
            restarted = bool(res.get("ok"))
        return {"ok": True, "recommendation": rec, "config": new_cfg, "restarted": restarted}

    def apply_autofix(self, fix_id: str, reload_if_running: bool = True) -> Dict[str, Any]:
        """Apply a 1-click Learn & Fix remediation."""
        with self.lock:
            current = dict(self.config)
            hw = dict(self.hardware)
        patch: Dict[str, Any] = {}
        msg = ""

        if fix_id in ("kv_no_room", "elastic_kv"):
            rec = recommend_flags("claude_balanced", hw, selected_model=current.get("model"))
            patch = {
                "workload_mode": "claude_balanced",
                "max_running": 1,
                "max_context": min(int(current.get("max_context", 262144)), rec["flags"]["max_context"]),
                "kv": "int8",
                "vram_elastic": True,
                "vram_reserve_mib": max(int(current.get("vram_reserve_mib", 2048)), 2048),
            }
            msg = "Set single slot (--max-running 1) with --vram-elastic, --kv int8, and >=2048 MiB VRAM reserve."
        elif fix_id == "context_overflow":
            patch = {"fit_max_tokens": True}
            msg = "Enabled --fit-max-tokens so oversized client max_tokens clamps cleanly to remaining context."
        elif fix_id == "vision_400":
            patch = {"vision": "dynamic"}
            msg = "Enabled --vision dynamic (0 MiB idle VRAM; loads image encoder on demand)."
        elif fix_id == "wddm_paging":
            patch = {
                "kv": "int8",
                "vram_reserve_mib": max(int(current.get("vram_reserve_mib", 2048)), 2048),
                "resident_experts": False,
            }
            if int(current.get("max_context", 262144)) > 262144:
                patch["max_context"] = 262144
            msg = "Applied --kv int8 and --vram-reserve-mib >= 2048 to prevent WDDM VRAM paging."
        elif fix_id == "cp874_utf8":
            msg = "PYTHONUTF8=1 and PYTHONIOENCODING=utf-8 are enforced on every spawned server."
        else:
            return {"ok": False, "error": f"Unknown fix id: {fix_id}"}

        new_cfg = self.update_config(patch) if patch else current
        with self.lock:
            self.detected_issues.pop(fix_id, None)
        restarted = False
        if reload_if_running and self.is_running():
            res = self.restart()
            restarted = bool(res.get("ok"))
        return {"ok": True, "message": msg, "config": new_cfg, "restarted": restarted}

    def is_running(self) -> bool:
        """Return True while the managed basalt.exe subprocess is alive."""
        with self.lock:
            return self.proc is not None and self.proc.poll() is None

    def is_inference_busy(self) -> bool:
        """Return True if Basalt is currently starting, prefilling, decoding, or has queued requests."""
        with self.lock:
            if len(self.active_by_slot) > 0:
                return True
            return self._is_basalt_busy_locked()

    def start(self, new_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Launch basalt.exe with UTF-8 enforced and telemetry streaming."""
        if new_cfg:
            self.update_config(new_cfg)

        if self.is_running():
            return {"ok": False, "error": "Server is already running. Click Reload to apply changes."}

        with self.lock:
            cfg = dict(self.config)

        engine_dir = str(cfg.get("engine_dir") or "").strip()
        if not is_valid_engine_dir(engine_dir):
            return {"ok": False, "error": "Basalt engine is not linked yet. Open Engine Setup Wizard."}

        cmd = build_command(cfg)
        model_path = Path(cmd[2])
        if not model_path.is_file():
            return {"ok": False, "error": f"Model not found: {model_path}"}

        with self.lock:
            self.active_by_slot.clear()
            self.detected_issues.clear()
            self.telemetry = self._empty_telemetry()
            self.telemetry["stage"] = "starting"
            self.gpu["polling_paused"] = True
            self._metrics_raw = None
            self._slots_raw = None
            self._props_raw = None
            self._props_port = -1
            self._last_ctx_used = 0
            self.speed_history.clear()
            self._speed_seeded = False
            self._reset_energy_locked()

        # Enforce UTF-8 so Basalt's Python HTTP server never hits cp874 UnicodeEncodeError
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        self._append_log("[studio] Launching: " + subprocess.list2cmdline(cmd), "done")

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=engine_dir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            )
        except Exception as exc:
            with self.lock:
                self.telemetry["stage"] = "stopped"
                self.gpu["polling_paused"] = False
            self._append_log(f"[studio] Launch failed: {exc}", "error")
            return {"ok": False, "error": str(exc)}

        with self.lock:
            self.proc = proc
            self.started_at = time.time()

        threading.Thread(target=self._read_output, args=(proc,), daemon=True).start()
        return {"ok": True, "pid": proc.pid}

    def stop(self) -> Dict[str, Any]:
        """Terminate the managed basalt.exe process tree cleanly."""
        with self.lock:
            proc = self.proc
        if proc is None or proc.poll() is not None:
            with self.lock:
                self.proc = None
                self.started_at = None
                self.active_by_slot.clear()
                self.telemetry["stage"] = "stopped"
                self.telemetry["model_loaded"] = False
                self.gpu["polling_paused"] = False
            return {"ok": True}

        pid = proc.pid
        self._append_log(f"[studio] Stopping basalt.exe (PID {pid})...", "warn")
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=6,
                    creationflags=CREATE_NO_WINDOW,
                )
            else:
                proc.terminate()
                proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

        with self.lock:
            self.proc = None
            self.started_at = None
            self.active_by_slot.clear()
            self.telemetry["stage"] = "stopped"
            self.telemetry["model_loaded"] = False
            self.gpu["polling_paused"] = False
            self._metrics_raw = None
            self._slots_raw = None
            self._props_raw = None
            self._props_port = -1
            self._last_ctx_used = 0
            self.speed_history.clear()
            self._speed_seeded = False
            self._reset_energy_locked()
        return {"ok": True}

    def restart(self, new_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Stop the active engine, wait briefly for VRAM release, and relaunch."""
        self.stop()
        time.sleep(0.8)
        return self.start(new_cfg)

    def clear_logs(self) -> None:
        with self.lock:
            self.logs.clear()

    def clear_requests(self) -> None:
        with self.lock:
            self.requests.clear()
            self.active_by_slot.clear()
            self.telemetry["total_requests"] = 0
            self.telemetry["error_count"] = 0
            self.telemetry["ttft_sum"] = 0.0
            self.telemetry["ttft_count"] = 0
            self.telemetry["tokens_in"] = 0
            self.telemetry["tokens_out"] = 0
            self._reset_energy_locked()

    def test_api(self) -> Dict[str, Any]:
        """Check local Basalt API latency via GET /v1/models."""
        with self.lock:
            port = int(self.config.get("port", 8080))
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                ms = round((time.perf_counter() - t0) * 1000, 1)
                return {"ok": True, "latency_ms": ms, "models": data}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @staticmethod
    def _requests_from_metrics(metrics: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw_reqs = metrics.get("requests")
        if not isinstance(raw_reqs, list):
            return []
        out: List[Dict[str, Any]] = []
        for idx, r in enumerate(raw_reqs):
            if not isinstance(r, dict):
                continue
            pp_tot = int(r.get("prompt_tokens") or 0)
            pp_cached = int(r.get("reused") or 0)
            pp_ms = round(float(r.get("prompt_ms") or 0.0), 1)
            pp_tps = round(max(0, pp_tot - pp_cached) / (pp_ms / 1000.0), 1) if pp_ms > 0 else 0.0
            tg = int(r.get("output_tokens") or 0)
            tg_tps = round(float(r.get("decode_tok_s") or 0.0), 1)
            dec_ms = round((tg / tg_tps) * 1000.0, 1) if (tg > 0 and tg_tps > 0) else 0.0
            offered = int(r.get("drafts_offered") or 0)
            accepted = int(r.get("drafts_accepted") or 0)
            acc_pct = int(round((accepted / offered) * 100.0)) if offered > 0 else 0
            finish = str(r.get("finish") or "stop")
            ts_val = r.get("time")
            ts_str = (
                time.strftime("%H:%M:%S", time.localtime(float(ts_val)))
                if isinstance(ts_val, (int, float))
                else ""
            )
            hit_r = float(r.get("hit_rate") or 0.0)
            pcie_r = float(r.get("pcie_share") or 0.0)
            out.append(
                {
                    "id": str(r.get("id") or f"m_{idx}"),
                    "ts": ts_str,
                    "slot": f"s{int(r.get('slot') or 0) + 1}",
                    "status": "error" if finish == "error" else "completed",
                    "phase": finish,
                    "pp_total": pp_tot,
                    "pp_cached": pp_cached,
                    "pp_tps": pp_tps,
                    "tg": tg,
                    "tg_cap": 0,
                    "tg_tps": tg_tps,
                    "ttft_s": round(float(r.get("ttft_s") or 0.0), 2),
                    "acc_pct": acc_pct,
                    "dl": round(float(r.get("draft_len") or 0.0), 2),
                    "hit_pct": round(hit_r * 100.0 if hit_r <= 1.0 else hit_r, 1),
                    "pcie_pct": round(pcie_r * 100.0 if pcie_r <= 1.0 else pcie_r, 1),
                    "prompt_ms": pp_ms,
                    "decode_ms": dec_ms,
                    "duration_s": round(float(r.get("duration_s") or 0.0), 2),
                    "cache_hit_pct": round((pp_cached / pp_tot) * 100.0, 1) if pp_tot > 0 else 0.0,
                    "end": finish,
                    "error": "",
                }
            )
        return out

    def _build_api_metrics_from_state(
        self,
        cfg_copy: Dict[str, Any],
        tel_copy: Dict[str, Any],
        gpu_copy: Dict[str, Any],
        metrics: Optional[Dict[str, Any]],
        slots: Optional[List[Dict[str, Any]]],
        props: Optional[Dict[str, Any]],
        speed_hist: List[Dict[str, Any]],
        last_ctx_used: int,
        energy_acc: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        reachable = isinstance(metrics, dict)
        live = (metrics.get("live") or {}) if reachable else {}
        engine_info = (metrics.get("engine") or {}) if reachable else {}
        tot = (metrics.get("totals") or {}) if reachable else {}
        best = (metrics.get("best") or {}) if reachable else {}
        props_d = props if isinstance(props, dict) else {}
        s0 = self._pick_active_slot(slots) if reachable else None

        max_ctx = int(
            engine_info.get("max_context")
            or (props_d.get("default_generation_settings") or {}).get("n_ctx")
            or cfg_copy.get("max_context", 262144)
        )
        total_slots = int(
            props_d.get("total_slots")
            or engine_info.get("batch_slots")
            or (live.get("slots") or {}).get("total")
            or cfg_copy.get("max_running", 1)
        )

        if reachable:
            raw_state = str(live.get("state") or "idle")
            live_state = raw_state if raw_state in ("generating", "reading", "idle", "loading") else "idle"
        else:
            live_state = "stopped"

        phase = str(live.get("phase") or "") if reachable else ""
        if isinstance(slots, list) and reachable:
            running_slots = sum(1 for s in slots if isinstance(s, dict) and s.get("is_processing"))
        else:
            running_slots = 1 if live_state in ("reading", "generating") else 0

        queued_count = int(live.get("queued") or 0) if reachable else 0
        raw_queue = live.get("queue") if (reachable and isinstance(live.get("queue"), list)) else []
        queue_out = [
            {
                "prompt_tokens": int(q.get("prompt_tokens") or 0),
                "waited_s": round(float(q.get("waited_s") or 0.0), 1),
            }
            for q in raw_queue
            if isinstance(q, dict)
        ]

        # Active slot from /slots (avoids /metrics queued-request prompt_tokens quirk)
        s0_prompt = int((s0 or {}).get("prompt_tokens") or 0)
        s0_state = str((s0 or {}).get("state") or "idle")
        s0_prefill_done = (
            int(s0["prefill_done"])
            if (s0 and s0.get("prefill_done") is not None)
            else (s0_prompt if s0_state == "decoding" else 0)
        )
        s0_gen = int((s0 or {}).get("generated") or 0)
        s0_max_tok = int((s0 or {}).get("max_tokens") or 0)
        s0_ctx_used = int((s0 or {}).get("ctx_used") or (s0_prompt + s0_gen))
        s0_tok_s = round(float((s0 or {}).get("tok_s") or 0.0), 1)
        s0_reused = int((s0 or {}).get("reused") or 0)

        hist_d = (metrics.get("history") or {}) if reachable else {}
        pp_tps_val = float(live.get("prefill_tok_s_mean") or 0.0)
        if pp_tps_val <= 0 and isinstance(hist_d.get("prefill_tok_s_mean"), list) and hist_d["prefill_tok_s_mean"]:
            pp_tps_val = float(hist_d["prefill_tok_s_mean"][-1] or 0.0)
        if pp_tps_val <= 0:
            pp_tps_val = float(tel_copy.get("last_pp_tps") or 0.0)

        active_slot = {
            "id": int((s0 or {}).get("id") or 0),
            "prompt_tokens": s0_prompt,
            "prefill_done": s0_prefill_done,
            "generated": s0_gen,
            "max_tokens": s0_max_tok,
            "ctx_used": s0_ctx_used,
            "tok_s": s0_tok_s,
            "prefill_tps": round(pp_tps_val, 1),
            "state": s0_state,
            "reused": s0_reused,
        }

        active_slots: List[Dict[str, Any]] = []
        if isinstance(slots, list):
            for idx, sl in enumerate(slots):
                if not isinstance(sl, dict) or not sl.get("is_processing"):
                    continue
                sl_prompt = int(sl.get("prompt_tokens") or 0)
                sl_state = str(sl.get("state") or "decoding")
                sl_gen = int(sl.get("generated") or 0)
                sl_prefill = (
                    int(sl["prefill_done"])
                    if sl.get("prefill_done") is not None
                    else (sl_prompt if sl_state == "decoding" else 0)
                )
                active_slots.append(
                    {
                        "id": int(sl.get("id") if sl.get("id") is not None else idx),
                        "prompt_tokens": sl_prompt,
                        "prefill_done": sl_prefill,
                        "generated": sl_gen,
                        "max_tokens": int(sl.get("max_tokens") or 0),
                        "ctx_used": int(sl.get("ctx_used") or (sl_prompt + sl_gen)),
                        "tok_s": round(float(sl.get("tok_s") or 0.0), 1),
                        "state": sl_state,
                        "reused": int(sl.get("reused") or 0),
                    }
                )
        total_decode_tps = round(sum(float(s["tok_s"]) for s in active_slots if float(s["tok_s"]) > 0), 1)
        if total_decode_tps <= 0 and float(live.get("tok_s") or 0.0) > 0:
            total_decode_tps = round(float(live["tok_s"]), 1)
        if total_decode_tps <= 0:
            total_decode_tps = s0_tok_s

        ctx_used = s0_ctx_used if s0_ctx_used > 0 else (last_ctx_used if reachable else 0)
        auto_compact = _auto_compact_window(max_ctx)
        fill_pct = round((ctx_used / max_ctx) * 100.0, 1) if max_ctx > 0 else 0.0

        # Experts split & hit rate
        vram_slots = int(engine_info.get("expert_slots") or 0)
        exp_total = int(engine_info.get("expert_total") or 0)
        vram_pct = round((vram_slots / exp_total) * 100.0, 1) if exp_total > 0 else 0.0
        req0 = (
            metrics["requests"][0]
            if (reachable and isinstance(metrics.get("requests"), list) and metrics["requests"])
            else {}
        )
        s0_hit_vram = ((s0 or {}).get("hit") or {}).get("vram") if isinstance((s0 or {}).get("hit"), dict) else None
        if s0_hit_vram is not None:
            hv = float(s0_hit_vram)
            hit_pct = round(hv * 100.0 if hv <= 1.0 else hv, 1)
        elif isinstance(req0, dict) and req0.get("hit_rate") is not None:
            hr = float(req0["hit_rate"])
            hit_pct = round(hr * 100.0 if hr <= 1.0 else hr, 1)
        else:
            hit_pct = round(float(tel_copy.get("hit_pct") or 0.0), 1)

        if isinstance(req0, dict) and req0.get("pcie_share") is not None:
            ps = float(req0["pcie_share"])
            pcie_pct = round(ps * 100.0 if ps <= 1.0 else ps, 1)
        else:
            pcie_pct = round(float(tel_copy.get("pcie_pct") or 0.0), 1)

        experts = {
            "vram_slots": vram_slots,
            "total_slots": exp_total,
            "vram_pct": vram_pct,
            "vram_mib": int(engine_info.get("expert_cache_mib") or 0),
            "ram_mib": int(engine_info.get("ram_experts_mib") or 0),
            "hit_pct": hit_pct,
            "pcie_pct": pcie_pct,
        }

        kv_type = str(engine_info.get("kv") or cfg_copy.get("kv") or "int8")
        kv_info = str(tel_copy.get("kv_info") or "")
        if not kv_info and reachable:
            kv_info = f"{kv_type} slots={total_slots}x{max_ctx}"

        # Live GPU stats from NVML inside Basalt /metrics (fallback to cached gpu_copy)
        hw_m = (metrics.get("hardware") or {}) if reachable else {}
        g0 = (
            hw_m["gpus"][0]
            if (isinstance(hw_m.get("gpus"), list) and hw_m["gpus"] and isinstance(hw_m["gpus"][0], dict))
            else None
        )
        if g0 is not None:
            gpu_live = {
                "util_pct": int(round(float(g0.get("util") or 0))),
                "temp_c": int(round(float(g0.get("temp") or 0))),
                "power_w": round(float(g0.get("power") or 0.0), 1),
                "power_limit_w": round(float(g0.get("power_limit") or 0.0), 1),
                "vram_used_mib": int(g0.get("mem_used") or 0) // (1024 * 1024),
                "vram_total_mib": int(g0.get("mem_total") or 0) // (1024 * 1024),
                "throttle": str(g0.get("throttle") or ""),
            }
        else:
            gpu_live = {
                "util_pct": int(gpu_copy.get("util_pct") or 0),
                "temp_c": int(gpu_copy.get("temp_c") or 0),
                "power_w": round(float(gpu_copy.get("power_w") or 0.0), 1),
                "power_limit_w": 0.0,
                "vram_used_mib": int(gpu_copy.get("vram_used_mib") or 0),
                "vram_total_mib": int(gpu_copy.get("vram_total_mib") or 0),
                "throttle": "",
            }

        # Cumulative totals
        t_reqs = int(tot.get("requests") or tel_copy.get("total_requests") or 0)
        t_prompt = int(tot.get("prompt") or tel_copy.get("tokens_in") or 0)
        t_reused = int(tot.get("reused") or 0)
        t_written = int(tot.get("written") or tel_copy.get("tokens_out") or 0)
        t_p_ms = round(float(tot.get("prompt_ms") or 0.0), 1)
        t_d_ms = round(float(tot.get("decode_ms") or 0.0), 1)
        totals_out = {
            "requests": t_reqs,
            "prompt": t_prompt,
            "reused": t_reused,
            "cache_hit_pct": round((t_reused / t_prompt) * 100.0, 1) if t_prompt > 0 else 0.0,
            "written": t_written,
            "errors": int(tel_copy.get("error_count") or 0),
            "prompt_ms": t_p_ms,
            "decode_ms": t_d_ms,
            "avg_decode_tps": round(t_written / (t_d_ms / 1000.0), 1) if t_d_ms > 0 else 0.0,
            "avg_prefill_tps": round(max(0, t_prompt - t_reused) / (t_p_ms / 1000.0), 1)
            if t_p_ms > 0
            else 0.0,
        }

        best_dec = best.get("decode") if isinstance(best.get("decode"), dict) else {}
        best_pre = best.get("prefill") if isinstance(best.get("prefill"), dict) else {}
        best_out = {
            "decode_tps": round(float(best_dec.get("tok_s") or 0.0), 1),
            "prefill_tps": round(float(best_pre.get("tok_s") or 0.0), 1),
        }

        basalt_meta = props_d.get("basalt") if isinstance(props_d.get("basalt"), dict) else {}
        modalities = props_d.get("modalities") if isinstance(props_d.get("modalities"), dict) else {}
        props_out = {
            "version": str(basalt_meta.get("version") or engine_info.get("version") or ""),
            "model_alias": str(
                props_d.get("model_alias") or engine_info.get("model") or cfg_copy.get("alias") or ""
            ),
            "vision": bool(modalities.get("vision", False)),
            "capabilities": list(basalt_meta.get("capabilities") or []),
        }

        acc = energy_acc or {}
        energy_out = self._compute_energy_snapshot(
            cfg=cfg_copy,
            gpu_w=float(gpu_live.get("power_w") or 0.0),
            reachable=reachable,
            totals_prompt=t_prompt,
            totals_written=t_written,
            gpu_wh=float(acc.get("gpu_wh") or 0.0),
            wall_wh=float(acc.get("wall_wh") or 0.0),
            active_s=float(acc.get("active_s") or 0.0),
            samples=int(acc.get("samples") or 0),
            gpu_w_sum=float(acc.get("gpu_w_sum") or 0.0),
            wall_w_sum=float(acc.get("wall_w_sum") or 0.0),
        )

        return {
            "reachable": reachable,
            "live_state": live_state,
            "phase": phase,
            "running_slots": running_slots,
            "total_slots": total_slots,
            "queued_count": queued_count,
            "queue": queue_out,
            "active_slot": active_slot,
            "active_slots": active_slots,
            "total_decode_tps": total_decode_tps,
            "context": {
                "used": ctx_used,
                "max": max_ctx,
                "auto_compact_window": auto_compact,
                "fill_pct": fill_pct,
            },
            "experts": experts,
            "kv": {
                "type": kv_type,
                "info": kv_info,
                "max_context": max_ctx,
            },
            "gpu_live": gpu_live,
            "energy": energy_out,
            "totals": totals_out,
            "best": best_out,
            "speed_history": speed_hist,
            "props": props_out,
        }

    def get_api_metrics(self) -> Dict[str, Any]:
        """Return a thread-safe api_metrics snapshot for internal consumers."""
        with self.lock:
            cfg_copy = dict(self.config)
            tel_copy = dict(self.telemetry)
            gpu_copy = dict(self.gpu)
            metrics = self._metrics_raw
            slots = self._slots_raw
            props = self._props_raw
            speed_hist = list(self.speed_history)
            last_ctx = self._last_ctx_used
            energy_acc = {
                "gpu_wh": self._energy_gpu_wh,
                "wall_wh": self._energy_wall_wh,
                "active_s": self._energy_active_s,
                "samples": self._energy_samples,
                "gpu_w_sum": self._energy_gpu_w_sum,
                "wall_w_sum": self._energy_wall_w_sum,
            }
        return self._build_api_metrics_from_state(
            cfg_copy, tel_copy, gpu_copy, metrics, slots, props, speed_hist, last_ctx, energy_acc
        )

    def snapshot(self) -> Dict[str, Any]:
        """Return a thread-safe full status snapshot for the UI."""
        with self.lock:
            running = self.proc is not None and self.proc.poll() is None
            uptime = int(time.time() - self.started_at) if (running and self.started_at) else 0
            cfg_copy = dict(self.config)
            hw_copy = dict(self.hardware)
            avg_ttft = (
                round(self.telemetry["ttft_sum"] / self.telemetry["ttft_count"], 2)
                if self.telemetry["ttft_count"] > 0
                else None
            )
            tel_copy = dict(self.telemetry)
            gpu_copy = dict(self.gpu)
            reqs_copy = list(self.requests)
            logs_copy = list(self.logs)
            issues_copy = dict(self.detected_issues)
            ext_running = self.external_running
            in_flight = len(self.active_by_slot)
            metrics = self._metrics_raw
            slots = self._slots_raw
            props = self._props_raw
            speed_hist = list(self.speed_history)
            last_ctx = self._last_ctx_used
            energy_acc = {
                "gpu_wh": self._energy_gpu_wh,
                "wall_wh": self._energy_wall_wh,
                "active_s": self._energy_active_s,
                "samples": self._energy_samples,
                "gpu_w_sum": self._energy_gpu_w_sum,
                "wall_w_sum": self._energy_wall_w_sum,
            }

        api_metrics = self._build_api_metrics_from_state(
            cfg_copy, tel_copy, gpu_copy, metrics, slots, props, speed_hist, last_ctx, energy_acc
        )

        # When attached to an externally-started Basalt server, populate requests from /metrics
        if not reqs_copy and ext_running and isinstance(metrics, dict):
            reqs_copy = self._requests_from_metrics(metrics)

        rec = recommend_flags(
            cfg_copy.get("workload_mode", "claude_balanced"),
            hw_copy,
            selected_model=cfg_copy.get("model"),
            ultracode_model=str(cfg_copy.get("ultracode_model") or "claude-opus-5-5"),
        )
        rec_flags = rec["flags"]
        mode_differs = any(
            str(cfg_copy.get(k)) != str(rec_flags.get(k)) for k in rec_flags
        )

        return {
            "running": running,
            "external_running": ext_running,
            "pid": self.proc.pid if (running and self.proc is not None) else None,
            "uptime_s": uptime,
            "engine_linked": is_valid_engine_dir(cfg_copy.get("engine_dir")),
            "config": cfg_copy,
            "command": format_cli_preview(cfg_copy),
            "models": self.list_models(),
            "gpu": gpu_copy,
            "hardware": hw_copy,
            "active_recommendation": rec,
            "mode_differs_from_config": mode_differs,
            "in_flight": in_flight if running else api_metrics["running_slots"],
            "avg_ttft_s": avg_ttft,
            "telemetry": tel_copy,
            "api_metrics": api_metrics,
            "energy": api_metrics["energy"],
            "requests": reqs_copy,
            "logs": logs_copy,
            "detected_issues": issues_copy,
        }
