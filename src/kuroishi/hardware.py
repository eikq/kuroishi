"""Cross-platform hardware detection (GPU, VRAM, CUDA 13, Driver, RAM, CPU, Disk) & preflight."""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .paths import is_valid_engine_dir

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_HW_LOCK = threading.Lock()
_LAST_GPU_STATE: Dict[str, Any] = {
    "gpu_name": "Detecting GPU...",
    "compute_cap": "",
    "is_blackwell": False,
    "vram_total_mib": 24576,
    "vram_free_mib": 0,
    "vram_used_mib": 0,
    "util_pct": 0,
    "temp_c": 0,
    "power_w": 0.0,
    "driver_version": "",
    "cuda_version": "",
    "cuda_13_ok": False,
    "nvidia_smi_ok": False,
    "last_gpu_poll_ts": 0.0,
}


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _detect_ram() -> Dict[str, float]:
    if os.name == "nt":
        try:
            mem = _MemoryStatusEx()
            mem.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                gib = 1024.0 ** 3
                return {
                    "ram_total_gib": round(mem.ullTotalPhys / gib, 2),
                    "ram_free_gib": round(mem.ullAvailPhys / gib, 2),
                }
        except Exception:
            pass
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
        total_kb = re.search(r"MemTotal:\s+(\d+)\s+kB", meminfo)
        avail_kb = re.search(r"MemAvailable:\s+(\d+)\s+kB", meminfo)
        if total_kb:
            return {
                "ram_total_gib": round(int(total_kb.group(1)) / (1024.0 * 1024.0), 2),
                "ram_free_gib": round(
                    int(avail_kb.group(1)) / (1024.0 * 1024.0), 2
                )
                if avail_kb
                else 0.0,
            }
    except Exception:
        pass
    return {"ram_total_gib": 0.0, "ram_free_gib": 0.0}


def _detect_cpu() -> Dict[str, Any]:
    avx2 = False
    avx512 = False
    cpu_name = ""

    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            avx2 = bool(k32.IsProcessorFeaturePresent(40))
            avx512 = bool(k32.IsProcessorFeaturePresent(41))
        except Exception:
            pass
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                cpu_name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except Exception:
            pass
    else:
        try:
            txt = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
            flags_m = re.search(r"^flags\s*:\s*(.+)$", txt, re.MULTILINE)
            if flags_m:
                flags = set(flags_m.group(1).split())
                avx2 = "avx2" in flags
                avx512 = "avx512f" in flags
            name_m = re.search(r"^model name\s*:\s*(.+)$", txt, re.MULTILINE)
            if name_m:
                cpu_name = name_m.group(1).strip()
        except Exception:
            pass

    return {
        "cpu_name": cpu_name or "CPU",
        "cpu_threads": os.cpu_count() or 1,
        "avx2": avx2,
        "avx512": avx512,
    }


def _detect_disk(target_dir: Optional[str | Path]) -> Dict[str, Any]:
    probe_path = Path(target_dir) if target_dir else Path(os.path.abspath(os.sep))
    while not probe_path.exists() and probe_path.parent != probe_path:
        probe_path = probe_path.parent
    try:
        usage = shutil.disk_usage(probe_path)
        gib = 1024.0 ** 3
        drive = os.path.splitdrive(str(probe_path))[0] or str(probe_path)
        return {
            "disk_path": str(probe_path),
            "disk_drive": drive,
            "disk_free_gib": round(usage.free / gib, 2),
            "disk_total_gib": round(usage.total / gib, 2),
        }
    except Exception:
        return {
            "disk_path": str(probe_path),
            "disk_drive": "",
            "disk_free_gib": 0.0,
            "disk_total_gib": 0.0,
        }


def _check_blackwell(name: str, compute_cap: str) -> bool:
    try:
        if compute_cap:
            major = int(compute_cap.split(".")[0])
            if major >= 12:
                return True
            if major > 0:
                return False
    except (ValueError, IndexError):
        pass
    low = (name or "").lower()
    return any(tok in low for tok in ("rtx 50", "blackwell", "rtx pro 6000", "gb10", "b200", "b100"))


def parse_driver_version(version: str) -> Tuple[int, int]:
    """Parse an NVIDIA driver version string like '580.42.01' into (major, minor)."""
    m = re.search(r"(\d+)(?:\.(\d+))?", str(version or ""))
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2) or 0))


def parse_driver_version_triple(version: str) -> Tuple[int, int, int]:
    """Parse an NVIDIA driver version string like '615.71.09' into (major, minor, patch)."""
    m = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(version or ""))
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0))


def probe_cuda_13_runtime() -> Dict[str, Any]:
    """Check whether CUDA 13 runtime libraries (cudart / cublas) are present without touching the GPU."""
    cudart = ""
    cublas = ""
    source = ""

    if os.name == "nt":
        search_dirs: List[Path] = []
        for env_key, env_val in os.environ.items():
            if (env_key == "CUDA_PATH" or env_key.startswith("CUDA_PATH_V13")) and env_val:
                search_dirs.append(Path(env_val) / "bin")
                search_dirs.append(Path(env_val) / "bin" / "x64")

        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        cuda_root = pf / "NVIDIA GPU Computing Toolkit" / "CUDA"
        if cuda_root.is_dir():
            for d in sorted(cuda_root.glob("v13*"), reverse=True):
                search_dirs.append(d / "bin")
                search_dirs.append(d / "bin" / "x64")

        for part in os.environ.get("PATH", "").split(os.pathsep):
            if part.strip():
                search_dirs.append(Path(part.strip()))

        seen: set[str] = set()
        for d in search_dirs:
            key = str(d).lower()
            if key in seen or not d.is_dir():
                continue
            seen.add(key)
            if not cudart:
                hits = sorted(d.glob("cudart64_13*.dll"))
                if hits:
                    cudart = str(hits[0])
                    source = str(d)
            if not cublas:
                hits = sorted(d.glob("cublas64_13*.dll"))
                if hits:
                    cublas = str(hits[0])
                    source = source or str(d)
            if cudart and cublas:
                break
    else:
        search_dirs = []
        for env_key in ("CUDA_HOME", "CUDA_PATH"):
            val = os.environ.get(env_key, "").strip()
            if val:
                search_dirs.append(Path(val) / "lib64")
        for base in (Path("/usr/local"),):
            if base.is_dir():
                for d in sorted(base.glob("cuda-13*"), reverse=True):
                    search_dirs.append(d / "lib64")
        search_dirs.extend(
            [
                Path("/usr/local/cuda/lib64"),
                Path("/usr/lib/x86_64-linux-gnu"),
                Path("/usr/lib/aarch64-linux-gnu"),
                Path("/usr/lib64"),
            ]
        )
        for part in os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep):
            if part.strip():
                search_dirs.append(Path(part.strip()))

        for d in search_dirs:
            if not d.is_dir():
                continue
            if not cudart:
                hits = sorted(d.glob("libcudart.so.13*"))
                if hits:
                    cudart = str(hits[0])
                    source = str(d)
            if not cublas:
                hits = sorted(d.glob("libcublas.so.13*"))
                if hits:
                    cublas = str(hits[0])
                    source = source or str(d)
            if cudart and cublas:
                break

        if not cudart:
            lib = ctypes.util.find_library("cudart")
            if lib and "13" in lib:
                cudart = lib
                source = source or "ldconfig"
        if not cublas:
            lib = ctypes.util.find_library("cublas")
            if lib and "13" in lib:
                cublas = lib
                source = source or "ldconfig"

    return {
        "found": bool(cudart and cublas),
        "partial": bool(cudart or cublas),
        "cudart": cudart,
        "cublas": cublas,
        "source": source,
    }


def check_python_for_serve() -> Dict[str, Any]:
    """Verify Python >= 3.12 availability for `basalt serve` virtual environments."""
    cur_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 12):
        return {
            "ok": True,
            "version": cur_ver,
            "min_version": "3.12",
            "severity": "ok",
            "message": f"Python {cur_ver} meets Basalt serve requirement (3.12+).",
        }
    alt = ""
    for cand in ("python3.14", "python3.13", "python3.12"):
        found = shutil.which(cand)
        if found:
            alt = found
            break
    if alt:
        return {
            "ok": True,
            "version": cur_ver,
            "min_version": "3.12",
            "alt_python": alt,
            "severity": "warn",
            "message": f"Running Kuroishi on Python {cur_ver}; found {Path(alt).name} for Basalt serve.",
        }
    return {
        "ok": False,
        "version": cur_ver,
        "min_version": "3.12",
        "severity": "warn",
        "message": f"Python {cur_ver} detected. Basalt serve recommends Python 3.12+ when creating .venv.",
    }


def poll_gpu_nvidia_smi() -> Dict[str, Any]:
    """Run nvidia-smi once to refresh GPU, VRAM, temperature, power, and CUDA 13 status."""
    if os.environ.get("KUROISHI_SKIP_NVIDIA_SMI", "") == "1":
        return get_cached_gpu_state()

    query_cmd = [
        "nvidia-smi",
        "--query-gpu=name,compute_cap,memory.total,memory.free,memory.used,utilization.gpu,temperature.gpu,power.draw,driver_version",
        "--format=csv,noheader,nounits",
    ]
    updated = dict(_LAST_GPU_STATE)
    try:
        out = subprocess.check_output(
            query_cmd,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=CREATE_NO_WINDOW,
        ).strip()
        parts = [p.strip() for p in out.splitlines()[0].split(",")]
        if len(parts) >= 9:
            gpu_name = parts[0]
            compute_cap = parts[1]
            vram_total = int(float(parts[2]))
            vram_free = int(float(parts[3]))
            vram_used = int(float(parts[4]))
            util_pct = int(float(parts[5])) if parts[5] not in ("[N/A]", "N/A", "") else 0
            temp_c = int(float(parts[6])) if parts[6] not in ("[N/A]", "N/A", "") else 0
            power_w = (
                round(float(parts[7]), 1)
                if parts[7] not in ("[N/A]", "N/A", "")
                else 0.0
            )
            driver_version = parts[8]
            updated.update(
                {
                    "gpu_name": gpu_name,
                    "compute_cap": compute_cap,
                    "is_blackwell": _check_blackwell(gpu_name, compute_cap),
                    "vram_total_mib": vram_total,
                    "vram_free_mib": vram_free,
                    "vram_used_mib": vram_used,
                    "util_pct": util_pct,
                    "temp_c": temp_c,
                    "power_w": power_w,
                    "driver_version": driver_version,
                    "nvidia_smi_ok": True,
                    "last_gpu_poll_ts": time.time(),
                }
            )
    except Exception:
        updated["nvidia_smi_ok"] = False
        updated["last_gpu_poll_ts"] = time.time()

    # Check CUDA driver version from nvidia-smi header only if unknown or every 120s
    if updated.get("nvidia_smi_ok") and (
        not updated.get("cuda_version")
        or (time.time() - updated.get("last_cuda_check_ts", 0.0) > 120)
    ):
        try:
            hdr = subprocess.check_output(
                ["nvidia-smi"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
                creationflags=CREATE_NO_WINDOW,
            )
            m = re.search(r"CUDA(?:\s+UMD)?\s+Version:\s*([\d.]+)", hdr, re.IGNORECASE)
            if m:
                cuda_ver = m.group(1)
                cuda_major = int(cuda_ver.split(".")[0])
                updated["cuda_version"] = cuda_ver
                updated["cuda_13_ok"] = cuda_major >= 13
                updated["last_cuda_check_ts"] = time.time()
        except Exception:
            pass

    with _HW_LOCK:
        _LAST_GPU_STATE.update(updated)
        return dict(_LAST_GPU_STATE)


def get_cached_gpu_state() -> Dict[str, Any]:
    """Return the most recently polled GPU metrics without invoking nvidia-smi."""
    with _HW_LOCK:
        return dict(_LAST_GPU_STATE)


def detect_hardware(
    models_dir: Optional[str | Path] = None,
    skip_nvidia_smi: bool = False,
) -> Dict[str, Any]:
    """Return full detected hardware profile (GPU, VRAM, RAM, CPU, CUDA 13, Disk)."""
    skip = skip_nvidia_smi or (os.environ.get("KUROISHI_SKIP_NVIDIA_SMI", "") == "1")
    gpu = get_cached_gpu_state() if skip else poll_gpu_nvidia_smi()
    if not gpu.get("nvidia_smi_ok") and gpu.get("last_gpu_poll_ts", 0.0) == 0.0 and not skip:
        gpu = poll_gpu_nvidia_smi()

    ram = _detect_ram()
    cpu = _detect_cpu()
    disk = _detect_disk(models_dir)

    vram_total_gib = round(gpu.get("vram_total_mib", 0) / 1024.0, 2)
    vram_free_gib = round(gpu.get("vram_free_mib", 0) / 1024.0, 2)
    vram_used_gib = round(gpu.get("vram_used_mib", 0) / 1024.0, 2)

    return {
        "os": "Windows" if os.name == "nt" else os.uname().sysname,
        "is_windows": os.name == "nt",
        **gpu,
        "vram_total_gib": vram_total_gib,
        "vram_free_gib": vram_free_gib,
        "vram_used_gib": vram_used_gib,
        **ram,
        **cpu,
        **disk,
    }


def run_preflight(
    hw: Dict[str, Any],
    engine_dir: str,
    models: List[Any],
    starter_models: Optional[List[Dict[str, Any]]] = None,
    cuda_runtime: Optional[Dict[str, Any]] = None,
    python_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate Blackwell GPU, driver, CUDA 13, Python, engine, and starter model readiness."""
    is_win = bool(hw.get("is_windows", os.name == "nt"))
    gpu_name = str(hw.get("gpu_name") or "").strip()
    compute_cap = str(hw.get("compute_cap") or "").strip()
    is_blackwell = bool(hw.get("is_blackwell", False))
    nvidia_ok = bool(hw.get("nvidia_smi_ok", False))
    polled = float(hw.get("last_gpu_poll_ts") or 0.0) > 0.0
    vram_gib = round(float(hw.get("vram_total_gib") or 0.0), 2)

    warnings: List[str] = []

    # 1. Blackwell GPU check
    if nvidia_ok and is_blackwell:
        gpu_check = {
            "ok": True,
            "is_blackwell": True,
            "detected": True,
            "name": gpu_name,
            "compute_cap": compute_cap,
            "vram_total_gib": vram_gib,
            "severity": "ok",
            "message": f"{gpu_name} (sm_{compute_cap.replace('.', '') or '120'}, {vram_gib:.1f} GB VRAM) — Blackwell supported.",
        }
    elif nvidia_ok and not is_blackwell:
        cc_label = f"sm_{compute_cap.replace('.', '')}" if compute_cap else "non-Blackwell"
        msg = (
            f"Detected {gpu_name} ({cc_label}). Basalt requires an NVIDIA Blackwell GPU "
            "(RTX 50 series, RTX PRO 6000, or DGX Spark — sm_120/sm_121). RTX 40/30/20 series GPUs are not supported."
        )
        warnings.append(msg)
        gpu_check = {
            "ok": False,
            "is_blackwell": False,
            "detected": True,
            "name": gpu_name,
            "compute_cap": compute_cap,
            "vram_total_gib": vram_gib,
            "severity": "error",
            "message": msg,
        }
    elif not polled:
        gpu_check = {
            "ok": True,
            "is_blackwell": True,
            "detected": False,
            "name": gpu_name or "Deferred (GPU busy)",
            "compute_cap": compute_cap,
            "vram_total_gib": vram_gib,
            "severity": "warn",
            "message": "GPU detection deferred while inference is active.",
        }
    else:
        msg = (
            "No NVIDIA GPU or nvidia-smi detected. Basalt requires an NVIDIA Blackwell GPU "
            "(sm_120/sm_121) with NVIDIA driver R580+."
        )
        warnings.append(msg)
        gpu_check = {
            "ok": False,
            "is_blackwell": False,
            "detected": False,
            "name": gpu_name or "None detected",
            "compute_cap": "",
            "vram_total_gib": 0.0,
            "severity": "error",
            "message": msg,
        }

    # 2. NVIDIA Driver check (>= 580; warn on buggy Linux 615.<71.09)
    drv_ver = str(hw.get("driver_version") or "").strip()
    drv_maj, drv_min, drv_patch = parse_driver_version_triple(drv_ver)
    buggy_linux_615 = (not is_win) and drv_maj == 615 and (drv_min, drv_patch) < (71, 9)
    if drv_maj >= 580 and not buggy_linux_615:
        driver_check = {
            "ok": True,
            "version": drv_ver,
            "major": drv_maj,
            "minor": drv_min,
            "patch": drv_patch,
            "min_major": 580,
            "buggy_linux_615": False,
            "severity": "ok",
            "message": f"NVIDIA Driver {drv_ver} (R580+ supported).",
        }
    elif buggy_linux_615:
        msg = (
            f"Linux NVIDIA Driver {drv_ver} has known Blackwell stability regressions (< 615.71.09). "
            "Upgrade to 615.71.09+ or R580+."
        )
        warnings.append(msg)
        driver_check = {
            "ok": False,
            "version": drv_ver,
            "major": drv_maj,
            "minor": drv_min,
            "patch": drv_patch,
            "min_major": 580,
            "buggy_linux_615": True,
            "severity": "warn",
            "message": msg,
        }
    elif drv_maj > 0:
        msg = f"NVIDIA Driver {drv_ver} is older than R580. Upgrade to R580+ for CUDA 13 & Blackwell support."
        warnings.append(msg)
        driver_check = {
            "ok": False,
            "version": drv_ver,
            "major": drv_maj,
            "minor": drv_min,
            "min_major": 580,
            "buggy_linux_615": False,
            "severity": "error",
            "message": msg,
        }
    else:
        driver_check = {
            "ok": not polled,
            "version": "",
            "major": 0,
            "minor": 0,
            "min_major": 580,
            "buggy_linux_615": False,
            "severity": "warn",
            "message": "Driver version unavailable (nvidia-smi not queried yet).",
        }

    # 3. CUDA 13 Runtime + Driver CUDA check
    rt = cuda_runtime if cuda_runtime is not None else probe_cuda_13_runtime()
    drv_cuda = str(hw.get("cuda_version") or "").strip()
    drv_cuda_ok = bool(hw.get("cuda_13_ok", False))
    rt_found = bool(rt.get("found", False))
    cuda_ok = rt_found or drv_cuda_ok
    if rt_found and (drv_cuda_ok or not drv_cuda):
        cuda_msg = f"CUDA 13 runtime detected ({Path(rt['cudart']).name})" + (
            f" · Driver CUDA {drv_cuda}" if drv_cuda else ""
        )
        cuda_sev = "ok"
    elif drv_cuda_ok and not rt_found:
        cuda_msg = (
            f"Driver supports CUDA {drv_cuda}, but CUDA 13 runtime DLLs/libs (cudart/cublas) "
            "were not found on PATH. Basalt release archives do not bundle CUDA 13 — "
            "install CUDA 13 Toolkit and ensure cudart/cublas are on PATH."
        )
        cuda_sev = "warn"
    else:
        cuda_msg = (
            "CUDA 13 runtime (cudart/cublas 13) not detected. Install NVIDIA CUDA 13 Toolkit "
            "and Driver R580+ to run Basalt."
        )
        cuda_sev = "error"
        warnings.append(cuda_msg)

    cuda_check = {
        "ok": cuda_ok,
        "driver_cuda_version": drv_cuda,
        "driver_cuda_13_ok": drv_cuda_ok,
        "runtime_found": rt_found,
        "cudart": str(rt.get("cudart") or ""),
        "cublas": str(rt.get("cublas") or ""),
        "severity": cuda_sev,
        "message": cuda_msg,
    }

    # 4. Python >= 3.12 check
    py_check = python_info if python_info is not None else check_python_for_serve()
    if not py_check.get("ok"):
        warnings.append(str(py_check.get("message") or ""))

    # 5. RAM & Disk summary
    ram_total = float(hw.get("ram_total_gib") or 0.0)
    ram_free = float(hw.get("ram_free_gib") or 0.0)
    disk_free = float(hw.get("disk_free_gib") or 0.0)
    disk_drive = str(hw.get("disk_drive") or "")
    mem_ok = (ram_total <= 0 or ram_total >= 16.0) and (disk_free <= 0 or disk_free >= 20.0)
    mem_msg = f"{ram_total:.0f} GB RAM ({ram_free:.1f} GB free) · {disk_free:.0f} GB free on {disk_drive or 'disk'}"
    if disk_free > 0 and disk_free < 20.0:
        warnings.append(f"Low disk space ({disk_free:.1f} GB free). Starter .basalt models need ~20–35 GB.")
    memory_check = {
        "ok": mem_ok,
        "ram_total_gib": round(ram_total, 2),
        "ram_free_gib": round(ram_free, 2),
        "disk_free_gib": round(disk_free, 2),
        "disk_drive": disk_drive,
        "severity": "ok" if mem_ok else "warn",
        "message": mem_msg,
    }

    has_engine = is_valid_engine_dir(engine_dir)
    model_count = len(models or [])
    has_models = model_count > 0
    needs_onboarding = (not has_engine) or (not has_models)
    ready = bool(
        gpu_check["ok"]
        and driver_check["ok"]
        and cuda_check["ok"]
        and has_engine
        and has_models
    )

    return {
        "ok": True,
        "ready": ready,
        "needs_onboarding": needs_onboarding,
        "has_engine": has_engine,
        "has_models": has_models,
        "engine_dir": str(engine_dir or ""),
        "model_count": model_count,
        "gpu": gpu_check,
        "driver": driver_check,
        "cuda": cuda_check,
        "python": py_check,
        "memory": memory_check,
        "warnings": warnings,
        "starter_models": starter_models if starter_models is not None else [],
    }
