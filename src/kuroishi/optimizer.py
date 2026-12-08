"""Workload optimization engine computing hardware-tuned Basalt CLI flags."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

WORKLOAD_MODES: List[Dict[str, Any]] = [
    {
        "id": "claude_balanced",
        "name": "Claude Code",
        "short": "Claude Code",
        "badge": "Recommended",
        "tagline": "Smooth everyday coding in Claude Code with fast replies and long file memory.",
    },
    {
        "id": "claude_ultra",
        "name": "Claude Code Ultra",
        "short": "Claude Ultra",
        "badge": "Multi-Agent",
        "tagline": "Unlocks Claude Code Ultracode workflows and multi-agent tasks locally without running out of memory.",
    },
    {
        "id": "claude_max_think",
        "name": "Max Thinking (Solo)",
        "short": "Max Think",
        "badge": "512K–1M",
        "tagline": "Maximum single-agent thinking (--effort max) and huge 512K–1M context without Ultracode multi-agent queues.",
    },
    {
        "id": "codex_agents",
        "name": "Coding Agents",
        "short": "Coding Agents",
        "badge": "IDE Tools",
        "tagline": "Snappy tool-calling and multi-file editing tuned for Codex CLI, Cline, Roo Code, and Aider.",
    },
    {
        "id": "multi_chat",
        "name": "Web & Multi-Chat",
        "short": "Multi-Chat",
        "badge": "Multiple Chats",
        "tagline": "Run several chats at once in Open WebUI, Cherry Studio, or Basalt's built-in chat page.",
    },
    {
        "id": "low_vram",
        "name": "Background Mode",
        "short": "Background",
        "badge": "Game Safe",
        "tagline": "Leaves generous graphics headroom so you can chat while gaming, rendering in Blender, or editing video.",
    },
]

_MODE_MAP = {m["id"]: m for m in WORKLOAD_MODES}


def _effective_vram_gb(hw: Dict[str, Any]) -> float:
    mib = float(hw.get("vram_total_mib") or 0)
    if mib <= 0:
        return 24.0
    return mib / 1024.0


def _effective_ram_gb(hw: Dict[str, Any]) -> float:
    ram = float(hw.get("ram_total_gib") or 0)
    return ram if ram > 0 else 64.0


def _vram_tier_reserve(vram_gb: float, is_windows: bool) -> int:
    if not is_windows:
        return 768 if vram_gb >= 32 else 1024
    if vram_gb >= 30.0:
        return 1600
    return 2048


def _ram_conv_cache(ram_gb: float) -> tuple[int, int]:
    """Return safe (conversation_cache_mib, conversation_cache_slots) for host RAM."""
    if ram_gb >= 96.0:
        return (16384, 24)
    if ram_gb >= 48.0:
        return (8192, 12)
    if ram_gb >= 30.0:
        return (4096, 8)
    return (0, 4)


def _default_ple_io(ram_gb: float) -> str:
    """Use SSD direct on <=64 GB hosts so RAM stays free for KV conversation caching; RAM on 96+ GB hosts."""
    return "ram" if ram_gb >= 96.0 else "direct"


def _ram_kv_badge(conv_mib: int) -> str:
    if conv_mib >= 1024 and conv_mib % 1024 == 0:
        return f"{conv_mib // 1024}G"
    if conv_mib >= 1024:
        return f"{conv_mib / 1024:.1f}G"
    return f"{conv_mib}M"


def _context_for_balanced(vram_gb: float) -> int:
    if vram_gb >= 30.0:
        return 524288
    if vram_gb >= 20.0:
        return 262144
    return 131072


def _ultra_slots_and_context(vram_gb: float) -> tuple[int, int]:
    """Return (max_running, max_context) for Ultracode on v0.7.0 dynamic shared KV pool."""
    if vram_gb >= 45.0:
        return (4, 262144)
    if vram_gb >= 20.0:
        return (2, 262144)
    return (2, 131072)


def _max_think_context(vram_gb: float) -> int:
    """Return max lossless solo int8 context for Max Thinking (single stream, dynamic elastic KV)."""
    if vram_gb >= 45.0:
        return 1048576
    if vram_gb >= 20.0:
        return 524288
    return 262144


def _auto_compact_window(max_context: int) -> int:
    """Return a safe Claude Code auto-compact window (~78-80% of local context, min 100K per Claude Code)."""
    if max_context >= 1048576:
        return 800000
    if max_context >= 524288:
        return 400000
    if max_context == 262144:
        return 200000
    if max_context == 131072:
        return 105000
    return max(100000, int((max_context * 0.78) // 10000) * 10000)


def _max_output_tokens(max_context: int) -> int:
    """Return a safe CLAUDE_CODE_MAX_OUTPUT_TOKENS cap for local context size."""
    if max_context >= 262144:
        return 64000
    if max_context >= 131072:
        return 32768
    return 16384


def _ctx_label(max_context: int) -> str:
    if max_context >= 1048576:
        return "1M Huge"
    if max_context >= 524288:
        return "512K Huge"
    if max_context >= 262144:
        return "256K Long"
    if max_context >= 131072:
        return "128K Medium"
    return "64K Compact"


def recommend_flags(
    mode: str,
    hw: Dict[str, Any],
    selected_model: Optional[str] = None,
    ultracode_model: str = "claude-opus-5-5",
) -> Dict[str, Any]:
    """Compute optimal Basalt flags, friendly traits, and Ultracode settings for *mode*."""
    meta = _MODE_MAP.get(mode, _MODE_MAP["claude_balanced"])
    mode_id = meta["id"]
    ultra_model = (ultracode_model or "claude-opus-5-5").strip() or "claude-opus-5-5"
    vram_gb = _effective_vram_gb(hw)
    ram_gb = _effective_ram_gb(hw)
    is_win = bool(hw.get("is_windows", True))
    gpu_label = hw.get("gpu_name") or f"{vram_gb:.0f} GB GPU"
    reserve_std = _vram_tier_reserve(vram_gb, is_win)
    conv_mib, conv_slots = _ram_conv_cache(ram_gb)
    ple_io = _default_ple_io(ram_gb)
    ple_label = "RAM n-gram" if ple_io == "ram" else "SSD Direct PLE"

    reasons: List[str] = []
    tips: List[str] = []
    traits: List[Dict[str, str]] = []

    if mode_id == "claude_balanced":
        ctx = _context_for_balanced(vram_gb)
        flags = {
            "kv": "int8",
            "max_context": ctx,
            "max_running": 1,
            "answer_room": "16384",
            "vision": "dynamic",
            "vram_reserve_mib": reserve_std,
            "vram_elastic": False,
            "fit_max_tokens": True,
            "ple_io": ple_io,
            "conversation_cache_mib": conv_mib,
            "conversation_cache_slots": conv_slots,
            "conversation_cache_disk_mib": 16384,
            "resident_experts": False,
        }
        mem_trait = f"{ctx // 1024}K Pooled · {_ram_kv_badge(conv_mib)} RAM + 16G Disk KV" if conv_mib > 0 else f"{ctx // 1024}K Pooled"
        traits = [
            {"label": "Speed", "value": f"Fastest ({ple_label})"},
            {"label": "Memory", "value": mem_trait},
            {"label": "Images", "value": "On"},
        ]
        reasons = [
            f"--max-running 1 with v0.7.0 dynamic pooled KV gives full {ctx // 1024}K context and peak expert-cache hit rate.",
            f"--ple-io {ple_io} {'keeps the Qwen4 n-gram/PLE table resident in RAM on 96+ GB hosts' if ple_io == 'ram' else 'streams PLE from NVMe SSD (~10.7 GiB RAM saved) so the RAM KV conversation cache never runs out of headroom'}.",
            "--conversation-cache-disk-mib 16384 spills overflow conversations (>=8K tokens) to NVMe SSD so paused sessions restore cleanly even after restarts.",
            "--fit-max-tokens clamps oversized client max_tokens to remaining context instead of returning HTTP 400 overflow errors.",
            f"--kv int8 keeps full decode speed on {gpu_label} ({vram_gb:.1f} GB VRAM).",
            f"--vram-reserve-mib {reserve_std} leaves safe {'Windows display' if is_win else 'driver'} headroom to prevent paging and timeouts.",
            f"--max-context {ctx} ({ctx // 1024}K) paired with --vision dynamic keeps 0 idle VRAM for screenshots.",
            "--answer-room 16384 reserves 16K tokens for final code output after thinking.",
        ]
        if conv_mib > 0:
            reasons.insert(
                1,
                f"--conversation-cache-mib {conv_mib} --conversation-cache-slots {conv_slots} parks paused agent KV caches in system RAM (~200 ms restore vs ~16 s re-prefill).",
            )
        tips = [
            f"Best daily driver for {ctx // 1024}K long coding with v0.7.0 pooled KV, {ple_label}, and fast RAM + Disk KV switching.",
        ]

    elif mode_id == "claude_ultra":
        slots, ctx = _ultra_slots_and_context(vram_gb)
        flags = {
            "kv": "int8",
            "max_context": ctx,
            "max_running": slots,
            "answer_room": "16384",
            "vision": "dynamic",
            "vram_reserve_mib": reserve_std,
            "vram_elastic": False,
            "fit_max_tokens": True,
            "ple_io": ple_io,
            "conversation_cache_mib": conv_mib,
            "conversation_cache_slots": conv_slots,
            "conversation_cache_disk_mib": 16384,
            "resident_experts": False,
        }
        mem_trait = f"{ctx // 1024}K Pooled · {_ram_kv_badge(conv_mib)} RAM + 16G Disk KV" if conv_mib > 0 else f"{ctx // 1024}K Pooled"
        traits = [
            {"label": "Workflows", "value": "Ultracode On"},
            {"label": "Memory", "value": mem_trait},
            {"label": "Subagents", "value": f"{slots} Parallel · Full DFlash 2"},
        ]
        reasons = [
            f"--max-running {slots} --max-context {ctx} ({ctx // 1024}K) on v0.7.0 dynamic shared KV pool keeps ~17.5 GiB of experts in VRAM (99% hit rate), gives 4 DFlash 2 draft rows/slot on 24 GB GPUs, and minimizes prefill-collision stalls.",
            f"--ple-io {ple_io} {'pins the Qwen4 n-gram/PLE table in RAM on 96+ GB hosts' if ple_io == 'ram' else 'keeps ~10.7 GiB of host RAM free on 64 GB machines so RAM KV conversation parking is never refused alongside desktop apps'}.",
            "--conversation-cache-disk-mib 16384 backs overflow subagent KV caches (>=8K tokens) to NVMe SSD so large multi-agent swarms never re-prefill from scratch.",
            f"--fit-max-tokens + CLAUDE_CODE_MAX_OUTPUT_TOKENS={_max_output_tokens(ctx)} + CLAUDE_CODE_AUTO_COMPACT_WINDOW={_auto_compact_window(ctx)} prevents HTTP 400 context overflow and emergency compaction loops.",
            f"Uses ANTHROPIC_MODEL={ultra_model} (local alias routed to your loaded Basalt model over 127.0.0.1) so Claude Code unlocks the Ultracode effort tier.",
            f"--kv int8 + --vram-reserve-mib {reserve_std} keeps native Blackwell batched decode kernels active without WDDM stalls.",
        ]
        if conv_mib > 0:
            reasons.insert(
                1,
                f"--conversation-cache-mib {conv_mib} --conversation-cache-slots {conv_slots} ({_ram_kv_badge(conv_mib)} RAM KV) parks up to {conv_slots} paused subagent conversations in RAM (~200 ms restore over PCIe instead of ~5–15 s re-prefill).",
            )
        tips = [
            f"Launch with `claude --effort ultracode` (enable optional permission bypass only in trusted/disposable folders). v0.7.0 pooled KV runs {slots} fast parallel slots at {ctx // 1024}K with {_ram_kv_badge(conv_mib) if conv_mib > 0 else '0M'} RAM + 16G Disk KV.",
        ]

    elif mode_id == "claude_max_think":
        ctx = _max_think_context(vram_gb)
        solo_ple = "ram" if ram_gb >= 48.0 else "direct"
        solo_ple_label = "RAM n-gram" if solo_ple == "ram" else "SSD Direct PLE"
        solo_conv_mib = 4096 if ram_gb >= 48.0 else (2048 if ram_gb >= 30.0 else 0)
        solo_conv_slots = 4
        flags = {
            "kv": "int8",
            "max_context": ctx,
            "max_running": 1,
            "answer_room": "32768",
            "vision": "dynamic",
            "vram_reserve_mib": reserve_std,
            "vram_elastic": False,
            "fit_max_tokens": True,
            "ple_io": solo_ple,
            "conversation_cache_mib": solo_conv_mib,
            "conversation_cache_slots": solo_conv_slots,
            "conversation_cache_disk_mib": 16384,
            "resident_experts": False,
        }
        ctx_disp = "1M" if ctx >= 1048576 else f"{ctx // 1024}K"
        mem_trait = (
            f"{ctx_disp} Elastic · {_ram_kv_badge(solo_conv_mib)} RAM + 16G Disk KV"
            if solo_conv_mib > 0
            else f"{ctx_disp} Elastic"
        )
        traits = [
            {"label": "Thinking", "value": "Max Effort (Solo)"},
            {"label": "Memory", "value": mem_trait},
            {"label": "Drafting", "value": f"Full 8-Row DFlash 2 · {solo_ple_label}"},
        ]
        reasons = [
            f"--max-running 1 --max-context {ctx} ({ctx_disp}) with v0.7.0 dynamic elastic KV gives full 8-row DFlash 2 block drafting, zero multi-agent queue waits, and lossless --kv int8 precision across deep reasoning chains.",
            f"--ple-io {solo_ple} {'pins the ~11 GB n-gram table in host RAM (leaving ample headroom on 48+ GB RAM since solo mode only needs 4 GiB RAM KV) for maximum solo decode speed' if solo_ple == 'ram' else 'streams PLE from NVMe SSD to keep RAM usage safe on <=32 GB hosts'}.",
            "--answer-room 32768 reserves 32K tokens for long code outputs after extended max-effort thinking.",
            f"Sets CLAUDE_CODE_DISABLE_WORKFLOWS=1 + `claude --effort max` + CLAUDE_CODE_AUTO_COMPACT_WINDOW={_auto_compact_window(ctx)} so deep single-agent runs never spawn competing subagent pileups.",
            "--conversation-cache-disk-mib 16384 backs long solo sessions to NVMe SSD for fast resume across restarts.",
            f"--vram-reserve-mib {reserve_std} keeps {gpu_label} smooth alongside desktop apps (tip: for 1M context on 24 GB VRAM, switch KV Precision to nvfp4 in Advanced Settings).",
        ]
        if solo_conv_mib > 0:
            reasons.insert(
                1,
                f"--conversation-cache-mib {solo_conv_mib} --conversation-cache-slots {solo_conv_slots} keeps recent solo turns warm in RAM without competing with --ple-io {solo_ple}.",
            )
        tips = [
            f"Launch with `claude --effort max` and `CLAUDE_CODE_DISABLE_WORKFLOWS=1` for deep single-agent reasoning at {ctx_disp} context with zero queue stalls. On 24 GB GPUs you can even switch `--kv nvfp4` + `1M` in Advanced Settings for full 1,048,576-token solo sessions.",
        ]

    elif mode_id == "codex_agents":
        slots = 4 if vram_gb >= 30.0 else 2
        ctx = 262144 if vram_gb >= 20.0 else 131072
        flags = {
            "kv": "int8",
            "max_context": ctx,
            "max_running": slots,
            "answer_room": "16384",
            "vision": "dynamic",
            "vram_reserve_mib": reserve_std,
            "vram_elastic": False,
            "fit_max_tokens": True,
            "ple_io": ple_io,
            "conversation_cache_mib": conv_mib,
            "conversation_cache_slots": conv_slots,
            "conversation_cache_disk_mib": 0,
            "resident_experts": False,
        }
        traits = [
            {"label": "Speed", "value": f"Fast Tools ({ple_label})"},
            {"label": "Memory", "value": f"{ctx // 1024}K Pooled · {_ram_kv_badge(conv_mib)} RAM KV" if conv_mib > 0 else f"{ctx // 1024}K Pooled"},
            {"label": "Images", "value": "On"},
        ]
        reasons = [
            f"--max-running {slots} with v0.7.0 dynamic shared KV pool shares VRAM across {slots} coding agent threads on {vram_gb:.1f} GB VRAM.",
            f"--ple-io {ple_io} + --kv int8 + --answer-room 16384 + --fit-max-tokens gives fast JSON tool arguments and large multi-file patches.",
            f"--vram-reserve-mib {reserve_std} preserves peak GPU kernel throughput on {gpu_label}.",
            "--vision dynamic lets Cline and Roo Code attach UI screenshots on demand.",
        ]
        if conv_mib > 0:
            reasons.insert(
                1,
                f"--conversation-cache-mib {conv_mib} --conversation-cache-slots {conv_slots} keeps paused agent threads warm in system RAM.",
            )
        tips = [
            "Works out of the box with OpenAI (/v1) clients like Codex CLI, Cline, Roo Code, and Aider.",
        ]

    elif mode_id == "multi_chat":
        slots = 6 if vram_gb >= 30.0 else 4
        ctx = 262144 if vram_gb >= 20.0 else 131072
        flags = {
            "kv": "int8",
            "max_context": ctx,
            "max_running": slots,
            "answer_room": "8192",
            "vision": "dynamic",
            "vram_reserve_mib": reserve_std,
            "vram_elastic": False,
            "fit_max_tokens": True,
            "ple_io": ple_io,
            "conversation_cache_mib": conv_mib,
            "conversation_cache_slots": conv_slots,
            "conversation_cache_disk_mib": 0,
            "resident_experts": False,
        }
        traits = [
            {"label": "Parallel Chats", "value": f"{slots} at Once"},
            {"label": "Memory", "value": f"{ctx // 1024}K Pooled · {_ram_kv_badge(conv_mib)} RAM KV" if conv_mib > 0 else f"{ctx // 1024}K Pooled"},
            {"label": "Images", "value": "On"},
        ]
        reasons = [
            f"--max-running {slots} with v0.7.0 dynamic shared KV pool serves up to {slots} concurrent chat tabs on {vram_gb:.1f} GB VRAM (idle slots cost 0 VRAM).",
            f"--max-context {ctx} ({ctx // 1024}K) + --fit-max-tokens + --ple-io {ple_io} keeps multi-user chat fast and responsive.",
            "--kv int8 + --answer-room 8192 keeps replies snappy.",
        ]
        if conv_mib > 0:
            reasons.insert(
                1,
                f"--conversation-cache-mib {conv_mib} --conversation-cache-slots {conv_slots} parks idle chat tabs in system RAM for fast resume.",
            )
        tips = [
            "Ready for Open WebUI, Cherry Studio, or Basalt's built-in Native UI at http://127.0.0.1:8080.",
        ]

    else:  # low_vram
        flags = {
            "kv": "int8",
            "max_context": 65536,
            "max_running": 1,
            "answer_room": "8192",
            "vision": "cpu",
            "vram_reserve_mib": 3072,
            "vram_elastic": False,
            "fit_max_tokens": True,
            "ple_io": ple_io,
            "conversation_cache_mib": 0,
            "conversation_cache_slots": 4,
            "conversation_cache_disk_mib": 0,
            "resident_experts": False,
        }
        traits = [
            {"label": "Speed", "value": f"Balanced ({ple_label})"},
            {"label": "GPU Usage", "value": "Light (Game Safe)"},
            {"label": "Images", "value": "CPU"},
        ]
        reasons = [
            "--vram-reserve-mib 3072 leaves 3.0 GiB of free GPU memory for games, Blender, or video editing.",
            "v0.7.0 dynamic pooled KV allocates memory only as needed so background prompts stay light.",
            f"--max-context 65536 + --fit-max-tokens + --ple-io {ple_io} keeps memory growth predictable.",
            "--vision cpu avoids borrowing GPU cache slots when analyzing screenshots.",
            "--kv int8 + --max-running 1 stays responsive alongside 3D apps.",
        ]
        tips = [
            "Switch back to Claude Code once you finish gaming or rendering for maximum speed.",
        ]

    if selected_model and "qwen4-35b" in selected_model.lower() and ram_gb < 28:
        reasons.append(
            f"Note: {selected_model} needs ~15 GiB system RAM headroom; close unused heavy apps if needed."
        )

    compact_window = _auto_compact_window(flags["max_context"])
    max_output_tokens = _max_output_tokens(flags["max_context"])
    claude_env = {
        "ultracode_mode": mode_id == "claude_ultra",
        "max_thinking_mode": mode_id == "claude_max_think",
        "disable_workflows": mode_id == "claude_max_think",
        "anthropic_model": ultra_model if mode_id == "claude_ultra" else None,
        "auto_compact_window": compact_window,
        "max_output_tokens": max_output_tokens,
        "max_concurrent_subagents": 8 if mode_id == "claude_ultra" else None,
        "bypass_permissions": False,
        "bypass_permissions_warning": "Opt-in for trusted/disposable repos only — disables tool approval prompts",
        "allow_disable_workflows_toggle": mode_id not in ("claude_ultra", "claude_max_think"),
        "launch_cmd": (
            "claude --effort ultracode"
            if mode_id == "claude_ultra"
            else ("claude --effort max" if mode_id == "claude_max_think" else "claude")
        ),
    }

    conv_summary = (
        f" · ram-kv {_ram_kv_badge(flags['conversation_cache_mib'])}"
        if flags.get("conversation_cache_mib", 0) > 0
        else ""
    )
    disk_summary = (
        f" · disk-kv {_ram_kv_badge(flags['conversation_cache_disk_mib'])}"
        if flags.get("conversation_cache_disk_mib", 0) > 0
        else ""
    )
    ple_summary = f" · ple {flags['ple_io']}" if flags.get("ple_io") else ""
    summary = (
        f"kv {flags['kv']} · ctx {flags['max_context'] // 1024}K · "
        f"slots {flags['max_running']} · vision {flags['vision']} · "
        f"reserve {flags['vram_reserve_mib']} MiB"
        + (" · fit-max-tokens" if flags.get("fit_max_tokens") else "")
        + ple_summary
        + conv_summary
        + disk_summary
    )

    return {
        "mode": mode_id,
        "meta": meta,
        "flags": flags,
        "traits": traits,
        "claude_env": claude_env,
        "summary": summary,
        "reasons": reasons,
        "tips": tips,
        "hardware_snapshot": {
            "gpu_name": gpu_label,
            "vram_total_gib": round(vram_gb, 2),
            "ram_total_gib": round(ram_gb, 2),
            "is_windows": is_win,
        },
    }


def recommend_all(
    hw: Dict[str, Any],
    selected_model: Optional[str] = None,
    ultracode_model: str = "claude-opus-5-5",
) -> Dict[str, Any]:
    """Return recommendations for all 5 workload modes keyed by mode id."""
    return {
        m["id"]: recommend_flags(
            m["id"], hw, selected_model=selected_model, ultracode_model=ultracode_model
        )
        for m in WORKLOAD_MODES
    }
