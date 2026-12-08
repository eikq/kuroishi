"""Filesystem paths, wheel resource lookup, legacy migration, and engine discovery."""

from __future__ import annotations

import importlib.resources
import os
import shutil
from pathlib import Path
from typing import List


def get_package_dir() -> Path:
    """Return the installed kuroishi package directory."""
    return Path(__file__).resolve().parent


def get_repo_root() -> Path:
    """Return the repository root when running from a source checkout."""
    pkg = get_package_dir()
    if len(pkg.parents) >= 2 and pkg.parent.name == "src":
        return pkg.parents[1]
    return pkg


def _package_subdir(name: str) -> Path:
    """Resolve a bundled package subdirectory (ui/ or assets/) inside wheel or checkout."""
    try:
        res = importlib.resources.files("kuroishi").joinpath(name)
        cand = Path(str(res))
        if cand.is_dir():
            return cand
    except Exception:
        pass

    local = get_package_dir() / name
    if local.is_dir():
        return local

    return get_repo_root() / name


def get_ui_dir() -> Path:
    """Return the static frontend directory (bundled in wheel and source checkouts)."""
    return _package_subdir("ui")


def get_assets_dir() -> Path:
    """Return the package brand assets directory (SVG/ICO)."""
    return _package_subdir("assets")


def get_legacy_data_dir() -> Path:
    """Return the legacy BasaltStudio data directory for non-destructive migration."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "BasaltStudio"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "basalt-studio"


def get_data_dir() -> Path:
    """Return and ensure the per-user Kuroishi application data directory."""
    override = os.environ.get("KUROISHI_DATA_DIR", "").strip()
    if override:
        data_dir = Path(override)
    elif os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        data_dir = Path(base) / "Kuroishi"
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        data_dir = Path(base) / "kuroishi"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_config_path() -> Path:
    """Return the path to the Kuroishi configuration JSON file."""
    return get_data_dir() / "config.json"


def get_token_path() -> Path:
    """Return the path to the locally stored optional Hugging Face token."""
    return get_data_dir() / "hf_token.txt"


def migrate_legacy_data() -> bool:
    """Non-destructively copy config.json & hf_token.txt from BasaltStudio on first run.

    Skipped whenever KUROISHI_DATA_DIR is explicitly overridden (e.g. isolated runs/tests).
    """
    if os.environ.get("KUROISHI_DATA_DIR", "").strip():
        return False

    dst_cfg = get_config_path()
    if dst_cfg.is_file():
        return False

    legacy = get_legacy_data_dir()
    src_cfg = legacy / "config.json"
    migrated = False
    if src_cfg.is_file():
        try:
            shutil.copy2(src_cfg, dst_cfg)
            migrated = True
        except OSError:
            pass

    src_tok = legacy / "hf_token.txt"
    dst_tok = get_token_path()
    if src_tok.is_file() and not dst_tok.exists():
        try:
            shutil.copy2(src_tok, dst_tok)
            if os.name != "nt":
                os.chmod(dst_tok, 0o600)
            migrated = True
        except OSError:
            pass

    return migrated


def get_webview_profile_dir() -> Path:
    """Return and ensure the isolated GPU-free Edge/Chrome app profile folder."""
    profile_dir = get_data_dir() / "webview_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    return profile_dir


def get_default_install_dir() -> Path:
    """Return the default target directory when installing Basalt from GitHub."""
    return get_data_dir() / "engine"


def engine_executable_name() -> str:
    """Return the Basalt CLI binary filename for the current OS."""
    return "basalt.exe" if os.name == "nt" else "basalt"


def get_engine_binary(engine_dir: str | Path) -> Path:
    """Return the expected basalt executable path inside an engine directory."""
    return Path(engine_dir) / "bin" / engine_executable_name()


def is_valid_engine_dir(engine_dir: str | Path | None) -> bool:
    """Return True if *engine_dir* contains a valid bin/basalt(.exe) executable."""
    if not engine_dir:
        return False
    try:
        p = Path(engine_dir)
    except Exception:
        return False
    return get_engine_binary(p).is_file()


def get_models_dir(engine_dir: str | Path | None) -> Path | None:
    """Return the models directory inside *engine_dir*, or None if invalid."""
    if not is_valid_engine_dir(engine_dir):
        return None
    models_dir = Path(engine_dir) / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    return models_dir


def detect_engine_candidates(saved_engine_dir: str = "") -> List[str]:
    """Return unique valid Basalt engine directories discovered on this machine."""
    raw_candidates: List[Path] = []
    if saved_engine_dir:
        raw_candidates.append(Path(saved_engine_dir))

    env_dir = os.environ.get("BASALT_ENGINE_DIR", "").strip()
    if env_dir:
        raw_candidates.append(Path(env_dir))

    raw_candidates.append(get_default_install_dir())
    if not os.environ.get("KUROISHI_DATA_DIR", "").strip():
        raw_candidates.append(get_legacy_data_dir() / "engine")

    if os.name == "nt":
        raw_candidates.extend(
            [
                Path(r"C:\basalt"),
                Path.home() / "basalt",
            ]
        )
    else:
        raw_candidates.extend(
            [
                Path.home() / "basalt",
                Path("/opt/basalt"),
                Path("/usr/local/basalt"),
            ]
        )

    which_bin = shutil.which(engine_executable_name())
    if which_bin:
        bin_path = Path(which_bin).resolve()
        if bin_path.parent.name.lower() == "bin":
            raw_candidates.append(bin_path.parent.parent)

    seen = set()
    valid: List[str] = []
    for cand in raw_candidates:
        try:
            resolved = str(cand.resolve())
        except Exception:
            resolved = str(cand)
        key = resolved.lower() if os.name == "nt" else resolved
        if key in seen:
            continue
        seen.add(key)
        if is_valid_engine_dir(resolved):
            valid.append(resolved)
    return valid
