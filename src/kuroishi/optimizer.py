"""Workload optimization engine computing hardware-tuned Basalt CLI flags."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

WORKLOAD_MODES: List[Dict[str, Any]] = [
    {
        "id": "claude_balanced",
        "name": "Claude Code",
        "short": "Claude Code",
        "badge": "Recommended",
        "best_for": "Everyday coding & single-agent tasks",
        "tagline": "Smooth everyday coding in Claude Code with fast replies and long file memory.",
    },
    {
        "id": "claude_ultra",
        "name": "Claude Code Ultra",
        "short": "Claude Ultra",
        "badge": "Multi-Agent",
        "best_for": "Parallel multi-agent workflows & big refactors",
        "tagline": "Unlocks Claude Code Ultracode workflows and multi-agent tasks locally without running out of memory.",
    },
    {
        "id": "claude_max_think",
        "name": "Max Thinking (Solo)",
        "short": "Max Think",
        "badge": "512K–1M",
        "best_for": "Hard bugs, deep architecture & giant codebases",
        "tagline": "Maximum single-agent thinking (--effort max) and huge 512K–1M context without Ultracode multi-agent queues.",
    },
    {
        "id": "codex_agents",
        "name": "Coding Agents",
        "short": "Coding Agents",
        "badge": "IDE Tools",
        "best_for": "Codex CLI, Cline, Roo Code & Aider",
        "tagline": "Snappy tool-calling and multi-file editing tuned for Codex CLI, Cline, Roo Code, and Aider.",
    },
    {
        "id": "multi_chat",
        "name": "Web & Multi-Chat",
        "short": "Multi-Chat",
        "badge": "Multiple Chats",
        "best_for": "Open WebUI, Cherry Studio & parallel chat tabs",
        "tagline": "Run several chats at once in Open WebUI, Cherry Studio, or Basalt's built-in chat page.",
    },
    {
        "id": "low_vram",
        "name": "Background Mode",
        "short": "Background",
        "badge": "Game Safe",
        "best_for": "Light AI chat while gaming, rendering, or editing video",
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
        "plain_explanations": build_friendly_explanations(flags, hw),
        "hardware_snapshot": {
            "gpu_name": gpu_label,
            "vram_total_gib": round(vram_gb, 2),
            "ram_total_gib": round(ram_gb, 2),
            "is_windows": is_win,
        },
    }


def _fmt_ctx_tokens(max_context: int) -> str:
    if max_context >= 1048576:
        return "1M tokens"
    return f"{max_context // 1024}K tokens"


def build_friendly_explanations(flags: Dict[str, Any], hw: Dict[str, Any]) -> List[Dict[str, str]]:
    """Return plain-English explanations of what each key engine setting does for this hardware."""
    vram_gb = _effective_vram_gb(hw)
    ram_gb = _effective_ram_gb(hw)
    gpu_label = hw.get("gpu_name") or f"{vram_gb:.0f} GB GPU"

    ctx = int(flags.get("max_context") or 262144)
    kv = str(flags.get("kv") or "int8").strip().lower()
    slots = int(flags.get("max_running") or 1)
    ple_io = str(flags.get("ple_io") or "direct").strip().lower()
    ans = str(flags.get("answer_room") or "16384").strip()
    conv_mib = int(flags.get("conversation_cache_mib") or 0)
    disk_mib = int(flags.get("conversation_cache_disk_mib") or 0)
    reserve_mib = int(flags.get("vram_reserve_mib") or 2048)

    kv_why = {
        "int8": "Full quality and fast speed on Blackwell GPUs — safe for both solo and parallel agents.",
        "nvfp4": "4-bit memory compression cuts KV VRAM roughly in half so giant 512K–1M solo chats fit on 24 GB GPUs.",
        "q4_0": "Compact 4-bit memory compression for very long solo sessions.",
        "k8v4": "Keeps exact 8-bit keys with 4-bit values to stretch solo context length.",
        "fp8": "8-bit floating-point KV cache.",
        "fp16": "Uncompressed 16-bit KV cache — uses about 2× more VRAM than int8.",
    }.get(kv, f"Using {kv} KV precision.")

    ple_why = (
        f"Keeps Qwen4's ~11 GB lookup table in your {ram_gb:.0f} GB RAM for noticeably faster solo replies."
        if ple_io == "ram"
        else f"Streams lookup tables from your NVMe SSD so ~11 GB of your {ram_gb:.0f} GB RAM stays free for apps and chat caching."
    )

    cache_parts = []
    if conv_mib > 0:
        cache_parts.append(f"{_ram_kv_badge(conv_mib)} RAM")
    if disk_mib > 0:
        cache_parts.append(f"{_ram_kv_badge(disk_mib)} SSD")
    cache_disp = " + ".join(cache_parts) if cache_parts else "Off"

    return [
        {
            "key": "max_context",
            "label": "Memory Length (Context)",
            "value": _fmt_ctx_tokens(ctx),
            "simple_meaning": "How much code, files, and chat history the AI can remember at once.",
            "why_picked": f"Sized for {gpu_label} ({vram_gb:.0f} GB VRAM) so you get maximum memory without crashing.",
        },
        {
            "key": "kv",
            "label": "Memory Precision (KV Cache)",
            "value": kv,
            "simple_meaning": "How tightly the AI stores its active conversation memory on your GPU.",
            "why_picked": kv_why,
        },
        {
            "key": "max_running",
            "label": "Parallel Workers (Slots)",
            "value": f"{slots} slot" + ("" if slots == 1 else "s"),
            "simple_meaning": "How many agents or chat tabs can generate answers at the exact same moment.",
            "why_picked": (
                "1 slot dedicates full GPU speed and widest speculative drafting to one agent."
                if slots == 1
                else f"Lets up to {slots} agents or chat tabs run side-by-side in a shared dynamic VRAM pool."
            ),
        },
        {
            "key": "ple_io",
            "label": "Fast Lookup Table (PLE)",
            "value": "System RAM" if ple_io == "ram" else "SSD Direct",
            "simple_meaning": "Where Qwen4 keeps its large token lookup table while replying.",
            "why_picked": ple_why,
        },
        {
            "key": "answer_room",
            "label": "Reserved Answer Space",
            "value": f"{int(ans) // 1024}K tokens" if ans.isdigit() and int(ans) >= 1024 else ans,
            "simple_meaning": "Guaranteed room saved for the final code or answer after internal thinking.",
            "why_picked": "Prevents deep reasoning chains from cutting off before finishing your code.",
        },
        {
            "key": "conversation_cache_mib",
            "label": "Paused Session Cache",
            "value": cache_disp,
            "simple_meaning": "Saves paused chats in RAM/SSD so switching tasks resumes in ~0.2s instead of re-reading.",
            "why_picked": (
                "Disabled in light background mode to keep system RAM completely free."
                if not cache_parts
                else f"Balanced for your {ram_gb:.0f} GB RAM so paused tasks resume almost instantly."
            ),
        },
        {
            "key": "vram_reserve_mib",
            "label": "Desktop Safety Buffer",
            "value": f"{reserve_mib} MiB",
            "simple_meaning": "GPU memory kept free for your screen, browser, and other apps.",
            "why_picked": "Stops your screen from stuttering or timing out while the AI runs locally.",
        },
    ]


_COMPARED_OVERRIDE_FIELDS = (
    "max_context",
    "kv",
    "max_running",
    "ple_io",
    "answer_room",
    "vision",
    "vram_reserve_mib",
    "conversation_cache_mib",
    "conversation_cache_disk_mib",
    "vram_elastic",
    "resident_experts",
)


def evaluate_config_warnings(
    cfg: Dict[str, Any],
    hw: Dict[str, Any],
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate manual or preset settings against detected GPU VRAM, system RAM, and OS.

    Users are always allowed to keep manual overrides; this returns clear, plain-English
    warnings plus one-click safe values so they know the trade-offs up front.
    """
    mode_id = str(mode or cfg.get("workload_mode") or "claude_balanced").strip()
    rec = recommend_flags(
        mode_id,
        hw,
        selected_model=str(cfg.get("model") or "") or None,
        ultracode_model=str(cfg.get("ultracode_model") or "claude-opus-5-5"),
    )
    rec_flags = rec["flags"]
    vram_gb = _effective_vram_gb(hw)
    ram_gb = _effective_ram_gb(hw)
    is_win = bool(hw.get("is_windows", True))
    gpu_label = hw.get("gpu_name") or f"{vram_gb:.0f} GB GPU"

    def _int(key: str, default: int) -> int:
        try:
            return int(cfg.get(key, default))
        except (TypeError, ValueError):
            return default

    ctx = _int("max_context", rec_flags["max_context"])
    kv = str(cfg.get("kv") or rec_flags["kv"]).strip().lower()
    slots = _int("max_running", rec_flags["max_running"])
    ple_io = str(cfg.get("ple_io") or rec_flags["ple_io"]).strip().lower()
    reserve_mib = _int("vram_reserve_mib", rec_flags["vram_reserve_mib"])
    conv_mib = _int("conversation_cache_mib", rec_flags["conversation_cache_mib"])
    disk_mib = _int("conversation_cache_disk_mib", rec_flags["conversation_cache_disk_mib"])
    resident_experts = bool(cfg.get("resident_experts", rec_flags["resident_experts"]))
    vram_elastic = bool(cfg.get("vram_elastic", rec_flags["vram_elastic"]))
    answer_room = str(cfg.get("answer_room") or rec_flags["answer_room"]).strip()
    vision = str(cfg.get("vision") or rec_flags["vision"]).strip().lower()

    effective = {
        "max_context": ctx,
        "kv": kv,
        "max_running": slots,
        "ple_io": ple_io,
        "answer_room": answer_room,
        "vision": vision,
        "vram_reserve_mib": reserve_mib,
        "conversation_cache_mib": conv_mib,
        "conversation_cache_disk_mib": disk_mib,
        "vram_elastic": vram_elastic,
        "resident_experts": resident_experts,
    }

    custom_fields: List[str] = []
    for k in _COMPARED_OVERRIDE_FIELDS:
        cur_v = effective[k]
        rec_v = rec_flags.get(k)
        if isinstance(rec_v, str):
            if str(cur_v).strip().lower() != rec_v.strip().lower():
                custom_fields.append(k)
        elif cur_v != rec_v:
            custom_fields.append(k)

    warnings: List[Dict[str, Any]] = []
    compact_kv = kv in ("nvfp4", "q4_0", "k8v4")

    # 1. Context window vs VRAM & KV precision
    if ctx >= 1048576 and not compact_kv and vram_gb < 45.0:
        if vram_gb >= 20.0 and slots == 1:
            warnings.append(
                {
                    "severity": "warn",
                    "field": "max_context",
                    "title": f"1M context with {kv} KV is tight for {vram_gb:.0f} GB VRAM",
                    "message": (
                        f"At 1,048,576 tokens, {kv} KV memory usually requires 48 GB+ VRAM and may slow down "
                        f"or run out of GPU memory on {gpu_label}. Switch KV Precision to nvfp4 for 1M solo mode, "
                        f"or use 512K lossless int8."
                    ),
                    "suggestion": "Switch KV to nvfp4 (keeps 1M) or drop context to 512K",
                    "fix_field": "kv",
                    "fix_value": "nvfp4",
                }
            )
        else:
            warnings.append(
                {
                    "severity": "error",
                    "field": "max_context",
                    "title": f"1M context exceeds safe memory for {vram_gb:.0f} GB VRAM",
                    "message": (
                        f"1M context with {kv} KV and {slots} slot(s) is very likely to run out of GPU memory on "
                        f"{gpu_label}. Recommended context for this preset is {_fmt_ctx_tokens(rec_flags['max_context'])}."
                    ),
                    "suggestion": f"Use {_fmt_ctx_tokens(rec_flags['max_context'])}",
                    "fix_field": "max_context",
                    "fix_value": rec_flags["max_context"],
                }
            )
    elif ctx >= 524288 and vram_gb < 20.0:
        warnings.append(
            {
                "severity": "warn",
                "field": "max_context",
                "title": f"{ctx // 1024}K context may run out of VRAM on {vram_gb:.0f} GB GPUs",
                "message": (
                    f"{gpu_label} has {vram_gb:.0f} GB VRAM. Context sizes of 512K+ leave very little room for model "
                    f"weights and can trigger out-of-memory errors."
                ),
                "suggestion": f"Use {_fmt_ctx_tokens(rec_flags['max_context'])}",
                "fix_field": "max_context",
                "fix_value": rec_flags["max_context"],
            }
        )
    elif ctx >= 524288 and slots > 1 and vram_gb < 45.0:
        warnings.append(
            {
                "severity": "warn",
                "field": "max_running",
                "title": f"{slots} parallel slots at {ctx // 1024}K context splits VRAM heavily",
                "message": (
                    f"512K–1M context works best with 1 solo slot on {vram_gb:.0f} GB VRAM. Running {slots} slots at once "
                    f"can cause long queue stalls or out-of-memory errors."
                ),
                "suggestion": "Use 1 slot for 512K–1M (or 256K for multi-slot)",
                "fix_field": "max_running",
                "fix_value": 1,
            }
        )

    # 2. Compact 4-bit KV with multi-slot
    if compact_kv and slots > 1:
        warnings.append(
            {
                "severity": "warn",
                "field": "kv",
                "title": f"KV '{kv}' is designed for 1 solo slot",
                "message": (
                    f"4-bit / hybrid KV modes ({kv}) run at full speed on 1 slot, but multi-slot ({slots} slots) "
                    f"batched attention works best with int8 KV."
                ),
                "suggestion": "Switch KV Precision to int8",
                "fix_field": "kv",
                "fix_value": "int8",
            }
        )

    # 3. FP16 KV warning
    if kv == "fp16":
        warnings.append(
            {
                "severity": "warn",
                "field": "kv",
                "title": "fp16 KV uses ~2× more GPU memory than int8",
                "message": (
                    "fp16 doubles KV cache VRAM usage with minimal quality difference compared to int8 on Blackwell GPUs."
                ),
                "suggestion": "Switch KV Precision to int8",
                "fix_field": "kv",
                "fix_value": "int8",
            }
        )

    # 4. System RAM pressure: PLE in RAM + RAM conversation cache
    if ple_io == "ram" and ram_gb < 44.0:
        warnings.append(
            {
                "severity": "warn",
                "field": "ple_io",
                "title": f"RAM PLE (~11 GB) is tight on {ram_gb:.0f} GB system RAM",
                "message": (
                    f"Keeping Qwen4's lookup table in RAM uses ~11 GB on top of model weights and your OS. "
                    f"SSD Direct keeps your {ram_gb:.0f} GB PC responsive."
                ),
                "suggestion": "Switch PLE I/O to SSD Direct",
                "fix_field": "ple_io",
                "fix_value": "direct",
            }
        )
    elif ple_io == "ram" and conv_mib >= 8192 and ram_gb <= 68.0:
        warnings.append(
            {
                "severity": "warn",
                "field": "ple_io",
                "title": f"RAM PLE + {_ram_kv_badge(conv_mib)} RAM KV cache may crowd {ram_gb:.0f} GB RAM",
                "message": (
                    f"Pinning ~11 GB PLE in RAM alongside a {_ram_kv_badge(conv_mib)} RAM conversation cache leaves "
                    f"less headroom for browsers and IDEs. Either drop RAM cache to 4096 MiB (solo) or use SSD Direct."
                ),
                "suggestion": "Switch PLE I/O to SSD Direct",
                "fix_field": "ple_io",
                "fix_value": "direct",
            }
        )

    if conv_mib > 0 and (conv_mib / 1024.0) > (ram_gb * 0.40):
        safe_conv = rec_flags["conversation_cache_mib"]
        warnings.append(
            {
                "severity": "warn",
                "field": "conversation_cache_mib",
                "title": f"RAM Conversation Cache ({_ram_kv_badge(conv_mib)}) is very large for {ram_gb:.0f} GB RAM",
                "message": (
                    f"Allocating over 40% of total RAM to paused chats can cause OS paging and freezes."
                ),
                "suggestion": f"Set RAM Cache to {safe_conv} MiB",
                "fix_field": "conversation_cache_mib",
                "fix_value": safe_conv,
            }
        )

    # 5. Low Windows VRAM reserve
    if is_win and reserve_mib < 1024:
        warnings.append(
            {
                "severity": "warn",
                "field": "vram_reserve_mib",
                "title": f"Low Windows VRAM reserve ({reserve_mib} MiB)",
                "message": (
                    "Leaving under 1024 MiB for Windows desktop compositing can cause screen stutter, browser crashes, "
                    "or NVIDIA driver timeouts during heavy generation."
                ),
                "suggestion": f"Set VRAM Reserve to {rec_flags['vram_reserve_mib']} MiB",
                "fix_field": "vram_reserve_mib",
                "fix_value": rec_flags["vram_reserve_mib"],
            }
        )

    # 6. Resident experts on <= 44 GB VRAM
    if resident_experts and vram_gb < 45.0:
        warnings.append(
            {
                "severity": "error",
                "field": "resident_experts",
                "title": "Force --resident-experts will likely OOM on this GPU",
                "message": (
                    f"Forcing all MoE experts into VRAM on a {vram_gb:.0f} GB GPU leaves no room for KV cache on "
                    f"35B+ packs. Uncheck it so Basalt automatically caches hot experts."
                ),
                "suggestion": "Disable --resident-experts",
                "fix_field": "resident_experts",
                "fix_value": False,
            }
        )

    return {
        "ok": True,
        "mode": rec["mode"],
        "mode_name": rec["meta"]["name"],
        "is_custom": len(custom_fields) > 0,
        "custom_fields": custom_fields,
        "recommended_flags": rec_flags,
        "warnings": warnings,
        "hardware_summary": f"{gpu_label} · {vram_gb:.0f} GB VRAM · {ram_gb:.0f} GB RAM",
        "plain_explanations": build_friendly_explanations(effective, hw),
    }


def recommend_all(
    hw: Dict[str, Any],
    selected_model: Optional[str] = None,
    ultracode_model: str = "claude-opus-5-5",
) -> Dict[str, Any]:
    """Return recommendations for all workload modes keyed by mode id."""
    return {
        m["id"]: recommend_flags(
            m["id"], hw, selected_model=selected_model, ultracode_model=ultracode_model
        )
        for m in WORKLOAD_MODES
    }
