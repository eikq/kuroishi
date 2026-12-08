"""GPU-free standalone desktop window launcher and OS desktop shortcut installer."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, Optional

from . import APP_NAME
from .paths import get_assets_dir, get_data_dir, get_repo_root, get_webview_profile_dir

CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STARTF_USESHOWWINDOW = getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
SW_SHOWNORMAL = 1


def _log_launch(message: str) -> None:
    try:
        log_path = get_data_dir() / "launcher.log"
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {message}\n")
    except Exception:
        pass


def find_app_browser() -> Optional[Path]:
    """Locate Edge, Chrome, Chromium, or Brave executable for GPU-free --app window mode."""
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "Microsoft"
            / "Edge"
            / "Application"
            / "msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "Microsoft"
            / "Edge"
            / "Application"
            / "msedge.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "BraveSoftware"
            / "Brave-Browser"
            / "Application"
            / "brave.exe",
        ]
        for cand in candidates:
            if cand.is_file():
                return cand
    for name in (
        "google-chrome",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "msedge",
        "brave-browser",
        "brave",
        "chrome",
    ):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def launch_desktop_window(url: str) -> Optional[subprocess.Popen[bytes]]:
    """Launch a standalone GPU-free app window pointing at *url*.

    Passing --disable-gpu, --disable-gpu-compositing, and an isolated
    --user-data-dir keeps the UI process from touching the GPU (0 MiB VRAM).
    """
    browser = find_app_browser()
    if browser is None:
        _log_launch(f"No Chromium/Edge/Chrome found; falling back to webbrowser.open({url})")
        webbrowser.open(url)
        return None

    profile_dir = get_webview_profile_dir()
    cmd = [
        str(browser),
        f"--app={url}",
        "--new-window",
        "--disable-gpu",
        "--disable-gpu-compositing",
        "--disable-background-mode",
        "--window-size=1320,880",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if "edge" in browser.name.lower():
        cmd.append("--disable-features=msEdgeSidebarV2")

    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= STARTF_USESHOWWINDOW
        si.wShowWindow = SW_SHOWNORMAL
        kwargs["startupinfo"] = si
        kwargs["creationflags"] = CREATE_NEW_PROCESS_GROUP

    try:
        proc = subprocess.Popen(cmd, **kwargs)
        _log_launch(f"Launched {browser.name} PID={proc.pid} url={url} profile={profile_dir}")
        return proc
    except Exception as exc:
        _log_launch(f"Launch failed ({browser}): {exc}")
        webbrowser.open(url)
        return None


def install_desktop_shortcut() -> Dict[str, Any]:
    """Install a Desktop / Application launcher entry on Linux (.desktop) or Windows (.lnk)."""
    assets = get_assets_dir()
    if os.name != "nt":
        apps_dir = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        icons_dir = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "icons" / "hicolor" / "scalable" / "apps"
        icons_dir.mkdir(parents=True, exist_ok=True)

        icon_dst = icons_dir / "kuroishi.svg"
        svg_src = assets / "kuroishi.svg"
        if svg_src.is_file():
            shutil.copy2(svg_src, icon_dst)

        cli_exe = shutil.which("kuroishi")
        exec_cmd = cli_exe if cli_exe else f'"{sys.executable}" -m kuroishi'
        desktop_file = apps_dir / "kuroishi.desktop"
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Version=1.0\n"
            f"Name={APP_NAME}\n"
            "Comment=Weightless, 0-VRAM desktop companion for the Basalt Blackwell LLM engine\n"
            f"Exec={exec_cmd}\n"
            f"Icon={icon_dst if icon_dst.is_file() else 'kuroishi'}\n"
            "Terminal=false\n"
            "Categories=Development;Utility;\n"
            "StartupWMClass=kuroishi\n"
        )
        desktop_file.write_text(content, encoding="utf-8")
        try:
            os.chmod(desktop_file, 0o755)
        except OSError:
            pass
        return {"ok": True, "path": str(desktop_file), "icon": str(icon_dst)}

    # Windows Desktop + Start Menu shortcut via WScript.Shell
    repo = get_repo_root()
    vbs = repo / "Kuroishi.vbs"
    ico = assets / "kuroishi.ico"
    if vbs.is_file():
        target_path = "wscript.exe"
        arguments = f'"{vbs}"'
        work_dir = str(repo)
    else:
        py_exe = Path(sys.executable)
        pyw = py_exe.with_name("pythonw.exe")
        target_path = str(pyw if pyw.is_file() else py_exe)
        arguments = "-m kuroishi"
        work_dir = str(Path.home())

    def _ps_esc(val: str) -> str:
        return val.replace("'", "''")

    ps = (
        "$wsh = New-Object -ComObject WScript.Shell; "
        "$desktop = [Environment]::GetFolderPath('Desktop'); "
        "$lnk = Join-Path $desktop 'Kuroishi.lnk'; "
        "$s = $wsh.CreateShortcut($lnk); "
        f"$s.TargetPath = '{_ps_esc(target_path)}'; "
        f"$s.Arguments = '{_ps_esc(arguments)}'; "
        f"$s.WorkingDirectory = '{_ps_esc(work_dir)}'; "
        "$s.Description = 'Kuroishi — Local Blackwell Companion for Basalt'; "
    )
    if ico.is_file():
        ps += f"$s.IconLocation = '{_ps_esc(str(ico))},0'; "
    ps += "$s.Save(); Write-Output $lnk"

    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            text=True,
            stderr=subprocess.PIPE,
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        ).strip()
        return {"ok": True, "path": out, "icon": str(ico) if ico.is_file() else ""}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
