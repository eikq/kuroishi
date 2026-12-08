"""Pure-stdlib hardened HTTP & REST API server for Kuroishi."""

from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from . import APP_NAME, __version__
from .claude_monitor import ClaudeMonitor
from .config import masked_hf_token, save_hf_token
from .demo import apply_demo_state_overlay, demo_hardware, demo_preflight, is_demo_mode
from .engine import BasaltManager
from .hardware import run_preflight
from .installer import EngineInstaller, browse_folder_dialog
from .model_hub import ModelHubService
from .optimizer import (
    WORKLOAD_MODES,
    evaluate_config_warnings,
    recommend_all,
    recommend_flags,
)
from .paths import get_assets_dir, get_ui_dir

MAX_BODY_BYTES = 1_048_576  # 1 MiB cap for JSON API requests

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class _PayloadTooLargeError(Exception):
    """Raised when a POST request body exceeds MAX_BODY_BYTES."""


def _parse_host_header(raw_host: str) -> Tuple[str, Optional[int]]:
    """Parse an HTTP Host header into (hostname_lower, port_or_None)."""
    val = (raw_host or "").strip()
    if not val or any(ch.isspace() for ch in val) or "/" in val or "@" in val:
        return ("", None)
    if val.startswith("["):
        end = val.find("]")
        if end < 0:
            return ("", None)
        host = val[1:end].lower()
        rest = val[end + 1 :]
        if not rest:
            return (host, None)
        if rest.startswith(":") and rest[1:].isdigit():
            return (host, int(rest[1:]))
        return ("", None)
    if ":" in val:
        host, port_str = val.rsplit(":", 1)
        if not port_str.isdigit():
            return ("", None)
        return (host.lower(), int(port_str))
    return (val.lower(), None)


def is_allowed_host(
    raw_host: str,
    bound_host: str,
    bound_port: int,
    allow_remote: bool = False,
) -> bool:
    """Validate Host header to defeat DNS rebinding against localhost."""
    host, port = _parse_host_header(raw_host)
    if not host:
        return False
    if bound_port > 0 and port is not None and port != bound_port:
        return False
    if allow_remote:
        return True
    allowed = set(_LOOPBACK_HOSTS)
    clean_bound = (bound_host or "").strip().strip("[]").lower()
    if clean_bound and clean_bound not in ("0.0.0.0", "::"):
        allowed.add(clean_bound)
    return host in allowed


def is_allowed_origin(
    raw_origin: str,
    bound_host: str,
    bound_port: int,
    allow_remote: bool = False,
) -> bool:
    """Validate Origin header on state-changing requests to prevent cross-origin CSRF."""
    val = (raw_origin or "").strip()
    if not val or val.lower() == "null":
        return False
    try:
        parsed = urllib.parse.urlparse(val)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    if not allow_remote and parsed.scheme != "http":
        return False
    if not parsed.hostname:
        return False
    origin_host = parsed.hostname.lower()
    origin_port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if bound_port > 0 and origin_port != bound_port:
        return False
    if allow_remote:
        return True
    allowed = set(_LOOPBACK_HOSTS)
    clean_bound = (bound_host or "").strip().strip("[]").lower()
    if clean_bound and clean_bound not in ("0.0.0.0", "::"):
        allowed.add(clean_bound)
    return origin_host in allowed


class StudioState:
    """Shared backend services bound to the HTTP handler."""

    def __init__(self, allow_remote: bool = False) -> None:
        self.boot_id: str = uuid.uuid4().hex[:12]
        self.server_started_at: float = time.time()
        self.host: str = ""
        self.port: int = 0
        self.allow_remote: bool = bool(allow_remote)
        self.restart_callback: Optional[Callable[[bool], bool]] = None
        self.manager = BasaltManager()
        self.claude = ClaudeMonitor()
        self.hub = ModelHubService()
        self.installer = EngineInstaller()
        self.ui_dir = get_ui_dir()
        self.assets_dir = get_assets_dir()
        if os.environ.get("KUROISHI_DISABLE_AUTO_UPDATE", "") != "1":
            self.installer.start_auto_update_loop(
                get_config_cb=self._get_config_copy,
                is_busy_cb=self.manager.is_inference_busy,
                stop_engine_cb=self._stop_managed_engine,
                on_complete_cb=self._on_engine_updated,
                is_external_running_cb=self._is_external_running,
            )

    def _get_config_copy(self) -> Dict[str, Any]:
        with self.manager.lock:
            return dict(self.manager.config)

    def _is_external_running(self) -> bool:
        with self.manager.lock:
            return bool(self.manager.external_running)

    def _stop_managed_engine(self) -> bool:
        was_running = self.manager.is_running()
        if was_running:
            self.manager.stop()
        return was_running

    def _on_engine_updated(self, dest_dir: str, was_running: bool) -> None:
        self.manager.link_engine(dest_dir)
        if was_running:
            self.manager.start()


def _content_type_for(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".html":
        return "text/html; charset=utf-8"
    if ext == ".css":
        return "text/css; charset=utf-8"
    if ext == ".js":
        return "application/javascript; charset=utf-8"
    if ext == ".ico":
        return "image/x-icon"
    if ext == ".svg":
        return "image/svg+xml"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def make_handler(studio: StudioState):
    class StudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_security_headers(self, include_csp: bool = False) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if include_csp:
                self.send_header("Content-Security-Policy", CSP_HEADER)

        def _send_bytes(
            self,
            raw: bytes,
            content_type: str,
            code: int = 200,
            include_csp: bool = False,
        ) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers(include_csp=include_csp)
            self.end_headers()
            self.wfile.write(raw)

        def _send_json(self, obj: Any, code: int = 200) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self._send_bytes(raw, "application/json; charset=utf-8", code=code)

        def _validate_host_header(self) -> bool:
            raw_host = self.headers.get("Host", "")
            if not is_allowed_host(
                raw_host, studio.host, studio.port, allow_remote=studio.allow_remote
            ):
                self._send_json(
                    {"ok": False, "error": "Forbidden Host header (DNS rebinding protection)."},
                    code=403,
                )
                return False
            return True

        def _validate_post_security(self) -> Tuple[bool, int]:
            """Enforce Host, Sec-Fetch-Site, Origin, Content-Type, and body size guards on POST."""
            if not self._validate_host_header():
                return (False, 403)

            sec_fetch = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sec_fetch and sec_fetch not in ("same-origin", "none"):
                self._send_json(
                    {"ok": False, "error": "Forbidden cross-site request."},
                    code=403,
                )
                return (False, 403)

            origin = (self.headers.get("Origin") or "").strip()
            if origin and not is_allowed_origin(
                origin, studio.host, studio.port, allow_remote=studio.allow_remote
            ):
                self._send_json(
                    {"ok": False, "error": "Forbidden Origin header (CSRF protection)."},
                    code=403,
                )
                return (False, 403)

            raw_len = (self.headers.get("Content-Length") or "0").strip()
            try:
                content_length = int(raw_len)
            except ValueError:
                self._send_json({"ok": False, "error": "Invalid Content-Length."}, code=400)
                return (False, 400)
            if content_length < 0:
                self._send_json({"ok": False, "error": "Invalid Content-Length."}, code=400)
                return (False, 400)
            if content_length > MAX_BODY_BYTES:
                self._send_json(
                    {"ok": False, "error": f"Request body exceeds {MAX_BODY_BYTES} byte limit."},
                    code=413,
                )
                return (False, 413)

            ctype = (self.headers.get("Content-Type") or "").strip().lower()
            if not ctype.startswith("application/json"):
                self._send_json(
                    {"ok": False, "error": "Content-Type must be application/json."},
                    code=415,
                )
                return (False, 415)

            return (True, content_length)

        def _read_json(self, content_length: int) -> Dict[str, Any]:
            if content_length <= 0:
                return {}
            if content_length > MAX_BODY_BYTES:
                raise _PayloadTooLargeError("Payload too large")
            raw = self.rfile.read(content_length)
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}

        def _serve_static(self, rel_path: str) -> bool:
            clean = rel_path.lstrip("/") or "index.html"
            if clean == "favicon.ico":
                ico = studio.assets_dir / "kuroishi.ico"
                if ico.is_file():
                    self._send_bytes(ico.read_bytes(), "image/x-icon", include_csp=True)
                    return True
                return False
            if clean == "kuroishi.svg":
                svg = studio.assets_dir / "kuroishi.svg"
                if svg.is_file():
                    self._send_bytes(svg.read_bytes(), "image/svg+xml", include_csp=True)
                    return True
                return False
            ui_root = studio.ui_dir.resolve()
            candidate = (ui_root / clean).resolve()
            if not candidate.is_relative_to(ui_root) or not candidate.is_file():
                return False
            self._send_bytes(
                candidate.read_bytes(),
                _content_type_for(candidate),
                include_csp=True,
            )
            return True

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/" or path in (
                "/index.html",
                "/styles.css",
                "/app.js",
                "/favicon.ico",
                "/kuroishi.svg",
            ):
                if not self._validate_host_header():
                    return
                if self._serve_static(path):
                    return
                self.send_error(404)
                return

            if path.startswith("/api/"):
                if not self._validate_host_header():
                    return

            if path == "/api/health":
                self._send_json(
                    {
                        "ok": True,
                        "app": APP_NAME,
                        "version": __version__,
                        "boot_id": studio.boot_id,
                        "pid": os.getpid(),
                        "started_at": studio.server_started_at,
                    }
                )
                return

            if path == "/api/preflight":
                if is_demo_mode():
                    hw = demo_hardware()
                    starters = studio.hub.get_starter_models(hw)
                    self._send_json(demo_preflight(starters))
                    return
                with studio.manager.lock:
                    hw = dict(studio.manager.hardware)
                    eng_dir = str(studio.manager.config.get("engine_dir") or "")
                models = studio.manager.list_models()
                starters = studio.hub.get_starter_models(hw)
                self._send_json(
                    run_preflight(hw, eng_dir, models, starter_models=starters)
                )
                return

            if path == "/api/state":
                snap = studio.manager.snapshot()
                if is_demo_mode():
                    snap = apply_demo_state_overlay(snap, studio.server_started_at)
                claude_snap = studio.claude.get_active_snapshot(
                    api_metrics=snap.get("api_metrics")
                )
                snap["claude_summary"] = claude_snap["claude_summary"]
                snap["active_agents"] = claude_snap["active_agents"]
                snap["boot_id"] = studio.boot_id
                snap["app"] = {"name": APP_NAME, "version": __version__}
                eng_dir = snap["config"].get("engine_dir", "")
                auto_upd = bool(snap["config"].get("auto_update_engine", True))
                snap["engine_status"] = studio.installer.status(
                    eng_dir, auto_update_enabled=auto_upd
                )
                snap["engine_update"] = snap["engine_status"]["engine_update"]
                snap["downloads"] = studio.hub.list_downloads()
                snap["hf_token"] = masked_hf_token()
                self._send_json(snap)
                return

            if path == "/api/claude/sessions":
                self._send_json(
                    studio.claude.list_sessions(api_metrics=studio.manager.get_api_metrics())
                )
                return

            if path == "/api/claude/agents":
                sid = qs.get("session", [""])[0].strip() or None
                self._send_json(
                    studio.claude.get_agents(
                        session_id=sid, api_metrics=studio.manager.get_api_metrics()
                    )
                )
                return

            if path == "/api/claude/session":
                sid = qs.get("id", [""])[0].strip() or None
                agent = qs.get("agent", ["all"])[0].strip() or "all"
                try:
                    limit = int(qs.get("limit", ["120"])[0])
                except ValueError:
                    limit = 120
                limit = max(1, min(300, limit))
                self._send_json(
                    studio.claude.get_session_chat(
                        session_id=sid,
                        agent=agent,
                        limit=limit,
                        api_metrics=studio.manager.get_api_metrics(),
                    )
                )
                return

            if path == "/api/claude/inspector":
                sid = qs.get("id", [""])[0].strip() or None
                self._send_json(
                    studio.claude.get_inspector(
                        session_id=sid,
                        api_metrics=studio.manager.get_api_metrics(),
                    )
                )
                return

            if path == "/api/claude/image":
                img_id = qs.get("id", [""])[0].strip()
                hit = studio.claude.get_image(img_id)
                if hit is None:
                    self.send_error(404)
                    return
                raw_bytes, media_type = hit
                self.send_response(200)
                self.send_header("Content-Type", media_type)
                self.send_header("Content-Length", str(len(raw_bytes)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "private, max-age=3600")
                self.end_headers()
                self.wfile.write(raw_bytes)
                return

            if path == "/api/hardware":
                refresh = qs.get("refresh", ["0"])[0] == "1"
                hw = studio.manager.refresh_hardware(force_gpu_poll=refresh)
                self._send_json({"ok": True, "hardware": hw})
                return

            if path == "/api/optimizer/modes":
                with studio.manager.lock:
                    hw = demo_hardware() if is_demo_mode() else dict(studio.manager.hardware)
                    model = studio.manager.config.get("model")
                    ultra_model = str(studio.manager.config.get("ultracode_model") or "claude-opus-5-5")
                self._send_json(
                    {
                        "ok": True,
                        "modes": WORKLOAD_MODES,
                        "recommendations": recommend_all(
                            hw, selected_model=model, ultracode_model=ultra_model
                        ),
                    }
                )
                return

            if path == "/api/optimizer/recommend":
                with studio.manager.lock:
                    hw = dict(studio.manager.hardware)
                    cur_mode = studio.manager.config.get("workload_mode", "claude_balanced")
                    cur_model = studio.manager.config.get("model")
                    ultra_model = str(studio.manager.config.get("ultracode_model") or "claude-opus-5-5")
                mode = qs.get("mode", [cur_mode])[0]
                model = qs.get("model", [cur_model or ""])[0]
                self._send_json(
                    {
                        "ok": True,
                        **recommend_flags(
                            mode, hw, selected_model=model, ultracode_model=ultra_model
                        ),
                    }
                )
                return

            if path == "/api/hub/catalog":
                q = qs.get("q", [""])[0]
                refresh = qs.get("refresh", ["0"])[0] == "1"
                self._send_json(studio.hub.search_catalog(query=q, refresh=refresh))
                return

            if path == "/api/hub/files":
                repo = qs.get("repo", [""])[0]
                with studio.manager.lock:
                    hw = dict(studio.manager.hardware)
                    engine_dir = studio.manager.config.get("engine_dir", "")
                res = studio.hub.list_repo_files(repo, hw, engine_dir)
                code = 200 if res.get("ok") else 400
                self._send_json(res, code=code)
                return

            if path == "/api/hub/probe":
                repo = qs.get("repo", [""])[0]
                filename = qs.get("filename", [""])[0]
                res = studio.hub.probe_file(repo, filename)
                code = 200 if res.get("ok") else 400
                self._send_json(res, code=code)
                return

            if path == "/api/hub/downloads":
                self._send_json({"ok": True, "downloads": studio.hub.list_downloads()})
                return

            if path == "/api/hub/token":
                self._send_json({"ok": True, **masked_hf_token()})
                return

            if path == "/api/engine/status":
                with studio.manager.lock:
                    eng_dir = studio.manager.config.get("engine_dir", "")
                    auto_upd = bool(studio.manager.config.get("auto_update_engine", True))
                self._send_json(
                    {"ok": True, **studio.installer.status(eng_dir, auto_update_enabled=auto_upd)}
                )
                return

            if path == "/api/engine/latest":
                force = qs.get("refresh", ["0"])[0] == "1"
                self._send_json(studio.installer.get_latest_release(force=force))
                return

            if path == "/api/test":
                self._send_json(studio.manager.test_api())
                return

            self.send_error(404)

        def do_POST(self) -> None:
            path = urllib.parse.urlparse(self.path).path

            ok_sec, content_length = self._validate_post_security()
            if not ok_sec:
                return

            try:
                body = self._read_json(content_length)
            except _PayloadTooLargeError:
                self._send_json(
                    {"ok": False, "error": f"Request body exceeds {MAX_BODY_BYTES} byte limit."},
                    code=413,
                )
                return
            except Exception:
                self._send_json({"ok": False, "error": "Invalid JSON body."}, code=400)
                return

            if path == "/api/config":
                cfg = studio.manager.update_config(body)
                self._send_json({"ok": True, "config": cfg})
                return

            if path == "/api/start":
                if is_demo_mode():
                    if body:
                        studio.manager.update_config(body)
                    self._send_json({"ok": True, "demo_mode": True, "message": "Demo mode — simulated model active"})
                    return
                self._send_json(studio.manager.start(body or None))
                return

            if path == "/api/stop":
                if is_demo_mode():
                    self._send_json({"ok": True, "demo_mode": True, "message": "Demo mode — simulated server stays active"})
                    return
                self._send_json(studio.manager.stop())
                return

            if path == "/api/restart":
                if is_demo_mode():
                    if body:
                        studio.manager.update_config(body)
                    self._send_json({"ok": True, "demo_mode": True, "message": "Demo mode — settings applied"})
                    return
                self._send_json(studio.manager.restart(body or None))
                return

            if path == "/api/studio/restart":
                auto_start = bool(body.get("auto_start", False))
                cb = studio.restart_callback
                if cb is None:
                    self._send_json(
                        {"ok": False, "error": "Restart unavailable in embedded server mode"},
                        code=501,
                    )
                    return
                was_running = studio.manager.is_running()
                cb(auto_start)
                self._send_json(
                    {
                        "ok": True,
                        "restarting": True,
                        "boot_id": studio.boot_id,
                        "was_running": was_running,
                    }
                )
                return

            if path == "/api/logs/clear":
                studio.manager.clear_logs()
                self._send_json({"ok": True})
                return

            if path == "/api/requests/clear":
                studio.manager.clear_requests()
                self._send_json({"ok": True})
                return

            if path == "/api/energy/reset":
                self._send_json(studio.manager.reset_energy())
                return

            if path == "/api/optimizer/apply":
                mode = str(body.get("mode") or "claude_balanced")
                reload_srv = bool(body.get("reload", False))
                extra_patch = {}
                if body.get("model"):
                    extra_patch["model"] = str(body["model"])
                if extra_patch:
                    studio.manager.update_config(extra_patch)
                self._send_json(studio.manager.apply_workload_mode(mode, reload_if_running=reload_srv))
                return

            if path == "/api/optimizer/validate":
                with studio.manager.lock:
                    hw = demo_hardware() if is_demo_mode() else dict(studio.manager.hardware)
                    base_cfg = dict(studio.manager.config)
                incoming = body.get("config") if isinstance(body.get("config"), dict) else body
                merged = dict(base_cfg)
                if isinstance(incoming, dict):
                    for k, v in incoming.items():
                        if k != "mode" and v is not None:
                            merged[k] = v
                mode = str(body.get("mode") or merged.get("workload_mode") or "claude_balanced")
                self._send_json(evaluate_config_warnings(merged, hw, mode=mode))
                return

            if path == "/api/autofix":
                fix_id = str(body.get("fix_id") or "")
                reload_srv = bool(body.get("reload", True))
                self._send_json(studio.manager.apply_autofix(fix_id, reload_if_running=reload_srv))
                return

            if path == "/api/hub/download/start":
                with studio.manager.lock:
                    eng_dir = studio.manager.config.get("engine_dir", "")
                res = studio.hub.start_download(
                    str(body.get("repo_id") or ""),
                    str(body.get("filename") or ""),
                    eng_dir,
                    int(body.get("size_bytes") or 0),
                )
                self._send_json(res, code=200 if res.get("ok") else 400)
                return

            if path == "/api/hub/download/pause":
                self._send_json(studio.hub.pause_download(str(body.get("key") or "")))
                return

            if path == "/api/hub/download/resume":
                with studio.manager.lock:
                    eng_dir = studio.manager.config.get("engine_dir", "")
                self._send_json(studio.hub.resume_download(str(body.get("key") or ""), eng_dir))
                return

            if path == "/api/hub/download/cancel":
                self._send_json(studio.hub.cancel_download(str(body.get("key") or "")))
                return

            if path == "/api/hub/token":
                save_hf_token(str(body.get("token") or ""))
                self._send_json({"ok": True, **masked_hf_token()})
                return

            if path == "/api/engine/link":
                self._send_json(studio.manager.link_engine(str(body.get("engine_dir") or "")))
                return

            if path == "/api/engine/browse":
                with studio.manager.lock:
                    cur = studio.manager.config.get("engine_dir", "")
                chosen = browse_folder_dialog(cur)
                self._send_json({"ok": True, "path": chosen or ""})
                return

            if path == "/api/engine/install":
                target = body.get("target_dir")
                res = studio.installer.start_install(
                    str(target) if target else None,
                    on_complete=lambda p: studio.manager.link_engine(p),
                )
                self._send_json(res)
                return

            if path == "/api/engine/check-update":
                with studio.manager.lock:
                    eng_dir = str(studio.manager.config.get("engine_dir") or "")
                    auto_upd = bool(studio.manager.config.get("auto_update_engine", True))
                res = studio.installer.check_for_update(
                    eng_dir, auto_update_enabled=auto_upd, force=True
                )
                self._send_json(res)
                return

            if path == "/api/engine/update":
                force = bool(body.get("force", False))
                with studio.manager.lock:
                    eng_dir = str(studio.manager.config.get("engine_dir") or "")
                if studio.manager.is_inference_busy() and not force:
                    studio.installer.mark_deferred_busy(
                        "Update deferred while inference is active"
                    )
                    self._send_json(
                        {
                            "ok": False,
                            "deferred_busy": True,
                            "error": "Inference is actively running. Wait until idle or confirm force update.",
                        },
                        code=409,
                    )
                    return
                res = studio.installer.start_update(
                    eng_dir,
                    stop_engine_cb=studio._stop_managed_engine,
                    on_complete=studio._on_engine_updated,
                    force_release_check=False,
                )
                self._send_json(res, code=200 if res.get("ok") else 400)
                return

            self.send_error(404)

    return StudioHandler


def create_server(
    host: str,
    port: int,
    studio: Optional[StudioState] = None,
    allow_remote: bool = False,
) -> tuple[ThreadingHTTPServer, StudioState]:
    """Instantiate the ThreadingHTTPServer bound to *host*:*port*."""
    state = studio or StudioState(allow_remote=allow_remote)
    state.host = host
    state.port = port
    state.allow_remote = bool(allow_remote or state.allow_remote)
    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer((host, port), make_handler(state))
    # Update port when ephemeral port 0 was requested
    state.port = int(server.server_address[1])
    return server, state
