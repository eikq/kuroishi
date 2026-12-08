"""Cross-platform 1-click Basalt engine release installer, auto-updater, and folder picker."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .paths import (
    detect_engine_candidates,
    engine_executable_name,
    get_default_install_dir,
    get_engine_binary,
    is_valid_engine_dir,
)

GITHUB_LATEST_RELEASE_URL = "https://api.github.com/repos/jesdga95/basalt/releases/latest"
USER_AGENT = "Kuroishi/1.0 (+https://github.com/jesdga95/basalt)"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_SEMVER_RE = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+](.+))?$", re.IGNORECASE)
_VERSION_TOKEN_RE = re.compile(r"v?\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9._-]+)?", re.IGNORECASE)

_VERSION_CACHE_LOCK = threading.Lock()
_VERSION_CACHE: Dict[Tuple[str, int, int], str] = {}

_AUTO_CHECK_INITIAL_DELAY_S = 10.0
_AUTO_CHECK_INTERVAL_S = 6.0 * 3600.0
_AUTO_DEFER_RETRY_S = 30.0


def clear_version_cache() -> None:
    """Clear the cached `basalt --version` lookup table."""
    with _VERSION_CACHE_LOCK:
        _VERSION_CACHE.clear()


def _parse_semver(tag: str) -> Optional[Tuple[int, int, int, int, str]]:
    """Parse a tag like 'v0.7.0' or '0.7.0-rc1' into a comparable tuple."""
    if not tag or not isinstance(tag, str):
        return None
    s = tag.strip()
    m = _SEMVER_RE.match(s)
    if not m:
        tok = _VERSION_TOKEN_RE.search(s)
        if not tok:
            return None
        m = _SEMVER_RE.match(tok.group(0))
        if not m:
            return None
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    suffix = (m.group(4) or "").strip().lower()
    is_stable = 1 if not suffix else 0
    return (major, minor, patch, is_stable, suffix)


def is_newer_version(latest: str, installed: str) -> bool:
    """Return True if *latest* is strictly newer than *installed*."""
    sv_latest = _parse_semver(latest)
    sv_inst = _parse_semver(installed)
    if sv_latest is None or sv_inst is None:
        return False
    return sv_latest > sv_inst


def is_git_checkout(engine_dir: str | Path | None) -> bool:
    """Return True if *engine_dir* contains a .git directory or file."""
    if not engine_dir:
        return False
    try:
        return (Path(engine_dir) / ".git").exists()
    except OSError:
        return False


def get_installed_version(engine_dir: str | Path | None) -> str:
    """Run `basalt(.exe) --version` (cached by resolved path + mtime + size; zero GPU touch)."""
    if not engine_dir:
        return ""
    try:
        exe = get_engine_binary(engine_dir)
        if not exe.is_file():
            return ""
        resolved = exe.resolve()
        st = resolved.stat()
    except OSError:
        return ""

    cache_key = (
        str(resolved).lower() if os.name == "nt" else str(resolved),
        st.st_mtime_ns,
        st.st_size,
    )
    with _VERSION_CACHE_LOCK:
        cached = _VERSION_CACHE.get(cache_key)
    if cached is not None:
        return cached

    version = ""
    try:
        proc = subprocess.run(
            [str(resolved), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
        m = _VERSION_TOKEN_RE.search(combined)
        if m:
            tok = m.group(0).strip()
            version = tok if tok.lower().startswith("v") else f"v{tok}"
    except Exception:
        version = ""

    with _VERSION_CACHE_LOCK:
        _VERSION_CACHE[cache_key] = version
    return version


def resolve_update_target(
    current_engine_dir: str | Path | None,
) -> Tuple[Path, Optional[Path], bool]:
    """Return (dest_dir, old_models_dir_to_link, redirected_from_git).

    Never overwrites a git checkout (redirects to Kuroishi's managed engine directory
    and preserves `models/` via directory junction/symlink).
    """
    if current_engine_dir and is_valid_engine_dir(current_engine_dir):
        cur = Path(current_engine_dir).resolve()
        if is_git_checkout(cur):
            return get_default_install_dir().resolve(), cur / "models", True
        return cur, None, False
    return get_default_install_dir().resolve(), None, False


def _link_models_dir(dest: Path, old_models: Path) -> bool:
    """Create a directory junction (Windows) or symlink (POSIX) for models/ without copying."""
    try:
        old_resolved = old_models.resolve()
        if not old_resolved.is_dir():
            return False
        dest_models = dest / "models"
        if dest_models.exists() or dest_models.is_symlink():
            try:
                if dest_models.resolve() == old_resolved:
                    return True
            except OSError:
                pass
            if dest_models.is_dir() and not dest_models.is_symlink():
                try:
                    if any(dest_models.iterdir()):
                        return False
                    dest_models.rmdir()
                except OSError:
                    return False
            else:
                return False

        if os.name == "nt":
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(dest_models), str(old_resolved)],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
            return res.returncode == 0
        os.symlink(str(old_resolved), str(dest_models), target_is_directory=True)
        return True
    except Exception:
        return False


def detect_platform_asset_spec(
    platform_sys: Optional[str] = None,
    machine: Optional[str] = None,
) -> Tuple[str, Tuple[str, ...]]:
    """Return (substring_match, allowed_extensions) for the current OS/arch."""
    sys_name = (platform_sys or platform.system()).strip().lower()
    arch = (machine or platform.machine()).strip().lower()

    if sys_name.startswith("win"):
        return ("windows-x64", (".zip",))
    if sys_name == "linux":
        if arch in ("aarch64", "arm64"):
            return ("linux-arm64", (".tar.gz", ".tgz"))
        return ("linux-x64", (".tar.gz", ".tgz"))
    return (f"{sys_name}-{arch}", (".tar.gz", ".tgz", ".zip"))


def select_release_asset(
    assets: List[Dict[str, Any]],
    platform_sys: Optional[str] = None,
    machine: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Pick the matching GitHub release archive for Windows x64, Linux x64, or Linux ARM64."""
    needle, exts = detect_platform_asset_spec(platform_sys=platform_sys, machine=machine)
    for asset in assets or []:
        name = str(asset.get("name") or "").lower()
        if needle in name and any(name.endswith(ext) for ext in exts):
            return asset
    return None


def extract_archive_safely(archive_path: Path, tmp_extract: Path) -> None:
    """Safely extract a .zip or .tar.gz archive into *tmp_extract* with ZipSlip/TarSlip guards."""
    base_resolved = tmp_extract.resolve()
    low = archive_path.name.lower()

    if low.endswith(".zip") or low.endswith(".zip.part"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                # Reject symlinks embedded in zips
                unix_mode = (member.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise ValueError(f"Unsafe zip symlink: {member.filename}")
                if member.filename.startswith("/") or member.filename.startswith("\\"):
                    raise ValueError(f"Unsafe absolute zip path: {member.filename}")
                member_target = (base_resolved / member.filename).resolve()
                if not member_target.is_relative_to(base_resolved):
                    raise ValueError(f"Unsafe zip path: {member.filename}")
            zf.extractall(base_resolved)
        return

    if low.endswith(".tar.gz") or low.endswith(".tar.gz.part") or low.endswith(".tgz") or low.endswith(".tgz.part"):
        with tarfile.open(archive_path, "r:gz") as tf:
            members = tf.getmembers()
            for member in members:
                if member.isdev():
                    raise ValueError(f"Unsafe device/fifo tar member: {member.name}")
                if member.name.startswith("/") or member.name.startswith("\\"):
                    raise ValueError(f"Unsafe absolute tar path: {member.name}")
                if ".." in Path(member.name).parts:
                    raise ValueError(f"Unsafe relative tar path: {member.name}")
                member_target = (base_resolved / member.name).resolve()
                if not member_target.is_relative_to(base_resolved):
                    raise ValueError(f"Unsafe tar path: {member.name}")
                if member.issym() or member.islnk():
                    link_raw = Path(member.linkname)
                    if link_raw.is_absolute():
                        raise ValueError(f"Unsafe absolute tar link: {member.name} -> {member.linkname}")
                    link_target = (
                        (member_target.parent / link_raw).resolve()
                        if member.issym()
                        else (base_resolved / link_raw).resolve()
                    )
                    if not link_target.is_relative_to(base_resolved):
                        raise ValueError(f"Unsafe tar link escape: {member.name} -> {member.linkname}")
            for member in members:
                tf.extract(member, path=base_resolved, set_attrs=True)
        return

    raise ValueError(f"Unsupported archive format: {archive_path.name}")


def browse_folder_dialog(initial_dir: str = "") -> Optional[str]:
    """Open a native OS folder selection dialog (Windows Forms / Linux zenity, kdialog, tkinter)."""
    if os.name == "nt":
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$dlg.Description = 'Select your Basalt engine directory (contains bin\\basalt.exe)'; "
            "$dlg.ShowNewFolderButton = $true; "
        )
        if initial_dir and Path(initial_dir).exists():
            safe = initial_dir.replace("'", "''")
            ps_script += f"$dlg.SelectedPath = '{safe}'; "
        ps_script += "if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }"

        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=120,
            ).strip()
            return out or None
        except Exception:
            return None

    # Linux / POSIX fallbacks: zenity -> kdialog -> tkinter
    start = initial_dir if (initial_dir and Path(initial_dir).is_dir()) else str(Path.home())
    if shutil.which("zenity"):
        try:
            out = subprocess.check_output(
                [
                    "zenity",
                    "--file-selection",
                    "--directory",
                    "--title=Select Basalt engine directory (contains bin/basalt)",
                    f"--filename={start.rstrip('/')}/",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=120,
            ).strip()
            return out or None
        except Exception:
            pass

    if shutil.which("kdialog"):
        try:
            out = subprocess.check_output(
                [
                    "kdialog",
                    "--getexistingdirectory",
                    start,
                    "--title",
                    "Select Basalt engine directory",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=120,
            ).strip()
            return out or None
        except Exception:
            pass

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        try:
            chosen = filedialog.askdirectory(
                initialdir=start,
                title="Select Basalt engine directory (contains bin/basalt)",
            )
            return chosen or None
        finally:
            root.destroy()
    except Exception:
        return None


class EngineInstaller:
    """Downloads, installs, and auto-updates official jesdga95/basalt releases (Windows & Linux)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._release_cache: Optional[Dict[str, Any]] = None
        self._release_ts = 0.0
        self._last_checked_at = 0.0
        self._auto_update_state = "idle"
        self._auto_update_message = ""
        self._stop_auto_event = threading.Event()
        self._auto_thread_started = False
        self._state: Dict[str, Any] = {
            "active": False,
            "stage": "idle",
            "percent": 0.0,
            "downloaded_mb": 0.0,
            "total_mb": 0.0,
            "speed_mbps": 0.0,
            "target_dir": str(get_default_install_dir()),
            "tag": "",
            "message": "",
            "error": "",
        }

    def stop_auto_updater(self) -> None:
        self._stop_auto_event.set()

    def get_latest_release(self, force: bool = False) -> Dict[str, Any]:
        """Fetch latest release metadata and locate the matching platform archive asset."""
        now = time.time()
        with self._lock:
            if not force and self._release_cache and (now - self._release_ts < 600):
                return dict(self._release_cache)

        req = urllib.request.Request(
            GITHUB_LATEST_RELEASE_URL,
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            with self._lock:
                self._last_checked_at = now
            return {"ok": False, "error": f"Failed to query GitHub releases: {exc}"}

        assets = data.get("assets") or []
        chosen = select_release_asset(assets)
        needle, exts = detect_platform_asset_spec()

        if not chosen:
            with self._lock:
                self._last_checked_at = now
            return {
                "ok": False,
                "error": f"No {needle}{exts[0]} asset found in the latest Basalt release.",
            }

        raw_body = str(data.get("body") or "").strip()
        release_notes = raw_body[:1500] + ("…" if len(raw_body) > 1500 else "")
        res = {
            "ok": True,
            "tag": str(data.get("tag_name") or ""),
            "name": str(data.get("name") or ""),
            "html_url": str(data.get("html_url") or ""),
            "release_notes": release_notes,
            "published_at": str(data.get("published_at") or ""),
            "asset_name": str(chosen.get("name") or ""),
            "asset_size": int(chosen.get("size") or 0),
            "asset_size_mb": round(int(chosen.get("size") or 0) / (1024 * 1024), 1),
            "download_url": str(chosen.get("browser_download_url") or ""),
            "platform_target": needle,
        }
        with self._lock:
            self._release_cache = res
            self._release_ts = now
            self._last_checked_at = now
        return dict(res)

    def mark_deferred_busy(self, message: str = "") -> None:
        with self._lock:
            if not self._state["active"]:
                self._auto_update_state = "deferred_busy"
                self._auto_update_message = message or "Deferred while inference is active"

    def get_update_info(
        self,
        current_engine_dir: str = "",
        auto_update_enabled: bool = True,
    ) -> Dict[str, Any]:
        """Return compact engine update status (O(1) cached; never performs network I/O)."""
        installed = get_installed_version(current_engine_dir)
        is_git = is_git_checkout(current_engine_dir)
        with self._lock:
            rel = dict(self._release_cache) if self._release_cache else None
            inst_active = bool(self._state.get("active"))
            inst_stage = str(self._state.get("stage") or "idle")
            inst_pct = float(self._state.get("percent") or 0.0)
            au_state = self._auto_update_state
            au_msg = self._auto_update_message
            last_checked = self._last_checked_at

        latest = str(rel.get("tag") or "") if (rel and rel.get("ok")) else ""
        update_available = bool(installed and latest and is_newer_version(latest, installed))

        if inst_active:
            au_state = "updating"
            with self._lock:
                au_msg = str(self._state.get("message") or au_msg)
        elif latest and installed and not update_available:
            if au_state in ("idle", "checking", "deferred_busy", "updating"):
                au_state = "up_to_date"
                if not au_msg:
                    au_msg = f"Basalt {installed} is up to date"

        return {
            "installed_version": installed,
            "latest_version": latest,
            "update_available": update_available,
            "release_url": str(rel.get("html_url") or "") if (rel and rel.get("ok")) else "",
            "release_notes": str(rel.get("release_notes") or "") if (rel and rel.get("ok")) else "",
            "asset_size_mb": float(rel.get("asset_size_mb") or 0.0) if (rel and rel.get("ok")) else 0.0,
            "auto_update_engine": bool(auto_update_enabled),
            "auto_update_state": au_state,
            "auto_update_message": au_msg,
            "last_checked_at": round(last_checked, 1) if last_checked else 0.0,
            "is_git_repo": is_git,
            "install_active": inst_active,
            "install_stage": inst_stage,
            "install_percent": inst_pct,
        }

    def check_for_update(
        self,
        current_engine_dir: str = "",
        auto_update_enabled: bool = True,
        force: bool = True,
    ) -> Dict[str, Any]:
        """Force (or refresh) a GitHub release check and compare against installed version."""
        with self._lock:
            if not self._state["active"]:
                self._auto_update_state = "checking"
                self._auto_update_message = "Checking GitHub releases..."

        rel = self.get_latest_release(force=force)
        installed = get_installed_version(current_engine_dir)

        with self._lock:
            if not self._state["active"]:
                if not rel.get("ok"):
                    self._auto_update_state = "error"
                    self._auto_update_message = str(rel.get("error") or "Update check failed")
                else:
                    latest = str(rel.get("tag") or "")
                    if installed and latest and is_newer_version(latest, installed):
                        if self._auto_update_state != "deferred_busy":
                            self._auto_update_state = "idle"
                        self._auto_update_message = f"Update available: {installed} → {latest}"
                    else:
                        self._auto_update_state = "up_to_date"
                        self._auto_update_message = (
                            f"Basalt {installed or latest} is up to date"
                            if (installed or latest)
                            else "Up to date"
                        )

        info = self.get_update_info(current_engine_dir, auto_update_enabled=auto_update_enabled)
        return {"ok": bool(rel.get("ok")), **info, "release": rel}

    def status(
        self,
        current_engine_dir: str = "",
        auto_update_enabled: bool = True,
    ) -> Dict[str, Any]:
        """Return current installer progress, detected engines, and update metadata."""
        with self._lock:
            st = dict(self._state)
        upd = self.get_update_info(current_engine_dir, auto_update_enabled=auto_update_enabled)
        return {
            "engine_dir": current_engine_dir,
            "engine_valid": is_valid_engine_dir(current_engine_dir),
            "candidates": detect_engine_candidates(current_engine_dir),
            "default_install_dir": str(get_default_install_dir()),
            "install": st,
            "engine_update": upd,
            **upd,
        }

    def start_install(
        self,
        target_dir: Optional[str],
        on_complete: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """Download and extract the latest OS-appropriate Basalt release into *target_dir*."""
        dest = Path(target_dir or get_default_install_dir()).resolve()
        old_models: Optional[Path] = None
        if is_git_checkout(dest):
            old_models = dest / "models"
            dest = get_default_install_dir().resolve()
        return self._begin_install(
            dest=dest,
            old_models=old_models,
            stop_engine_cb=None,
            on_complete_legacy=on_complete,
            on_complete_update=None,
            force_release_check=False,
        )

    def start_update(
        self,
        current_engine_dir: str,
        *,
        stop_engine_cb: Optional[Callable[[], bool]] = None,
        on_complete: Optional[Callable[[str, bool], None]] = None,
        force_release_check: bool = False,
    ) -> Dict[str, Any]:
        """Safely upgrade Basalt in-place (or redirect out of a .git repo preserving models/)."""
        dest, old_models, redirected = resolve_update_target(current_engine_dir)
        res = self._begin_install(
            dest=dest,
            old_models=old_models,
            stop_engine_cb=stop_engine_cb,
            on_complete_legacy=None,
            on_complete_update=on_complete,
            force_release_check=force_release_check,
        )
        if res.get("ok"):
            res["redirected_from_git"] = redirected
        return res

    def _begin_install(
        self,
        *,
        dest: Path,
        old_models: Optional[Path],
        stop_engine_cb: Optional[Callable[[], bool]],
        on_complete_legacy: Optional[Callable[[str], None]],
        on_complete_update: Optional[Callable[[str, bool], None]],
        force_release_check: bool,
    ) -> Dict[str, Any]:
        with self._lock:
            if self._state["active"]:
                return {"ok": False, "error": "An engine installation/update is already in progress."}

        rel = self.get_latest_release(force=force_release_check)
        if not rel.get("ok"):
            with self._lock:
                self._auto_update_state = "error"
                self._auto_update_message = str(rel.get("error") or "Failed to query GitHub releases")
            return rel

        dest.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._auto_update_state = "updating"
            self._auto_update_message = f"Downloading {rel['tag']}..."
            self._state.update(
                {
                    "active": True,
                    "stage": "downloading",
                    "percent": 0.0,
                    "downloaded_mb": 0.0,
                    "total_mb": rel["asset_size_mb"],
                    "speed_mbps": 0.0,
                    "target_dir": str(dest),
                    "tag": rel["tag"],
                    "message": f"Downloading {rel['asset_name']} ({rel['tag']})...",
                    "error": "",
                }
            )

        threading.Thread(
            target=self._install_worker,
            args=(rel, dest, old_models, stop_engine_cb, on_complete_legacy, on_complete_update),
            daemon=True,
        ).start()
        return {"ok": True, "target_dir": str(dest), "tag": rel["tag"]}

    @staticmethod
    def _sync_venv_deps(dest: Path) -> None:
        """Create/sync .venv dependencies when requirements.txt exists and hash changed."""
        req_file = dest / "requirements.txt"
        if not req_file.is_file():
            return
        req_hash = hashlib.sha256(req_file.read_bytes()).hexdigest()
        venv_dir = dest / ".venv"
        pip_exe = venv_dir / ("Scripts" if os.name == "nt" else "bin") / (
            "pip.exe" if os.name == "nt" else "pip"
        )
        stamp = venv_dir / ".basalt_req_sha256"

        if pip_exe.is_file() and stamp.is_file():
            try:
                if stamp.read_text(encoding="utf-8").strip() == req_hash:
                    return
            except OSError:
                pass

        if not pip_exe.is_file():
            res = subprocess.run(
                [sys.executable, "-m", "venv", str(venv_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                creationflags=CREATE_NO_WINDOW,
            )
            if res.returncode != 0:
                raise RuntimeError(f"Failed to create .venv: {(res.stderr or res.stdout).strip()[:300]}")

        res = subprocess.run(
            [str(pip_exe), "install", "-r", str(req_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode != 0:
            raise RuntimeError(f"pip install failed: {(res.stderr or res.stdout).strip()[:300]}")
        try:
            stamp.write_text(req_hash, encoding="utf-8")
        except OSError:
            pass

    def _install_worker(
        self,
        rel: Dict[str, Any],
        dest: Path,
        old_models: Optional[Path],
        stop_engine_cb: Optional[Callable[[], bool]],
        on_complete_legacy: Optional[Callable[[str], None]],
        on_complete_update: Optional[Callable[[str, bool], None]],
    ) -> None:
        archive_path = dest / f".{rel['asset_name']}.part"
        tmp_extract = dest / ".extract_tmp"
        req = urllib.request.Request(
            rel["download_url"],
            headers={"User-Agent": USER_AGENT},
        )
        was_running = False
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                total = int(resp.headers.get("Content-Length") or rel["asset_size"] or 0)
                downloaded = 0
                t0 = time.monotonic()
                last_ui = t0
                with open(archive_path, "wb") as fh:
                    while True:
                        chunk = resp.read(512 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        downloaded += len(chunk)
                        now = time.monotonic()
                        if now - last_ui >= 0.25:
                            elapsed = max(0.05, now - t0)
                            speed = round((downloaded / elapsed) / (1024 * 1024), 2)
                            pct = round((downloaded / total) * 100, 1) if total > 0 else 0.0
                            with self._lock:
                                self._state["downloaded_mb"] = round(downloaded / (1024 * 1024), 1)
                                self._state["percent"] = pct
                                self._state["speed_mbps"] = speed
                            last_ui = now

            with self._lock:
                self._state.update(
                    {
                        "stage": "extracting",
                        "percent": 100.0,
                        "speed_mbps": 0.0,
                        "message": f"Extracting {rel['asset_name']} into {dest}...",
                    }
                )
                self._auto_update_message = f"Extracting {rel['tag']}..."

            if tmp_extract.exists():
                shutil.rmtree(tmp_extract, ignore_errors=True)
            tmp_extract.mkdir(parents=True, exist_ok=True)

            extract_archive_safely(archive_path, tmp_extract)

            # Stop managed basalt binary BEFORE overwriting bin/ so OS releases file locks
            if stop_engine_cb is not None:
                try:
                    was_running = bool(stop_engine_cb())
                except Exception:
                    was_running = False
                if was_running:
                    time.sleep(0.5)

            entries = [p for p in tmp_extract.iterdir()]
            src_root = entries[0] if (len(entries) == 1 and entries[0].is_dir()) else tmp_extract

            for item in src_root.iterdir():
                lname = item.name.lower()
                if lname in ("models", ".venv"):
                    continue
                target_item = dest / item.name
                if item.is_dir():
                    if target_item.is_dir():
                        shutil.copytree(item, target_item, dirs_exist_ok=True)
                    else:
                        if target_item.exists():
                            target_item.unlink()
                        shutil.move(str(item), str(target_item))
                else:
                    shutil.copy2(str(item), str(target_item))

            shutil.rmtree(tmp_extract, ignore_errors=True)
            if archive_path.exists():
                archive_path.unlink()

            if old_models is not None:
                _link_models_dir(dest, old_models)
            if not (dest / "models").exists() and not (dest / "models").is_symlink():
                (dest / "models").mkdir(exist_ok=True)

            exe_path = get_engine_binary(dest)
            if not exe_path.is_file():
                raise RuntimeError(
                    f"Extraction finished but bin/{engine_executable_name()} was not found in {dest}"
                )
            if os.name != "nt":
                try:
                    os.chmod(exe_path, 0o755)
                except OSError:
                    pass

            if (dest / "requirements.txt").is_file():
                with self._lock:
                    self._state.update(
                        {
                            "stage": "installing_deps",
                            "percent": 100.0,
                            "message": "Syncing Python environment (.venv)...",
                        }
                    )
                    self._auto_update_message = "Syncing Python dependencies..."
                self._sync_venv_deps(dest)

            clear_version_cache()
            verified_ver = get_installed_version(dest) or rel["tag"]

            if on_complete_update is not None:
                on_complete_update(str(dest), was_running)
            elif on_complete_legacy is not None:
                on_complete_legacy(str(dest))

            with self._lock:
                self._state.update(
                    {
                        "active": False,
                        "stage": "completed",
                        "message": f"Basalt {verified_ver} installed to {dest}",
                    }
                )
                self._auto_update_state = "up_to_date"
                self._auto_update_message = f"Basalt {verified_ver} is up to date"
        except Exception as exc:
            shutil.rmtree(tmp_extract, ignore_errors=True)
            if archive_path.exists():
                try:
                    archive_path.unlink()
                except OSError:
                    pass
            with self._lock:
                self._state.update(
                    {
                        "active": False,
                        "stage": "error",
                        "error": str(exc),
                        "message": f"Installation failed: {exc}",
                    }
                )
                self._auto_update_state = "error"
                self._auto_update_message = f"Update failed: {exc}"

    def start_auto_update_loop(
        self,
        *,
        get_config_cb: Callable[[], Dict[str, Any]],
        is_busy_cb: Callable[[], bool],
        stop_engine_cb: Callable[[], bool],
        on_complete_cb: Callable[[str, bool], None],
        is_external_running_cb: Optional[Callable[[], bool]] = None,
    ) -> None:
        """Start the lightweight idle-only background release checker & auto-updater thread."""
        with self._lock:
            if self._auto_thread_started:
                return
            self._auto_thread_started = True

        def _loop() -> None:
            if self._stop_auto_event.wait(_AUTO_CHECK_INITIAL_DELAY_S):
                return
            last_remote_check = 0.0
            while not self._stop_auto_event.is_set():
                cfg = get_config_cb() or {}
                eng_dir = str(cfg.get("engine_dir") or "")
                auto_on = bool(cfg.get("auto_update_engine", True))
                now = time.time()

                with self._lock:
                    active = bool(self._state["active"])

                if not active and eng_dir and is_valid_engine_dir(eng_dir):
                    need_remote = (now - last_remote_check) >= _AUTO_CHECK_INTERVAL_S
                    if need_remote:
                        self.check_for_update(
                            eng_dir, auto_update_enabled=auto_on, force=True
                        )
                        last_remote_check = time.time()

                    info = self.get_update_info(eng_dir, auto_update_enabled=auto_on)
                    if auto_on and info["update_available"]:
                        busy = bool(is_busy_cb())
                        ext_lock = (
                            bool(is_external_running_cb())
                            and not is_git_checkout(eng_dir)
                            if is_external_running_cb
                            else False
                        )
                        if busy or ext_lock:
                            self.mark_deferred_busy(
                                f"Update {info['latest_version']} deferred while inference is active"
                            )
                        else:
                            self.start_update(
                                eng_dir,
                                stop_engine_cb=stop_engine_cb,
                                on_complete=on_complete_cb,
                                force_release_check=False,
                            )
                with self._lock:
                    cur_au_state = self._auto_update_state
                wait_s = _AUTO_DEFER_RETRY_S if cur_au_state == "deferred_busy" else 300.0
                if self._stop_auto_event.wait(wait_s):
                    return

        threading.Thread(target=_loop, name="kuroishi-auto-update", daemon=True).start()
