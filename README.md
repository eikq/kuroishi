# Kuroishi Studio (黒石)

**Weightless, 0-VRAM desktop studio, 1-click installer, and coding-agent monitor for the Basalt Blackwell LLM engine.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10–3.14](https://img.shields.io/badge/Python-3.10%E2%80%933.14-3776AB.svg)](pyproject.toml)
[![Dependencies: Zero](https://img.shields.io/badge/Pip%20Dependencies-0%20(stdlib%20only)-2ea44f.svg)](pyproject.toml)
[![GPU: NVIDIA Blackwell](https://img.shields.io/badge/NVIDIA%20Blackwell-sm__120%20%2F%20sm__121-76B900.svg)](#requirements--hardware-compatibility)

> **Unofficial Project Notice:** Kuroishi is an independent, open-source community project built around the MIT-licensed [`jesdga95/basalt`](https://github.com/jesdga95/basalt) inference engine. It is **not affiliated with or endorsed by** Basalt, Anthropic, or NVIDIA. Kuroishi does not bundle Basalt binaries, CUDA runtimes, or model weights.

---

## App Preview

### Live Agent Sessions Monitor (Claude Code Chat, Tool Calls, Session Summary & Live Code Diffs)

![Kuroishi Studio Agent Sessions Monitor](docs/screenshots/agent-sessions-dark.png)

| 5-Step Guided Setup — Pick Your Work & Auto-Tuning | Pure-White Light Mode — Live Dashboard & Telemetry |
| :---: | :---: |
| ![Kuroishi Studio 5-Step Guided Setup Wizard](docs/screenshots/setup-wizard-work.png) | ![Kuroishi Studio Light Dashboard](docs/screenshots/dashboard-light.png) |
| **Dark Mode — Manual Overrides with Live Hardware Warnings** | **Model Hub — Official & Live Hugging Face Packs** |
| ![Kuroishi Studio Manual Override Warnings](docs/screenshots/settings-warnings-dark.png) | ![Kuroishi Studio Model Hub](docs/screenshots/model-hub.png) |

---

## Workspace Overview

| View | What It Provides |
|---|---|
| **API & Traffic Dashboard** *(Light & Dark)* | Live `tok/s`, TTFT, speculative draft acceptance, VRAM/RAM expert cache hit %, live GPU power & **Estimated Electricity Cost** (`kWh`, `$/hr`, `$/1M tokens`), and 1-click Copy Benchmark |
| **Agent Sessions Monitor** | Live multi-slot read-only viewer for local Claude Code & coding-agent transcripts with 1-row **Session Summary Strip** (Tokens, Input/Cached/Output, Cache Hit %, Wall & Active Time, Files Changed, Copy Summary), **Tasks**, **Plan**, **Diff**, and inline image previews |
| **Model Hub** | Curated official `jesdga/*-Basalt` packs, live Hugging Face search (including community models), accurate active VRAM/RAM fitment badges, and resumable downloads |
| **5-Step Guided Setup Wizard** | Auto-detects your GPU & RAM, installs Basalt + a starter model, asks **what kind of work you want to do**, auto-tunes context size & memory with plain-English explanations, and lets you customize manually with live hardware safety warnings |

---

## Quickstart

### Option 1 — Universal (`uvx` / `pipx` / Source — Windows & Linux)

Zero pip dependencies means cold installs finish in seconds:

```bash
# Try instantly without cloning (requires uv)
uvx --from git+https://github.com/eikq/kuroishi kuroishi

# Try on any Mac, Linux, or Windows PC without a Blackwell GPU (interactive demo mode)
uvx --from git+https://github.com/eikq/kuroishi kuroishi --demo

# Or install globally with pipx
pipx install git+https://github.com/eikq/kuroishi && kuroishi
```

Or run from an editable local checkout:

```bash
git clone https://github.com/eikq/kuroishi.git
cd kuroishi
pip install -e .
kuroishi
```

### Option 2 — Windows 1-Click Installer

Run in PowerShell (auto-installs via `uv`, `pipx`, or an isolated `.venv` in `%LOCALAPPDATA%\Kuroishi\app` and creates a Desktop shortcut):

```powershell
irm https://raw.githubusercontent.com/eikq/kuroishi/main/install.ps1 | iex
```

From a cloned checkout on Windows, you can also double-click **`Kuroishi.vbs`** (silent windowless launch) or **`Kuroishi.bat`** (with console output), or create a Desktop shortcut manually:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File Create-Desktop-Shortcut.ps1
# or via CLI:
kuroishi --install-desktop
```

### Option 3 — Linux (x64 & DGX Spark ARM64)

```bash
curl -fsSL https://raw.githubusercontent.com/eikq/kuroishi/main/install.sh | bash
```

To register an application menu launcher (`~/.local/share/applications/kuroishi.desktop`) at any time:

```bash
kuroishi --install-desktop
```

---

## How to Use Kuroishi Studio (Friendly Step-by-Step Guide)

New to running local AI models? You don't need to memorize CLI flags — Kuroishi Studio walks you through everything in plain English:

### 1. Open Kuroishi Studio & Follow the 5-Step Setup Wizard
The first time you run `kuroishi` (or whenever you click **Setup Wizard** in Settings), a 5-step guide opens automatically:
1. **Hardware:** Checks your NVIDIA Blackwell GPU, VRAM, system RAM, driver, and CUDA 13 runtime and shows which memory tier your PC unlocks.
2. **Engine:** Click **Download Latest Basalt** to install the official `jesdga95/basalt` binary automatically (or link an existing folder).
3. **Model:** Pick a starter `.basalt` pack — every card shows a clear fit badge for your exact GPU & RAM, and downloads can be paused and resumed anytime.
4. **Your Work:** Tell Kuroishi Studio what kind of work you want to do:
   - **Claude Code** — smooth everyday coding with fast replies.
   - **Max Thinking (Solo)** — maximum reasoning depth (`--effort max`) and huge `512K–1M` context for one tough problem at a time, with zero multi-agent queue waits.
   - **Claude Code Ultra** — parallel multi-agent workflows (`--effort ultracode`) for big multi-file projects.
   - **Coding Agents** — snappy tool calling for Codex CLI, Cline, Roo Code, and Aider.
   - **Web & Multi-Chat** — run several chat tabs at once in Open WebUI, Cherry Studio, or Basalt's built-in chat.
   - **Background Mode** — keeps extra GPU memory free so games, Blender, or video editing stay smooth.
   - Underneath your choice, Kuroishi Studio explains **every auto-tuned setting in plain English** (Memory Length, Memory Precision, Parallel Workers, Lookup Table, Reserved Answer Space, and Safety Buffer).
5. **Launch:** Click **Load Model**, then click **Copy** on the ready-to-paste command for Claude Code, Codex/Cline/Roo, or OpenAI/Anthropic API clients.

### 2. Want to Customize Settings Manually? (With Live Safety Warnings)
You are always in control. Expand **Customize Manually** in Step 4 of the wizard — or edit any slider/dropdown in **Workloads & Settings**:
- **Memory Length (Context Size):** How much code and chat history the AI remembers at once (`64K` up to `1M` tokens). Bigger context uses more GPU VRAM.
- **Memory Precision (KV Cache):** Keep `int8` for lossless speed and multi-agent work, or switch to `nvfp4` in solo mode to fit a full `1M` context window on a 24 GB GPU.
- **Parallel Workers (Slots):** `1` slot gives maximum solo speed; `2–4` slots let multiple agents or chat tabs run side-by-side.
- **Live Safety Warnings:** If a manual choice is tight or risky for your detected GPU/RAM (for example, `1M` context with `int8` KV on 24 GB VRAM), an instant amber/red warning explains *why* and offers a 1-click **Apply Safe Value** button or **Reset to Auto-Recommended** — while still letting you keep your manual override if you want.

### 3. Stay Up to Date & Explore More Models
- **Automatic Basalt Engine Updates:** Kuroishi Studio checks `jesdga95/basalt` releases automatically every 6 hours and only installs updates when no generation is running (your downloaded models are never touched).
- **Live Model Hub Search:** Open **Model Hub** to browse official `jesdga/*` packs or search Hugging Face live for any `basalt`-tagged community model (including fine-tunes, compact quants, or uncensored/abliterated community packs) — or paste any `owner/repo` ID directly.
- **Monitor Agents & Electricity Cost:** Switch to **Agent Sessions** to watch live Claude Code tasks, plans, diffs, token totals, and active time, or check **API & Traffic** for real-time `tok/s`, cache hit rate, and estimated wall electricity cost (customize your local kWh rate and currency in **Workloads & Settings**).

---

## Requirements & Hardware Compatibility

Kuroishi manages the upstream [`jesdga95/basalt`](https://github.com/jesdga95/basalt) engine, which targets **NVIDIA Blackwell (`sm_120` / `sm_121`) GPUs exclusively**.

### Supported Hardware & Software

| Component | Requirement |
|---|---|
| **GPU (Required)** | **NVIDIA Blackwell (`sm_120` / `sm_121`) only** — RTX 5070 Ti / 5080 (16 GB), RTX 5090 Laptop (24 GB), RTX 5090 (32 GB), RTX PRO 6000 / DGX Spark GB10 (96–128 GB) |
| **Operating System** | Windows 10/11 x64, or Linux x64 / ARM64 (DGX Spark) — *prebuilt Linux Basalt archives require glibc 2.38+ / GCC 13+ `libstdc++` (Ubuntu 24.04+; Ubuntu 22.04 needs Docker or building Basalt from source)* |
| **NVIDIA Driver** | **R580+** *(Linux note: avoid buggy `615.x` releases prior to `615.71.09`; Kuroishi's preflight flags this automatically)* |
| **CUDA Runtime** | **CUDA 13** runtime (`cudart` / `cublas` 13.x installed on system `PATH` / `LD_LIBRARY_PATH` — Basalt release archives do not bundle CUDA libraries) |
| **Python** | **Python 3.10–3.14** to run Kuroishi (**Python 3.12+** recommended for `basalt serve`) |
| **Desktop Shell** | Microsoft Edge, Google Chrome, Chromium, or Brave for `--app` mode *(falls back cleanly to your default browser)* |

### Tested Hardware Matrix

| Hardware / OS | Status | Notes |
|---|---|---|
| **Windows 11 x64 + RTX 5090 Laptop (24 GB VRAM / 64 GB RAM)** | **Verified Live** | `182.7 t/s` solo `512K int8` (`--ple-io ram`), `176.5 t/s` solo `1M nvfp4`, `256K` 2-slot Ultracode (`302–329 t/s` combined) |
| **Linux x64 (Ubuntu 24.04+) + RTX 5080 / 5090** | **CI Tested · Needs Live Testers** | Tar-slip safe installer, systemd/desktop launcher & preflight covered by CI; live reports welcome in Discussions |
| **Linux ARM64 (DGX Spark GB10)** | **CI Tested · Needs Live Testers** | `linux-arm64.tar.gz` asset selection & 48–128 GB `1M` presets ready; community verification welcome |
| **macOS / Non-Blackwell PCs** | **UI Demo Only (`--demo`)** | Run `kuroishi --demo` to explore the 3-pane Agent Sessions monitor & 5-step wizard with mock telemetry |

### Not Supported

- **NVIDIA RTX 40 / 30 / 20 series (`sm_89`, `sm_86`, `sm_75` and older)** — unsupported by the upstream Basalt Blackwell kernels.
- **AMD GPUs & Apple Silicon** — unsupported by Basalt.
- Kuroishi's built-in First-Run Preflight detects non-Blackwell GPUs, missing CUDA 13 libraries, old drivers, and Python `< 3.12` before downloading anything.

### Hardware-Tuned Basalt `v0.7.0` Presets

Kuroishi detects GPU VRAM, OS, and host RAM and tunes Basalt `v0.7.0` flags automatically (`--kv int8` and `--fit-max-tokens` across all presets; `--vision dynamic` on active coding/chat presets, and `--vision cpu` in **Background Mode** so background sessions never borrow GPU expert-cache slots):

| Blackwell GPU Tier | Mode | Pooled Context | Parallel Slots (`--max-running`) | VRAM Reserve (`Win / Linux`) |
|---|---|---:|---:|---|
| **16 GB** (RTX 5070 Ti / 5080) | Claude Code / Ultra / Max Think | `128K` / `128K` / `256K` | `1` / `2` / `1` | `2048 / 1024 MiB` |
| **24 GB** (RTX 5090 Laptop) | Claude Code / Ultra / Max Think | `256K` / `256K` / `512K` | `1` / `2` *(DFlash 2)* / `1` *(Solo)* | `2048 / 1024 MiB` |
| **32 GB** (RTX 5090) | Claude Code / Ultra / Max Think | `512K` / `256K` / `512K` | `1` / `2` / `1` | `1600 / 768 MiB` |
| **48–128 GB** (RTX PRO 6000 / DGX Spark GB10) | Claude Code / Ultra / Max Think | `512K` / `256K` / `1M` | `1` / `4` / `1` | `1600 / 768 MiB` |

- **Max Thinking (Solo):** Pushes single-stream depth without Ultracode multi-agent queues — `--max-running 1` (full 8-row DFlash 2 bursts), lossless `--kv int8` at **`512K` (`24–32 GB`) / `1M` (`48+ GB`)**, `--answer-room 32768`, `--ple-io ram` + lean `4 GiB` RAM KV + `16 GiB` Disk KV on `48+ GB` RAM hosts, and `CLAUDE_CODE_DISABLE_WORKFLOWS=1` + `claude --effort max`. *(On 24 GB GPUs you can also pick `--kv nvfp4` + `1M` in Advanced Settings for full 1,048,576-token solo sessions.)*
- **Host-RAM KV & PLE scaling (independent of GPU VRAM):** RAM conversation KV parking and `--ple-io` scale automatically from system RAM — `32 GB` RAM -> `4 GiB` RAM KV (`8` slots) + `--ple-io direct`; `48–64 GB` RAM -> `8 GiB` RAM KV (`12` slots) + `--ple-io direct`; `96+ GB` RAM -> `16 GiB` RAM KV (`24` slots) + `--ple-io ram`, paired with `16 GiB` NVMe Disk KV (`--conversation-cache-disk-mib 16384`) on Claude Code / Ultra presets.
- **Additional presets:** **Coding Agents** (Codex CLI, Cline, Roo Code, Aider), **Web & Multi-Chat** (Open WebUI, Cherry Studio, Basalt built-in UI), and **Background Mode** (generous VRAM reserve + `--vision cpu` alongside games, Blender, or video editors).

---

## Key Features

### Why `0 MiB` UI VRAM Matters

Electron-based AI desktop apps spin up a GPU-composited Chromium shell that typically reserves **150–400+ MiB of VRAM** and creates WDDM display-scheduling contention on Windows right when your MoE expert cache and KV pool need every megabyte.

Kuroishi launches your installed Edge, Chrome, Chromium, or Brave browser in standalone `--app` mode with `--disable-gpu --disable-gpu-compositing` and an isolated user-data profile (`%LOCALAPPDATA%\Kuroishi\webview_profile` on Windows, `~/.local/share/kuroishi/webview_profile` on Linux). The UI uses **`0 MiB` of GPU VRAM**, requires **zero Electron binaries**, has **zero third-party pip dependencies**, and loads zero external CDNs.

### Built for Day-One Setup & Daily Local Coding

- **5-Step Guided Setup Wizard:** Opens automatically when no Basalt engine or `.basalt` model is present:
  1. **Hardware:** Verifies Blackwell GPU (`sm_120`/`sm_121`), NVIDIA driver, CUDA 13 runtime, Python 3.12+, RAM, and disk space.
  2. **Engine:** Links an existing Basalt directory or downloads and extracts the matching official `jesdga95/basalt` release (`windows-x64.zip`, `linux-x64.tar.gz`, or `linux-arm64.tar.gz`).
  3. **Model:** Scores 3 curated starter packs (`Qwen4-35B-A3B-NVFP4` · `32.02 GiB`, `Inkling-2-Mini-NVFP4-MX8` · `18.26 GiB`, `Qwen3.8-27B-QUASAR-NVFP4` · `19.70 GiB`) against your hardware with resumable 1-click download.
  4. **Your Work:** Asks what kind of work you want to do, auto-tunes context size, KV precision, slots, and caches with plain-English explanations, and supports manual overrides with live hardware safety warnings.
  5. **Launch:** Loads the model and gives copy-paste setup snippets matched to your chosen work profile (`--effort max`, `--effort ultracode`, Codex/Cline/Roo, or OpenAI/Anthropic API on `http://127.0.0.1:8080`).
- **Estimated Electricity Cost Tracker:** Integrates real NVML GPU board power (`power_w` polled from Basalt `/metrics`, clamped to `dt <= 10 s` so system sleep never adds phantom energy) using a transparent, configurable wall-power model:
  - `est_wall_w = (gpu_w + system_overhead_w) / psu_efficiency` (defaults: `$0.15/kWh`, `65 W` system overhead, `90%` PSU efficiency — configurable in **Workloads & Settings**).
  - Surfaces live GPU vs. estimated wall watts, accumulated `kWh`, estimated total & GPU-only cost, hourly burn rate, and **`$/1M tokens`** on **API & Traffic** and in **Copy Benchmark**, with 1-click **Reset Energy** (`POST /api/energy/reset`). Reports `has_power_data: false` cleanly when idle/stopped.
- **Hardware-Tuned `v0.7.0` Presets:** Dynamic shared pooled KV (`128K`–`512K`), multi-slot parallel execution, RAM + NVMe Disk KV conversation parking, `--ple-io direct|ram`, `--fit-max-tokens`, and `--vision dynamic` (`--vision cpu` in Background Mode).
- **Model Hub with Real VRAM / RAM Fitment:** Curated official `jesdga/*-Basalt` packs (`Qwen4-35B-A3B`, `Inkling 2 Mini`, `Qwen3.8-Flash-Next`, `Qwen3.8-27B`, `Gemma 4`, `DeepSeek-V4.1-Flash`, `Hy4-flash`, `Qwen3.6-35B-A3B`), live Hugging Face search, accurate active-weight fitment badges (`Fits in VRAM`, `VRAM + RAM Hybrid`, `Too Large`), and resumable HTTP `Range` downloads with Pause / Resume / Cancel.
- **Idle-Only Engine Auto-Updater:** Checks `jesdga95/basalt` releases safely, skips git checkouts, and defers updates automatically while requests are in flight.
- **Live Multi-Slot Agent Sessions Monitor & Session Summary:** Read-only monitor for local Claude Code (`~/.claude/projects/`) and coding-agent transcripts featuring:
  - **Session Summary Strip & Inspector Metrics:** Live **Total Tokens** with full **Input / Cached / Output** breakdown and **Cache Hit %**, **Wall Time vs. Active Work Time**, subagents, turns, tool calls, compactions, **Files Changed**, optional live **Est. Power** for the active run, and 1-click **Copy Summary** (Markdown).
  - **`[ Main | All ]` Scope Toggle & Live Inspector:** 1-line aligned tool rows, live multi-slot `tok/s` telemetry, **Tasks**, **Plan**, **Diff**, and **Inline Image Previews** with full-size lightbox.
- **Pure-White Light & Obsidian Dark Themes:** Crisp, distraction-free workspace with collapsible sidebar (auto-slim in Agent Sessions), zero external fonts/CDNs, and zero `backdrop-filter` overhead.

---

## CLI Reference & Configuration

```text
kuroishi [options]

  --host HOST         Bind address (default: 127.0.0.1)
  --port PORT         Bind port (default: 7860)
  --allow-remote      Allow non-loopback --host binding (UNAUTHENTICATED — trusted LAN only)
  --no-window         Serve HTTP UI only without opening a desktop window
  --install-desktop   Create Desktop / Applications menu launcher and exit
  --auto-start        Load the configured Basalt model immediately on startup
  --wait-bind SEC     Wait/retry binding the HTTP port (used during self-restart)
  --version           Print Kuroishi version and exit
```

- **Per-user data directory:** `%LOCALAPPDATA%\Kuroishi` (Windows) or `~/.local/share/kuroishi` (Linux), overridable via `KUROISHI_DATA_DIR`.
- **Engine path override:** Set `BASALT_ENGINE_DIR` to point Kuroishi at a specific Basalt installation.
- **Non-destructive config migration:** On first launch, if no Kuroishi config exists yet, prior local settings and optional Hugging Face token are migrated automatically without modifying older directories.

---

## Security & Privacy Model

Kuroishi is local-first by design — **zero telemetry, zero analytics, zero bundled binaries or weights**. See [SECURITY.md](SECURITY.md) for full details and vulnerability reporting.

- **Loopback-only by default:** Binds strictly to `127.0.0.1:7860` and refuses non-loopback addresses (`0.0.0.0`, LAN IPs) unless `--allow-remote` is explicitly passed.
- **DNS-rebinding & CSRF defenses:** Every static and `/api/*` request validates the HTTP `Host` header against allowed loopback hosts (`403` on mismatch). All mutating `POST /api/*` routes enforce `Sec-Fetch-Site` (`same-origin` / `none`), localhost `Origin` matching, `Content-Type: application/json` (`415` otherwise), and a `1 MiB` body limit (`413`).
- **Hardened response headers & path safety:** Serves strict `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`; guards static paths with `Path.is_relative_to()`; validates HF `repo_id` syntax; and blocks ZipSlip/TarSlip archive traversal during engine extraction.
- **Token & transcript hygiene:** Optional Hugging Face tokens are stored locally (`0600` on POSIX) with `Authorization` stripped on cross-host redirects. Inline image previews allowlist 16-hex SHA-256 IDs and reject `.svg`.
- **Safe coding-agent defaults:** `--dangerously-skip-permissions` is **off by default** and must be explicitly enabled by the user only for trusted or disposable repositories. `ANTHROPIC_MODEL` in generated snippets is a local alias routed to your local Basalt model over `127.0.0.1`.

---

## Development & Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines (pure Python stdlib backend, `0 MiB` UI VRAM frontend, strict separation from upstream Basalt binaries/weights).

```bash
python -c "import glob, py_compile; [py_compile.compile(p, doraise=True) for p in sorted(glob.glob('src/kuroishi/*.py') + glob.glob('tests/*.py'))]"
python -m unittest discover -s tests -v
node --check src/kuroishi/ui/app.js
```

---

## License & Attribution

- **Kuroishi:** Licensed under the **MIT License** — see [LICENSE](LICENSE).
- **Upstream Inference Engine:** Credit and thanks to **Jesús Gulfo** and the contributors of [`jesdga95/basalt`](https://github.com/jesdga95/basalt) (MIT License).
- **Model Weights:** Downloaded `.basalt` model packs hosted on Hugging Face remain governed by their respective upstream model licenses (such as Apache-2.0, Gemma Terms of Use, or DeepSeek Model License).
- **Trademarks:** *Claude* and *Anthropic* are trademarks of Anthropic, PBC. *NVIDIA*, *CUDA*, and *Blackwell* are trademarks of NVIDIA Corporation. Kuroishi is an independent community project and is not affiliated with or endorsed by Basalt, Anthropic, or NVIDIA.
