"""Hugging Face Model Hub integration, fitment scoring, and resumable downloader."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import load_hf_token
from .engine import parse_quant_label
from .paths import get_models_dir

USER_AGENT = "Kuroishi/1.0 (+https://github.com/jesdga95/basalt)"

_REPO_ID_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


def validate_repo_id(repo_id: str) -> Optional[str]:
    """Validate and normalize a Hugging Face 'owner/repo' identifier."""
    clean = (repo_id or "").strip().strip("/")
    if not clean or not _REPO_ID_RE.match(clean):
        return None
    owner, name = clean.split("/", 1)
    if owner in (".", "..") or name in (".", "..") or ".." in clean:
        return None
    return clean


FEATURED_REPOS: List[Dict[str, Any]] = [
    {
        "id": "jesdga/Qwen4-35B-A3B-Basalt",
        "title": "Qwen4-35B-A3B",
        "arch": "MoE (35B / 3B active)",
        "context": "262K",
        "vision": True,
        "drafter": "MTP / DFlash 2",
        "description": "Fast daily coding & agent MoE model with native NVFP4 + SSD-streamed PLE table (~19.6 GiB active weights).",
        "featured": True,
    },
    {
        "id": "jesdga/Inkling-2-Mini-Basalt",
        "title": "Inkling 2 Mini",
        "arch": "MoE",
        "context": "1M",
        "vision": True,
        "drafter": "DSpark",
        "description": "Ultra-long 1M context reasoning & coding model (~18.3 GiB NVFP4-MX8) built for 24 GB Blackwell GPUs.",
        "featured": True,
    },
    {
        "id": "jesdga/Qwen3.8-Flash-Next-Basalt",
        "title": "Qwen3.8-Flash-Next",
        "arch": "MoE",
        "context": "262K+",
        "vision": True,
        "drafter": "MTP",
        "description": "High-capacity Qwen3.8 Flash MoE pack with NVFP4 and IQ/Q quantizations for VRAM + RAM hybrid runs.",
        "featured": True,
    },
    {
        "id": "jesdga/Qwen3.8-27B-Basalt",
        "title": "Qwen3.8-27B",
        "arch": "Dense 27B",
        "context": "262K",
        "vision": True,
        "drafter": "DFlash 2",
        "description": "Dense 27B NVFP4 model (~19.70 GiB) that fits cleanly inside 24 GB Blackwell VRAM.",
        "featured": True,
    },
    {
        "id": "jesdga/Gemma-4-Basalt",
        "title": "Gemma 4 (12B / 26B / 31B)",
        "arch": "Dense & MoE",
        "context": "262K",
        "vision": True,
        "drafter": "Assistant",
        "description": "Google Gemma 4 family (12B F8, 26B-A4B NVFP4-F8, 31B NVFP4-F8) with vision on 26B & 31B.",
        "featured": True,
    },
    {
        "id": "jesdga/DeepSeek-V4.1-Flash-1017-Basalt",
        "title": "DeepSeek-V4.1-Flash",
        "arch": "MoE",
        "context": "1M",
        "vision": True,
        "drafter": "DSpark",
        "description": "DeepSeek-V4.1-Flash 1M-context vision MoE pack optimized for Blackwell NVFP4 + hybrid RAM expert streaming.",
        "featured": True,
    },
    {
        "id": "jesdga/Hy4-flash-Basalt",
        "title": "Hy4-flash",
        "arch": "Large MoE",
        "context": "1M",
        "vision": True,
        "drafter": "DFly2",
        "description": "Flagship 1M context MoE (~148 GiB NVFP4) designed for high-RAM hybrid workstations.",
        "featured": True,
    },
    {
        "id": "jesdga/Qwen3.6-35B-A3B-Basalt",
        "title": "Qwen3.6-35B-A3B",
        "arch": "MoE (35B / 3B active)",
        "context": "262K",
        "vision": True,
        "drafter": "MTP",
        "description": "Compact ~21.1 GiB NVFP4 MoE pack offering high throughput in 24 GB VRAM.",
        "featured": True,
    },
]

STARTER_MODELS: List[Dict[str, Any]] = [
    {
        "repo_id": "jesdga/Qwen4-35B-A3B-Basalt",
        "filename": "Qwen4-35B-A3B-NVFP4.basalt",
        "title": "Qwen4-35B-A3B (NVFP4)",
        "arch": "MoE 35B / 3B active",
        "context": "262K",
        "size_bytes": 34384266479,
        "size_gib": 32.02,
        "recommended_for": "Best all-round coding & agent model (~19.6 GiB active VRAM + SSD PLE)",
    },
    {
        "repo_id": "jesdga/Inkling-2-Mini-Basalt",
        "filename": "Inkling-2-Mini-NVFP4-MX8.basalt",
        "title": "Inkling 2 Mini (NVFP4-MX8)",
        "arch": "MoE · 1M Context",
        "context": "1M",
        "size_bytes": 19606374189,
        "size_gib": 18.26,
        "recommended_for": "Compact 1M-context reasoning & coding pack (~18.26 GiB)",
    },
    {
        "repo_id": "jesdga/Qwen3.8-27B-Basalt",
        "filename": "Qwen3.8-27B-QUASAR-NVFP4.basalt",
        "title": "Qwen3.8-27B QUASAR (NVFP4)",
        "arch": "Dense 27B",
        "context": "262K",
        "size_bytes": 21149505930,
        "size_gib": 19.70,
        "recommended_for": "Dense 27B coding & chat model (~19.70 GiB in 24 GB+ VRAM)",
    },
]

_FEATURED_BY_ID = {r["id"].lower(): r for r in FEATURED_REPOS}

_QUANT_NOTES = {
    "NVFP4": "NVIDIA Blackwell native FP4 — fastest tensor-core speed & accuracy.",
    "NVFP4-DQ6_K": "NVFP4 experts + DQ6_K attention/shared weights.",
    "NVFP4-DQ8": "NVFP4 experts + Q8 precision shared layers.",
    "NVFP4-F8": "NVFP4 + FP8 weights tailored for Gemma 4.",
    "NVFP4-MX8": "NVFP4 + MX8 weights tailored for Inkling 2 Mini.",
    "MXFP4": "Microscaling FP4 quantization.",
    "IQ1_S": "Ultra-small 1-bit importance quant (lowest quality, smallest size).",
    "IQ1_M": "Compact 1.75-bit importance quant.",
    "IQ2_XS": "2-bit importance quant for tight RAM budgets.",
    "IQ3_XXS": "3-bit compact importance quant.",
    "IQ3_S": "Balanced 3-bit importance quant.",
    "IQ4_XS": "High-quality 4-bit importance quant.",
    "Q4_K_XL": "Dynamic 4-bit K-quant.",
    "Q4_K_M": "Standard 4-bit K-quant.",
    "Q5_K_XL": "High-accuracy 5-bit K-quant.",
    "Q6_K_XL": "Near-lossless 6-bit K-quant.",
    "Q8_0": "8-bit reference precision (largest footprint).",
    "F8": "8-bit floating point quantization.",
}

_QUANT_PRIORITY = {
    "NVFP4": 100,
    "NVFP4-MX8": 95,
    "NVFP4-F8": 95,
    "NVFP4-DQ6_K": 90,
    "NVFP4-DQ8": 88,
    "MXFP4": 82,
    "IQ4_XS": 76,
    "Q4_K_XL": 74,
    "Q4_K_M": 72,
    "IQ3_S": 66,
    "IQ3_XXS": 62,
    "F8": 60,
    "Q5_K_XL": 55,
    "Q6_K_XL": 50,
    "IQ2_XS": 42,
    "Q8_0": 35,
    "IQ1_M": 25,
    "IQ1_S": 20,
}


class _NoCrossHostAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Strip Authorization when Hugging Face redirects to an external CDN/S3 host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None:
            old_host = urllib.parse.urlparse(req.full_url).netloc.lower()
            new_host = urllib.parse.urlparse(newurl).netloc.lower()
            if old_host != new_host and "Authorization" in new_req.headers:
                new_req.remove_header("Authorization")
        return new_req


_OPENER = urllib.request.build_opener(_NoCrossHostAuthRedirectHandler())


def _hf_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    tok = load_hf_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    if extra:
        headers.update(extra)
    return headers


def _hf_get_json(url: str, timeout: int = 15) -> Any:
    req = urllib.request.Request(url, headers=_hf_headers())
    with _OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _estimate_active_vram_ram_gib(filename: str, size_gib: float) -> float:
    """Qwen4-35B-A3B ships an SSD-streamed PLE table (~10.7–23.6 GiB) so active footprint is ~19.6 GiB."""
    low = filename.lower()
    if "qwen4-35b-a3b" in low and size_gib >= 24.0:
        return 19.6
    return size_gib


def score_fitment(filename: str, size_bytes: int, hw: Dict[str, Any]) -> Dict[str, Any]:
    """Return fitment badge, category, and whether disk space is sufficient."""
    size_gib = size_bytes / (1024.0 ** 3)
    active_gib = _estimate_active_vram_ram_gib(filename, size_gib)

    vram_gib = (float(hw.get("vram_total_mib") or 24576)) / 1024.0
    ram_gib = float(hw.get("ram_total_gib") or 64.0)
    disk_free_gib = float(hw.get("disk_free_gib") or 0.0)
    reserve_gib = 2.0

    disk_ok = disk_free_gib <= 0 or disk_free_gib >= (size_gib + 1.5)
    usable_vram = max(1.0, vram_gib - reserve_gib)
    usable_total = usable_vram + max(4.0, ram_gib - 10.0)

    if not disk_ok:
        return {
            "status": "too_large",
            "badge": "Too Large / Low Disk Space",
            "tone": "err",
            "reason": f"Needs {size_gib + 1.5:.1f} GiB free disk space ({disk_free_gib:.1f} GiB available).",
            "active_gib": round(active_gib, 2),
        }

    if active_gib <= usable_vram:
        return {
            "status": "vram",
            "badge": "Fits in VRAM (Fastest)",
            "tone": "ok",
            "reason": f"~{active_gib:.1f} GiB active footprint fits inside {vram_gib:.1f} GB VRAM with safe headroom.",
            "active_gib": round(active_gib, 2),
        }

    if active_gib <= usable_total:
        return {
            "status": "hybrid",
            "badge": "VRAM + RAM Hybrid (Good)",
            "tone": "warn",
            "reason": f"~{active_gib:.1f} GiB splits hot experts in {vram_gib:.1f} GB VRAM + remainder in {ram_gb_str(ram_gib)} RAM.",
            "active_gib": round(active_gib, 2),
        }

    return {
        "status": "too_large",
        "badge": "Too Large / Low Disk Space",
        "tone": "err",
        "reason": f"~{active_gib:.1f} GiB exceeds combined {vram_gib:.0f} GB VRAM + {ram_gib:.0f} GB RAM capacity.",
        "active_gib": round(active_gib, 2),
    }


def ram_gb_str(ram_gib: float) -> str:
    return f"{ram_gib:.0f} GB"


class ModelHubService:
    """Catalog search, repo file inspector, and resumable stdlib Range downloader."""

    def __init__(self) -> None:
        self._cache_lock = threading.Lock()
        self._catalog_cache: List[Dict[str, Any]] = []
        self._catalog_ts = 0.0
        self._dl_lock = threading.Lock()
        self._downloads: Dict[str, Dict[str, Any]] = {}
        self._dl_events: Dict[str, Dict[str, threading.Event]] = {}

    def search_catalog(self, query: str = "", refresh: bool = False) -> Dict[str, Any]:
        """Return featured official Basalt models merged with live Hugging Face results."""
        live_items: List[Dict[str, Any]] = []
        hf_error = ""
        now = time.time()

        with self._cache_lock:
            cached = list(self._catalog_cache)
            stale = refresh or not cached or (now - self._catalog_ts > 300)

        if stale:
            url = "https://huggingface.co/api/models?filter=basalt&sort=downloads&direction=-1&limit=40"
            try:
                raw = _hf_get_json(url, timeout=12)
                if isinstance(raw, list):
                    for item in raw:
                        rid = str(item.get("id") or "").strip()
                        if not rid:
                            continue
                        tags = [str(t) for t in (item.get("tags") or [])]
                        live_items.append(
                            {
                                "id": rid,
                                "title": rid.split("/")[-1].removesuffix("-Basalt"),
                                "downloads": int(item.get("downloads") or 0),
                                "likes": int(item.get("likes") or 0),
                                "tags": tags[:6],
                                "featured": rid.lower() in _FEATURED_BY_ID,
                            }
                        )
                    with self._cache_lock:
                        self._catalog_cache = live_items
                        self._catalog_ts = now
            except Exception as exc:
                hf_error = str(exc)
                live_items = cached
        else:
            live_items = cached

        merged: Dict[str, Dict[str, Any]] = {}
        for f in FEATURED_REPOS:
            merged[f["id"].lower()] = {
                **f,
                "downloads": 0,
                "likes": 0,
                "tags": ["basalt", "official"],
            }

        for item in live_items:
            key = item["id"].lower()
            if key in merged:
                merged[key]["downloads"] = item["downloads"]
                merged[key]["likes"] = item["likes"]
                if item.get("tags"):
                    merged[key]["tags"] = item["tags"]
            else:
                merged[key] = {
                    **item,
                    "arch": "MoE" if "moe" in [t.lower() for t in item.get("tags", [])] else "Basalt Pack",
                    "context": "262K",
                    "vision": "vision" in [t.lower() for t in item.get("tags", [])],
                    "drafter": "Auto",
                    "description": f"Community Basalt repository ({item['id']}).",
                }

        results = list(merged.values())
        q = query.strip().lower()
        if q:
            results = [
                r
                for r in results
                if q in r["id"].lower()
                or q in r["title"].lower()
                or q in r.get("description", "").lower()
                or any(q in t.lower() for t in r.get("tags", []))
            ]
            # Allow direct owner/repo lookup even if it is not tagged 'basalt'
            if "/" in query.strip() and not any(r["id"].lower() == q for r in results):
                rid = query.strip()
                results.insert(
                    0,
                    {
                        "id": rid,
                        "title": rid.split("/")[-1],
                        "arch": "Direct HF Repo",
                        "context": "Auto",
                        "vision": False,
                        "drafter": "Auto",
                        "description": f"Open {rid} directly on Hugging Face.",
                        "featured": False,
                        "downloads": 0,
                        "likes": 0,
                        "tags": ["direct-repo"],
                    },
                )

        # Featured items first (preserving curated order), then by downloads
        featured_order = {f["id"].lower(): idx for idx, f in enumerate(FEATURED_REPOS)}
        results.sort(
            key=lambda r: (
                0 if r["id"].lower() in featured_order else 1,
                featured_order.get(r["id"].lower(), 999),
                -int(r.get("downloads") or 0),
            )
        )
        return {"ok": True, "repos": results, "hf_error": hf_error}

    def get_starter_models(self, hw: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return 3 curated starter models scored against the current machine's VRAM/RAM/disk."""
        out: List[Dict[str, Any]] = []
        for item in STARTER_MODELS:
            out.append(
                {
                    **item,
                    "fitment": score_fitment(item["filename"], int(item["size_bytes"]), hw),
                }
            )
        return out

    def list_repo_files(
        self, repo_id: str, hw: Dict[str, Any], engine_dir: str
    ) -> Dict[str, Any]:
        """Fetch *.basalt files in *repo_id* with quant labels and hardware fitment badges."""
        clean_repo = validate_repo_id(repo_id)
        if not clean_repo:
            return {"ok": False, "error": "Enter a valid Hugging Face repo ID like owner/repo."}

        url = f"https://huggingface.co/api/models/{clean_repo}/tree/main"
        try:
            tree = _hf_get_json(url, timeout=15)
        except urllib.error.HTTPError as exc:
            return {"ok": False, "error": f"Hugging Face HTTP {exc.code}: {exc.reason}"}
        except Exception as exc:
            return {"ok": False, "error": f"Failed to reach Hugging Face: {exc}"}

        if not isinstance(tree, list):
            return {"ok": False, "error": "Unexpected response from Hugging Face tree API."}

        models_dir = get_models_dir(engine_dir)
        files: List[Dict[str, Any]] = []
        for entry in tree:
            path = str(entry.get("path") or "")
            if not path.endswith(".basalt"):
                continue
            size_bytes = int((entry.get("lfs") or {}).get("size") or entry.get("size") or 0)
            quant = parse_quant_label(path)
            fitment = score_fitment(path, size_bytes, hw)
            local_done = bool(models_dir and (models_dir / Path(path).name).is_file())
            part_bytes = 0
            if models_dir:
                part_file = models_dir / f"{Path(path).name}.part"
                if part_file.is_file():
                    part_bytes = part_file.stat().st_size

            files.append(
                {
                    "filename": Path(path).name,
                    "repo_path": path,
                    "repo_id": clean_repo,
                    "quant": quant,
                    "quant_note": _QUANT_NOTES.get(quant, "Quantized Basalt model pack."),
                    "size_bytes": size_bytes,
                    "size_gib": round(size_bytes / (1024.0 ** 3), 2),
                    "fitment": fitment,
                    "downloaded": local_done,
                    "partial_bytes": part_bytes,
                    "download_url": f"https://huggingface.co/{clean_repo}/resolve/main/{urllib.parse.quote(path)}",
                    "recommended": False,
                }
            )

        # Pick best recommended file: prefer VRAM fit, then Hybrid, then quant priority
        tier_rank = {"vram": 0, "hybrid": 1, "too_large": 2}
        if files:
            best = min(
                files,
                key=lambda f: (
                    tier_rank.get(f["fitment"]["status"], 2),
                    -_QUANT_PRIORITY.get(f["quant"], 10),
                    f["size_bytes"],
                ),
            )
            if best["fitment"]["status"] != "too_large":
                best["recommended"] = True

        files.sort(
            key=lambda f: (
                0 if f["recommended"] else 1,
                tier_rank.get(f["fitment"]["status"], 2),
                -_QUANT_PRIORITY.get(f["quant"], 10),
                f["size_bytes"],
            )
        )
        return {"ok": True, "repo_id": clean_repo, "files": files}

    def probe_file(self, repo_id: str, filename: str) -> Dict[str, Any]:
        """Verify HTTP Range / Content-Length headers for *repo_id*/*filename* (16 bytes)."""
        clean_repo = validate_repo_id(repo_id)
        if not clean_repo:
            return {"ok": False, "error": "Invalid Hugging Face repo ID (expected owner/repo)."}
        clean_file = (filename or "").strip().lstrip("/")
        if not clean_file or ".." in clean_file.split("/") or "\\" in clean_file:
            return {"ok": False, "error": "Invalid filename."}
        url = f"https://huggingface.co/{clean_repo}/resolve/main/{urllib.parse.quote(clean_file)}"
        req = urllib.request.Request(url, headers=_hf_headers({"Range": "bytes=0-15"}))
        try:
            with _OPENER.open(req, timeout=15) as resp:
                chunk = resp.read(16)
                content_range = resp.headers.get("Content-Range", "")
                total_bytes = 0
                m = re.search(r"/(\d+)$", content_range)
                if m:
                    total_bytes = int(m.group(1))
                elif resp.headers.get("Content-Length"):
                    total_bytes = int(resp.headers["Content-Length"])
                return {
                    "ok": True,
                    "status": resp.status,
                    "accept_ranges": resp.headers.get("Accept-Ranges", ""),
                    "content_range": content_range,
                    "total_bytes": total_bytes,
                    "probe_bytes": len(chunk),
                }
        except urllib.error.HTTPError as exc:
            return {"ok": False, "status": exc.code, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @staticmethod
    def _dl_key(repo_id: str, filename: str) -> str:
        return f"{repo_id.strip()}::{filename}"

    def list_downloads(self) -> List[Dict[str, Any]]:
        """Return snapshots of all active and recent downloads."""
        with self._dl_lock:
            return [dict(v) for v in self._downloads.values()]

    def start_download(
        self, repo_id: str, filename: str, engine_dir: str, size_bytes: int = 0
    ) -> Dict[str, Any]:
        """Start or resume a .basalt download into <engine_dir>/models/*.part."""
        clean_repo = validate_repo_id(repo_id)
        if not clean_repo:
            return {"ok": False, "error": "Invalid Hugging Face repo ID (expected owner/repo)."}

        models_dir = get_models_dir(engine_dir)
        if not models_dir:
            return {"ok": False, "error": "Link or install the Basalt engine before downloading models."}

        raw_name = (filename or "").strip()
        if not raw_name or ".." in raw_name or "/" in raw_name or "\\" in raw_name:
            return {"ok": False, "error": "Invalid model filename."}
        safe_name = Path(raw_name).name
        if not safe_name.endswith(".basalt"):
            return {"ok": False, "error": "Only .basalt model pack downloads are supported."}
        dest = models_dir / safe_name
        part = models_dir / f"{safe_name}.part"
        if dest.is_file():
            return {"ok": True, "already_exists": True, "filename": safe_name}

        existing = part.stat().st_size if part.is_file() else 0
        if size_bytes > 0:
            remaining = max(0, size_bytes - existing)
            free_bytes = shutil.disk_usage(models_dir).free
            if free_bytes < remaining + int(1.5 * (1024 ** 3)):
                need_gib = (remaining / (1024 ** 3)) + 1.5
                have_gib = free_bytes / (1024 ** 3)
                return {
                    "ok": False,
                    "error": f"Insufficient disk space: need {need_gib:.1f} GiB free, only {have_gib:.1f} GiB available.",
                }

        key = self._dl_key(clean_repo, safe_name)
        with self._dl_lock:
            cur = self._downloads.get(key)
            if cur and cur["status"] in ("downloading", "starting"):
                return {"ok": True, "download": dict(cur)}
            pause_ev = threading.Event()
            cancel_ev = threading.Event()
            self._dl_events[key] = {"pause": pause_ev, "cancel": cancel_ev}
            entry = {
                "key": key,
                "repo_id": clean_repo,
                "filename": safe_name,
                "status": "starting",
                "downloaded_bytes": existing,
                "total_bytes": size_bytes,
                "percent": round((existing / size_bytes) * 100, 1) if size_bytes > 0 else 0.0,
                "speed_mbps": 0.0,
                "eta_s": 0,
                "error": "",
                "dest_path": str(dest),
                "part_path": str(part),
            }
            self._downloads[key] = entry

        threading.Thread(
            target=self._download_worker,
            args=(key, clean_repo, safe_name, part, dest, pause_ev, cancel_ev),
            daemon=True,
        ).start()
        return {"ok": True, "download": dict(entry)}

    def pause_download(self, key: str) -> Dict[str, Any]:
        with self._dl_lock:
            evs = self._dl_events.get(key)
            dl = self._downloads.get(key)
            if not evs or not dl:
                return {"ok": False, "error": "Download not found."}
            evs["pause"].set()
        return {"ok": True}

    def resume_download(self, key: str, engine_dir: str) -> Dict[str, Any]:
        with self._dl_lock:
            dl = self._downloads.get(key)
            if not dl:
                return {"ok": False, "error": "Download not found."}
            repo_id = dl["repo_id"]
            filename = dl["filename"]
            total_bytes = int(dl.get("total_bytes") or 0)
        return self.start_download(repo_id, filename, engine_dir, total_bytes)

    def cancel_download(self, key: str) -> Dict[str, Any]:
        with self._dl_lock:
            evs = self._dl_events.get(key)
            dl = self._downloads.get(key)
            if not dl:
                return {"ok": False, "error": "Download not found."}
            if evs:
                evs["cancel"].set()
            part_path = Path(dl.get("part_path") or f"{dl['dest_path']}.part")
            if dl["status"] in ("paused", "error", "cancelled") and part_path.is_file():
                try:
                    part_path.unlink()
                except OSError:
                    pass
                dl["status"] = "cancelled"
                dl["downloaded_bytes"] = 0
                dl["percent"] = 0.0
        return {"ok": True}

    def _download_worker(
        self,
        key: str,
        repo_id: str,
        filename: str,
        part: Path,
        dest: Path,
        pause_ev: threading.Event,
        cancel_ev: threading.Event,
    ) -> None:
        url = f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(filename)}"
        existing = part.stat().st_size if part.is_file() else 0
        headers = _hf_headers({"Range": f"bytes={existing}-"} if existing > 0 else None)
        req = urllib.request.Request(url, headers=headers)

        try:
            with _OPENER.open(req, timeout=30) as resp:
                status = getattr(resp, "status", 200)
                mode = "ab"
                if existing > 0 and status == 200:
                    existing = 0
                    mode = "wb"

                total = 0
                cr = resp.headers.get("Content-Range", "")
                m = re.search(r"/(\d+)$", cr)
                if m:
                    total = int(m.group(1))
                elif resp.headers.get("Content-Length"):
                    total = existing + int(resp.headers["Content-Length"])

                with self._dl_lock:
                    dl = self._downloads[key]
                    dl["status"] = "downloading"
                    if total > 0:
                        dl["total_bytes"] = total
                    dl["downloaded_bytes"] = existing

                downloaded = existing
                t_start = time.monotonic()
                session_bytes = 0
                last_ui = t_start
                buf_size = 1024 * 1024

                with open(part, mode) as fh:
                    while True:
                        if cancel_ev.is_set():
                            fh.close()
                            if part.is_file():
                                part.unlink()
                            with self._dl_lock:
                                dl = self._downloads[key]
                                dl["status"] = "cancelled"
                                dl["speed_mbps"] = 0.0
                            return
                        if pause_ev.is_set():
                            with self._dl_lock:
                                dl = self._downloads[key]
                                dl["status"] = "paused"
                                dl["speed_mbps"] = 0.0
                            return
                        chunk = resp.read(buf_size)
                        if not chunk:
                            break
                        fh.write(chunk)
                        n = len(chunk)
                        downloaded += n
                        session_bytes += n
                        now = time.monotonic()
                        if now - last_ui >= 0.35:
                            elapsed = max(0.05, now - t_start)
                            bps = session_bytes / elapsed
                            mbps = round(bps / (1024.0 * 1024.0), 2)
                            eta = int((total - downloaded) / bps) if (total > downloaded and bps > 0) else 0
                            pct = round((downloaded / total) * 100, 1) if total > 0 else 0.0
                            with self._dl_lock:
                                dl = self._downloads[key]
                                dl["downloaded_bytes"] = downloaded
                                dl["percent"] = pct
                                dl["speed_mbps"] = mbps
                                dl["eta_s"] = eta
                            last_ui = now

            os.replace(part, dest)
            with self._dl_lock:
                dl = self._downloads[key]
                dl["status"] = "completed"
                dl["downloaded_bytes"] = dest.stat().st_size if dest.is_file() else downloaded
                dl["total_bytes"] = dl["downloaded_bytes"]
                dl["percent"] = 100.0
                dl["speed_mbps"] = 0.0
                dl["eta_s"] = 0
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and part.is_file():
                os.replace(part, dest)
                with self._dl_lock:
                    dl = self._downloads[key]
                    dl["status"] = "completed"
                    dl["percent"] = 100.0
                return
            with self._dl_lock:
                dl = self._downloads[key]
                dl["status"] = "error"
                dl["error"] = f"HTTP {exc.code}: {exc.reason}"
                dl["speed_mbps"] = 0.0
        except Exception as exc:
            with self._dl_lock:
                dl = self._downloads[key]
                dl["status"] = "error"
                dl["error"] = str(exc)
                dl["speed_mbps"] = 0.0
