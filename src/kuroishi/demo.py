"""Interactive --demo mode with mock Blackwell telemetry and synthetic Claude Code sessions.

Lets anyone on macOS, Linux, or Windows (even without an NVIDIA Blackwell GPU)
launch `kuroishi --demo` and explore the full 3-pane Agent Sessions monitor,
5-step Guided Setup Wizard, live hardware warnings, and electricity tracker.
"""

from __future__ import annotations

import atexit
import json
import math
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


def is_demo_mode() -> bool:
    """Return True when Kuroishi Studio is running in interactive --demo mode."""
    return os.environ.get("KUROISHI_DEMO_MODE", "").strip() == "1"


def demo_hardware(now: Optional[float] = None) -> Dict[str, Any]:
    """Return a realistic simulated NVIDIA RTX 5090 Laptop (Blackwell sm_120) hardware snapshot."""
    t = now if now is not None else time.time()
    wave = math.sin(t * 0.45)
    gpu_w = round(118.0 + 9.5 * wave, 1)
    gpu_util = int(round(78 + 7 * wave))
    gpu_temp = int(round(63 + 2 * wave))
    vram_used = int(round(21840 + 180 * wave))
    return {
        "os": "Windows 11 (Demo)",
        "is_windows": True,
        "cpu_name": "Intel Core Ultra 9 275HX (Demo)",
        "cpu_cores": 24,
        "cpu_threads": 24,
        "avx2": True,
        "avx512": False,
        "ram_total_gib": 63.43,
        "ram_free_gib": 34.2,
        "disk_drive": "C:",
        "disk_free_gib": 295.95,
        "gpu_detected": True,
        "gpu_name": "NVIDIA GeForce RTX 5090 Laptop GPU",
        "gpu_short": "RTX 5090",
        "vram_total_mib": 24463,
        "vram_total_gib": 23.89,
        "vram_used_mib": vram_used,
        "vram_free_mib": max(0, 24463 - vram_used),
        "vram_free_gib": round(max(0, 24463 - vram_used) / 1024.0, 2),
        "gpu_util_pct": gpu_util,
        "gpu_temp_c": gpu_temp,
        "gpu_power_w": gpu_w,
        "driver_version": "621.24",
        "cuda_version": "13.5",
        "cuda_13_ok": True,
        "compute_cap": "12.0",
        "is_blackwell": True,
        "blackwell_gen": "sm_120",
        "demo_mode": True,
    }


def _demo_sessions_payloads() -> Dict[str, List[Dict[str, Any]]]:
    """Return realistic synthetic Claude Code JSONL transcripts with diffs, tasks, and high cache hits."""
    s1 = [
        {
            "type": "user",
            "sessionId": "demo-vox-001",
            "cwd": "C:\\dev\\vox-engine",
            "gitBranch": "feat/chunk-mesher",
            "timestamp": "2026-12-08T09:12:04.000Z",
            "message": {
                "role": "user",
                "content": (
                    "Optimize the greedy voxel mesher in src/mesher.ts so adjacent transparent "
                    "water blocks don't emit internal faces, then run the unit tests."
                ),
            },
        },
        {
            "type": "assistant",
            "sessionId": "demo-vox-001",
            "cwd": "C:\\dev\\vox-engine",
            "gitBranch": "feat/chunk-mesher",
            "timestamp": "2026-12-08T09:12:18.000Z",
            "message": {
                "id": "msg_demo_01",
                "role": "assistant",
                "model": "qwen4-35b-a3b",
                "usage": {
                    "input_tokens": 1240,
                    "cache_creation_input_tokens": 18400,
                    "cache_read_input_tokens": 94200,
                    "output_tokens": 680,
                },
                "content": [
                    {
                        "type": "thinking",
                        "thinking": (
                            "Let's inspect src/mesher.ts to see how face culling currently handles "
                            "transparent blocks like water vs opaque solid blocks, and track progress with todos."
                        ),
                    },
                    {
                        "type": "tool_use",
                        "id": "tu_todo_1",
                        "name": "TodoWrite",
                        "input": {
                            "todos": [
                                {"id": "1", "content": "Inspect face culling logic in src/mesher.ts", "status": "completed"},
                                {"id": "2", "content": "Skip internal faces between matching transparent blocks", "status": "completed"},
                                {"id": "3", "content": "Add unit test for water-to-water face culling", "status": "completed"},
                                {"id": "4", "content": "Run full test suite and verify chunk mesh quad count", "status": "completed"},
                            ]
                        },
                    },
                    {
                        "type": "tool_use",
                        "id": "tu_read_1",
                        "name": "Read",
                        "input": {"file_path": "C:\\dev\\vox-engine\\src\\mesher.ts", "offset": 40, "limit": 65},
                    },
                ],
            },
        },
        {
            "type": "user",
            "sessionId": "demo-vox-001",
            "timestamp": "2026-12-08T09:12:19.000Z",
            "message": {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "tu_todo_1", "content": "Todos updated."},
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu_read_1",
                        "content": (
                            "40: export function shouldEmitFace(cur: BlockId, neighbor: BlockId): boolean {\n"
                            "41:   if (cur === Block.Air) return false;\n"
                            "42:   if (neighbor === Block.Air) return true;\n"
                            "43:   return isTransparent(neighbor);\n"
                            "44: }\n"
                        ),
                    },
                ],
            },
        },
        {
            "type": "assistant",
            "sessionId": "demo-vox-001",
            "timestamp": "2026-12-08T09:12:41.000Z",
            "message": {
                "id": "msg_demo_02",
                "role": "assistant",
                "model": "qwen4-35b-a3b",
                "usage": {
                    "input_tokens": 860,
                    "cache_creation_input_tokens": 2100,
                    "cache_read_input_tokens": 112600,
                    "output_tokens": 920,
                },
                "content": [
                    {
                        "type": "thinking",
                        "thinking": (
                            "Found it on line 43: shouldEmitFace returns true whenever neighbor is transparent, "
                            "even when cur === neighbor. Adding a same-type transparent guard removes all internal water quads."
                        ),
                    },
                    {
                        "type": "tool_use",
                        "id": "tu_edit_1",
                        "name": "Edit",
                        "input": {
                            "file_path": "C:\\dev\\vox-engine\\src\\mesher.ts",
                            "old_string": (
                                "export function shouldEmitFace(cur: BlockId, neighbor: BlockId): boolean {\n"
                                "  if (cur === Block.Air) return false;\n"
                                "  if (neighbor === Block.Air) return true;\n"
                                "  return isTransparent(neighbor);\n"
                                "}"
                            ),
                            "new_string": (
                                "export function shouldEmitFace(cur: BlockId, neighbor: BlockId): boolean {\n"
                                "  if (cur === Block.Air) return false;\n"
                                "  if (neighbor === Block.Air) return true;\n"
                                "  if (cur === neighbor && isTransparent(cur)) return false;\n"
                                "  return isTransparent(neighbor);\n"
                                "}"
                            ),
                        },
                    },
                    {
                        "type": "tool_use",
                        "id": "tu_edit_2",
                        "name": "Edit",
                        "input": {
                            "file_path": "C:\\dev\\vox-engine\\tests\\mesher.test.ts",
                            "old_string": "  expect(shouldEmitFace(Block.Stone, Block.Water)).toBe(true);\n});",
                            "new_string": (
                                "  expect(shouldEmitFace(Block.Stone, Block.Water)).toBe(true);\n"
                                "  expect(shouldEmitFace(Block.Water, Block.Water)).toBe(false);\n"
                                "  expect(shouldEmitFace(Block.Glass, Block.Glass)).toBe(false);\n"
                                "});"
                            ),
                        },
                    },
                    {
                        "type": "tool_use",
                        "id": "tu_bash_1",
                        "name": "Bash",
                        "input": {"command": "npm test -- --run", "description": "Run voxel mesher unit test suite"},
                    },
                ],
            },
        },
        {
            "type": "user",
            "sessionId": "demo-vox-001",
            "timestamp": "2026-12-08T09:12:46.000Z",
            "message": {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "tu_edit_1", "content": "Updated src/mesher.ts"},
                    {"type": "tool_result", "tool_use_id": "tu_edit_2", "content": "Updated tests/mesher.test.ts"},
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu_bash_1",
                        "content": (
                            "PASS tests/mesher.test.ts (14 tests) 84ms\n"
                            "PASS tests/chunk-pool.test.ts (9 tests) 41ms\n"
                            "Test Files  2 passed (2)\n"
                            "     Tests  23 passed (23)"
                        ),
                    },
                ],
            },
        },
        {
            "type": "assistant",
            "sessionId": "demo-vox-001",
            "timestamp": "2026-12-08T09:13:02.000Z",
            "message": {
                "id": "msg_demo_03",
                "role": "assistant",
                "model": "qwen4-35b-a3b",
                "usage": {
                    "input_tokens": 410,
                    "cache_creation_input_tokens": 1150,
                    "cache_read_input_tokens": 115900,
                    "output_tokens": 485,
                },
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Fixed internal face culling for adjacent transparent blocks in `src/mesher.ts`:\n\n"
                            "- **Cull same-type transparent neighbors:** `shouldEmitFace()` now returns `false` when "
                            "`cur === neighbor && isTransparent(cur)`, eliminating internal quads inside water bodies "
                            "and glass walls while preserving outer boundaries.\n"
                            "- **Regression tests added:** Covered `Water -> Water` and `Glass -> Glass` in `tests/mesher.test.ts`.\n"
                            "- **Verified:** All **23/23** unit tests pass (`npm test -- --run`)."
                        ),
                    }
                ],
            },
        },
    ]

    s2 = [
        {
            "type": "user",
            "sessionId": "demo-vox-002",
            "cwd": "C:\\dev\\vox-engine",
            "gitBranch": "main",
            "timestamp": "2026-12-08T08:30:00.000Z",
            "message": {"role": "user", "content": "Add frustum culling benchmark to scripts/bench-chunks.ts"},
        },
        {
            "type": "assistant",
            "sessionId": "demo-vox-002",
            "timestamp": "2026-12-08T08:30:22.000Z",
            "message": {
                "id": "msg_demo_21",
                "role": "assistant",
                "model": "qwen4-35b-a3b",
                "usage": {"input_tokens": 920, "cache_read_input_tokens": 42100, "output_tokens": 390},
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Added the frustum culling benchmark harness in `scripts/bench-chunks.ts`. "
                            "Frame time dropped from 4.8ms to 1.9ms across 16x16 chunks."
                        ),
                    }
                ],
            },
        },
    ]
    return {"demo-vox-001.jsonl": s1, "demo-vox-002.jsonl": s2}


def setup_demo_environment() -> Path:
    """Create an isolated temporary demo workspace and configure environment variables."""
    root = Path(tempfile.mkdtemp(prefix="kuroishi_demo_"))
    data_dir = root / "data"
    proj_dir = root / "projects" / "C--dev-vox-engine"
    data_dir.mkdir(parents=True, exist_ok=True)
    proj_dir.mkdir(parents=True, exist_ok=True)

    demo_cfg = {
        "engine_dir": "",
        "workload_mode": "claude_max_think",
        "model": "Qwen4-35B-A3B-NVFP4.basalt",
        "alias": "qwen4-35b-a3b",
        "port": 8080,
        "kv": "int8",
        "max_context": 524288,
        "max_running": 1,
        "answer_room": "32768",
        "vision": "dynamic",
        "vram_reserve_mib": 2048,
        "vram_elastic": False,
        "fit_max_tokens": True,
        "ple_io": "ram",
        "conversation_cache_mib": 4096,
        "conversation_cache_slots": 4,
        "conversation_cache_disk_mib": 16384,
        "resident_experts": False,
        "auto_update_engine": False,
        "electricity_rate_kwh": 0.15,
        "electricity_currency": "$",
        "system_overhead_w": 65,
        "psu_efficiency": 0.90,
    }
    (data_dir / "config.json").write_text(json.dumps(demo_cfg, indent=2), encoding="utf-8")

    for fname, lines in _demo_sessions_payloads().items():
        (proj_dir / fname).write_text(
            "\n".join(json.dumps(item) for item in lines) + "\n",
            encoding="utf-8",
        )

    os.environ["KUROISHI_DATA_DIR"] = str(data_dir)
    os.environ["CLAUDE_PROJECTS_DIR"] = str(root / "projects")
    os.environ["KUROISHI_SKIP_NVIDIA_SMI"] = "1"
    os.environ["KUROISHI_DISABLE_AUTO_UPDATE"] = "1"
    os.environ["KUROISHI_DEMO_MODE"] = "1"

    def _cleanup() -> None:
        shutil.rmtree(root, ignore_errors=True)

    atexit.register(_cleanup)
    return root


def apply_demo_state_overlay(snap: Dict[str, Any], started_at: float) -> Dict[str, Any]:
    """Overlay realistic live mock Blackwell telemetry onto a /api/state snapshot."""
    now = time.time()
    elapsed_s = max(1.0, now - started_at)
    wave = math.sin(now * 0.55)

    hw = demo_hardware(now)
    cfg = snap.get("config") or {}
    rate = float(cfg.get("electricity_rate_kwh", 0.15) or 0.15)
    currency = str(cfg.get("electricity_currency") or "$")
    overhead_w = float(cfg.get("system_overhead_w", 65) or 65)
    psu_eff = float(cfg.get("psu_efficiency", 0.90) or 0.90)
    gpu_w = float(hw["gpu_power_w"])
    wall_w = round((gpu_w + overhead_w) / max(0.5, psu_eff), 1)

    # Seed with 18 minutes of realistic demo session energy + live accumulation
    active_hours = (1080.0 + elapsed_s) / 3600.0
    est_wall_kwh = round((wall_w * active_hours) / 1000.0, 5)
    est_cost = round(est_wall_kwh * rate, 4)
    total_tokens = 351000 + int(elapsed_s * 12)
    cost_per_m = round((est_cost / max(1, total_tokens)) * 1_000_000.0, 4)
    live_cost_hr = round((wall_w / 1000.0) * rate, 4)

    decode_tps = round(182.4 + 4.2 * wave, 1)
    prefill_tps = round(1420.0 + 45.0 * wave, 1)

    energy = {
        "gpu_w": gpu_w,
        "est_wall_w": wall_w,
        "est_wall_kwh": est_wall_kwh,
        "est_cost": est_cost,
        "cost_per_million_tokens": cost_per_m,
        "live_cost_per_hour": live_cost_hr,
        "currency": currency,
        "rate_kwh": rate,
        "active_seconds": int(1080 + elapsed_s),
        "has_power_data": True,
    }

    snap["demo_mode"] = True
    snap["running"] = True
    snap["external_running"] = False
    snap["engine_linked"] = True
    snap["in_flight"] = 1
    snap["avg_ttft_s"] = 0.21
    snap["hardware"] = hw
    snap["gpu"] = {
        "ok": True,
        "name": hw["gpu_name"],
        "temp_c": hw["gpu_temp_c"],
        "vram_used_mib": hw["vram_used_mib"],
        "vram_total_mib": hw["vram_total_mib"],
        "util_pct": hw["gpu_util_pct"],
        "power_w": int(round(gpu_w)),
        "is_blackwell": True,
        "cuda_version": "13.5",
        "cuda_13_ok": True,
        "polling_paused": False,
    }
    snap["models"] = [
        {
            "name": "Qwen4-35B-A3B-NVFP4.basalt",
            "size_bytes": 34384266479,
            "size_gib": 32.02,
            "quant": "NVFP4",
        }
    ]
    snap["telemetry"] = {
        **(snap.get("telemetry") or {}),
        "model_loaded": True,
        "stage": "decoding",
        "model_name": cfg.get("model") or "Qwen4-35B-A3B-NVFP4.basalt",
        "weights_info": "16.1 GiB GPU · 3.5 GiB RAM",
        "kv_info": "512K int8 · 1.4 / 6.0 GiB",
        "total_requests": 14,
        "error_count": 0,
        "live_tps": decode_tps,
        "last_tg_tps": decode_tps,
        "decode_tps": decode_tps,
        "prefill_tps": prefill_tps,
        "ttft_ms": round(212.0 + 18.0 * wave, 1),
        "dl": 5.13,
        "acc_pct": 79,
        "hit_pct": 99.1,
        "draft_accept_len": 5.13,
        "vram_hit_pct": 99.1,
        "tokens_in": 332580,
        "tokens_out": 18420 + int(elapsed_s * 6),
        "gpu_weights_gib": 16.1,
        "ram_weights_gib": 3.5,
        "kv_used_gib": 1.4,
        "kv_cap_gib": 6.0,
        "active_slots": 1,
        "max_running": int(cfg.get("max_running") or 1),
        "ctx_used": 117500,
        "ctx_max": int(cfg.get("max_context") or 524288),
        "power_w": gpu_w,
    }
    snap["energy"] = energy
    snap["api_metrics"] = {
        **(snap.get("api_metrics") or {}),
        "total_requests": 14,
        "active_slots": 1,
        "total_decode_tps": decode_tps,
        "last_decode_tps": decode_tps,
        "last_prefill_tps": prefill_tps,
        "total_output_tokens": 18420 + int(elapsed_s * 6),
        "total_prompt_tokens": 332580,
        "energy": energy,
    }
    snap["requests"] = [
        {
            "id": "demo-req-3",
            "ts": time.strftime("%H:%M:%S"),
            "endpoint": "/v1/messages",
            "model": cfg.get("alias") or "qwen4-35b-a3b",
            "status": 200,
            "prompt_tokens": 117460,
            "output_tokens": 485,
            "decode_tps": decode_tps,
            "ttft_ms": 208,
            "cached_pct": 98.7,
        },
        {
            "id": "demo-req-2",
            "ts": "09:12:41",
            "endpoint": "/v1/messages",
            "model": cfg.get("alias") or "qwen4-35b-a3b",
            "status": 200,
            "prompt_tokens": 115560,
            "output_tokens": 920,
            "decode_tps": 184.1,
            "ttft_ms": 225,
            "cached_pct": 97.4,
        },
        {
            "id": "demo-req-1",
            "ts": "09:12:18",
            "endpoint": "/v1/messages",
            "model": cfg.get("alias") or "qwen4-35b-a3b",
            "status": 200,
            "prompt_tokens": 113840,
            "output_tokens": 680,
            "decode_tps": 179.6,
            "ttft_ms": 241,
            "cached_pct": 82.7,
        },
    ]
    return snap


def demo_preflight(starter_models: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Return a clean simulated Blackwell preflight response for --demo mode."""
    return {
        "ok": True,
        "demo_mode": True,
        "needs_onboarding": False,
        "has_engine": True,
        "has_models": True,
        "model_count": 1,
        "warnings": [],
        "starter_models": starter_models,
        "gpu": {
            "ok": True,
            "is_blackwell": True,
            "gpu_name": "NVIDIA GeForce RTX 5090 Laptop GPU (Demo)",
            "severity": "ok",
            "message": "Demo Mode: simulating RTX 5090 Laptop (24 GB VRAM, Blackwell sm_120).",
        },
        "cuda": {"ok": True, "severity": "ok", "message": "CUDA 13.5 runtime ready (Demo)."},
        "driver": {"ok": True, "severity": "ok", "message": "NVIDIA Driver 621.24 (>= R580, Demo)."},
        "python": {"ok": True, "severity": "ok", "message": "Python 3.12+ ready (Demo)."},
        "memory": {"ok": True, "severity": "ok", "message": "63.4 GiB system RAM · 296 GiB free disk (Demo)."},
    }
