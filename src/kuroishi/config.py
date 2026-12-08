"""Persistent user configuration and local-only token storage."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

from .paths import (
    detect_engine_candidates,
    get_config_path,
    get_token_path,
    is_valid_engine_dir,
    migrate_legacy_data,
)

PREFERRED_STARTER_MODEL = "Qwen4-35B-A3B-NVFP4.basalt"

DEFAULT_CONFIG: Dict[str, Any] = {
    "engine_dir": "",
    "workload_mode": "claude_balanced",
    "model": "",
    "alias": "",
    "port": 8080,
    "kv": "int8",
    "max_context": 262144,
    "max_running": 1,
    "answer_room": "16384",
    "vision": "dynamic",
    "vram_reserve_mib": 2048,
    "vram_elastic": False,
    "fit_max_tokens": True,
    "ple_io": "direct",
    "conversation_cache_mib": 8192,
    "conversation_cache_slots": 12,
    "conversation_cache_disk_mib": 16384,
    "resident_experts": False,
    "auto_update_engine": True,
    "ultracode_model": "claude-opus-5-5",
    "electricity_rate_kwh": 0.15,
    "electricity_currency": "$",
    "system_overhead_w": 65,
    "psu_efficiency": 0.90,
    "extra_args": "",
}


def _first_model_in_dir(engine_dir: str) -> str:
    if not is_valid_engine_dir(engine_dir):
        return ""
    models_dir = Path(engine_dir) / "models"
    if not models_dir.is_dir():
        return ""
    files = sorted(p.name for p in models_dir.glob("*.basalt"))
    if PREFERRED_STARTER_MODEL in files:
        return PREFERRED_STARTER_MODEL
    return files[0] if files else ""


def _default_alias_for_model(model_name: str) -> str:
    if not model_name:
        return ""
    stem = Path(model_name).stem.lower()
    for suffix in ("-nvfp4", "-mxfp4", "-f8", "-fp8", "-q4_k_m", "-q4_k_xl", "-iq4_xs"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return stem or "local-model"


def sanitize_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize and validate configuration fields against safe defaults."""
    cfg = dict(DEFAULT_CONFIG)
    for key in DEFAULT_CONFIG:
        if key in raw and raw[key] is not None:
            cfg[key] = raw[key]

    cfg["engine_dir"] = str(cfg.get("engine_dir", "")).strip()
    if not is_valid_engine_dir(cfg["engine_dir"]):
        candidates = detect_engine_candidates(cfg["engine_dir"])
        if candidates:
            cfg["engine_dir"] = candidates[0]

    cfg["workload_mode"] = str(cfg.get("workload_mode") or "claude_balanced").strip()
    cfg["model"] = str(cfg.get("model") or "").strip()
    if not cfg["model"] and cfg["engine_dir"]:
        cfg["model"] = _first_model_in_dir(cfg["engine_dir"])

    alias = str(cfg.get("alias") or "").strip()
    if not alias and cfg["model"]:
        alias = _default_alias_for_model(cfg["model"])
    cfg["alias"] = alias

    cfg["kv"] = str(cfg.get("kv") or "int8").strip()
    cfg["answer_room"] = str(cfg.get("answer_room") or "16384").strip()
    cfg["vision"] = str(cfg.get("vision") or "dynamic").strip()
    cfg["extra_args"] = str(cfg.get("extra_args") or "").strip()
    cfg["ultracode_model"] = str(cfg.get("ultracode_model") or "claude-opus-5-5").strip()
    ple_io = str(cfg.get("ple_io") or "direct").strip().lower()
    cfg["ple_io"] = ple_io if ple_io in ("ram", "direct") else "direct"
    cfg["vram_elastic"] = bool(cfg.get("vram_elastic", False))
    cfg["fit_max_tokens"] = bool(cfg.get("fit_max_tokens", True))
    cfg["resident_experts"] = bool(cfg.get("resident_experts", False))
    cfg["auto_update_engine"] = bool(cfg.get("auto_update_engine", True))
    cfg["electricity_currency"] = (
        str(cfg.get("electricity_currency") or "$").strip()[:4] or "$"
    )

    for float_key, default_val, low, high, prec in (
        ("electricity_rate_kwh", 0.15, 0.0, 100.0, 4),
        ("psu_efficiency", 0.90, 0.50, 1.00, 3),
    ):
        try:
            fval = float(cfg.get(float_key, default_val))
        except (TypeError, ValueError):
            fval = default_val
        cfg[float_key] = round(max(low, min(high, fval)), prec)

    for int_key, default_val, low, high in (
        ("port", 8080, 1024, 65535),
        ("max_context", 262144, 4096, 2097152),
        ("max_running", 1, 1, 64),
        ("vram_reserve_mib", 2048, 256, 16384),
        ("conversation_cache_mib", 8192, 0, 131072),
        ("conversation_cache_slots", 12, 1, 64),
        ("conversation_cache_disk_mib", 16384, 0, 131072),
        ("system_overhead_w", 65, 0, 500),
    ):
        try:
            val = int(cfg.get(int_key, default_val))
        except (TypeError, ValueError):
            val = default_val
        cfg[int_key] = max(low, min(high, val))

    return cfg


def load_config() -> Dict[str, Any]:
    """Load persisted configuration from the Kuroishi data directory (migrating legacy if present)."""
    migrate_legacy_data()
    path = get_config_path()
    saved: Dict[str, Any] = {}
    if path.is_file():
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                saved = parsed
        except Exception:
            saved = {}
    cfg = sanitize_config(saved)
    if not path.is_file() and cfg.get("engine_dir"):
        save_config(cfg)
    return cfg


def save_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Sanitize and write configuration atomically to disk."""
    clean = sanitize_config(cfg)
    path = get_config_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return clean


def load_hf_token() -> str:
    """Read the locally stored Hugging Face token if present."""
    path = get_token_path()
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def save_hf_token(token: str) -> None:
    """Persist or clear the local-only Hugging Face token (0600 permissions on POSIX)."""
    path = get_token_path()
    clean = (token or "").strip()
    if not clean:
        if path.exists():
            path.unlink()
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_text(clean, encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    os.replace(tmp, path)
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def masked_hf_token() -> Dict[str, Any]:
    """Return safe display metadata for the local Hugging Face token."""
    tok = load_hf_token()
    if not tok:
        return {"has_token": False, "masked": ""}
    if len(tok) <= 8:
        masked = "*" * len(tok)
    else:
        masked = f"{tok[:4]}...{tok[-4:]}"
    return {"has_token": True, "masked": masked}
