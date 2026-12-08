"""CLI entrypoint for launching Kuroishi."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

from . import APP_NAME, DEFAULT_HOST, DEFAULT_PORT, __version__
from .demo import setup_demo_environment
from .desktop import install_desktop_shortcut, launch_desktop_window
from .server import StudioState, create_server

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0)


def is_loopback_host(host: str) -> bool:
    """Return True if *host* binds strictly to the local loopback interface."""
    clean = (host or "").strip().strip("[]").lower()
    if clean in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        return ipaddress.ip_address(clean).is_loopback
    except ValueError:
        return False


def _existing_studio_alive(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=0.8) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return data.get("app") == APP_NAME
    except Exception:
        return False
    return False


def _bind_server_with_retry(host: str, port: int, wait_bind: float, allow_remote: bool = False):
    """Instantiate StudioState once and bind the HTTP server, retrying on OSError if requested."""
    studio = StudioState(allow_remote=allow_remote)
    deadline = time.monotonic() + max(0.0, float(wait_bind or 0.0))
    while True:
        try:
            return create_server(host, port, studio=studio, allow_remote=allow_remote)
        except OSError:
            if time.monotonic() >= deadline:
                studio.manager._stop_threads = True
                raise
            time.sleep(0.15)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kuroishi",
        description=f"Launch {APP_NAME} v{__version__} — weightless, 0-VRAM desktop companion for Basalt",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Bind port (default: 7860)")
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Explicitly allow binding to a non-loopback host (UNAUTHENTICATED — trusted LAN only!)",
    )
    parser.add_argument(
        "--no-window",
        action="store_true",
        help="Serve HTTP UI only without opening a desktop app window",
    )
    parser.add_argument(
        "--install-desktop",
        action="store_true",
        help="Install a Desktop / Application launcher shortcut and exit",
    )
    parser.add_argument(
        "--wait-bind",
        type=float,
        default=0.0,
        help="Wait and retry binding the HTTP port for up to N seconds (used during self-restart)",
    )
    parser.add_argument(
        "--auto-start",
        action="store_true",
        help="Automatically launch the configured Basalt model after binding",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run interactive demo mode with mock Blackwell telemetry and sample Agent Sessions (no GPU required)",
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args(argv)

    if args.demo:
        setup_demo_environment()
        print(f"{APP_NAME} v{__version__} — Interactive --demo mode (mock RTX 5090 telemetry + sample Agent Sessions)")

    if args.install_desktop:
        res = install_desktop_shortcut()
        if res.get("ok"):
            print(f"Installed desktop entry: {res.get('path')}")
            return 0
        print(f"Failed to install desktop entry: {res.get('error')}", file=sys.stderr)
        return 1

    if not is_loopback_host(args.host):
        if not args.allow_remote:
            print(
                f"ERROR: Refusing to bind {APP_NAME} to non-loopback host '{args.host}' without --allow-remote.\n"
                f"{APP_NAME} exposes local engine control & filesystem APIs with NO authentication.\n"
                "Keep the default 127.0.0.1, or pass --allow-remote ONLY on a trusted private network.",
                file=sys.stderr,
            )
            return 2
        print(
            f"WARNING: {APP_NAME} is binding to non-loopback host '{args.host}' with --allow-remote.\n"
            "WARNING: There is NO authentication on /api/* endpoints. Do NOT expose this port to the internet!",
            file=sys.stderr,
        )

    probe_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{probe_host}:{args.port}"
    if args.wait_bind <= 0 and _existing_studio_alive(url):
        print(f"{APP_NAME} is already running at {url}")
        if not args.no_window:
            launch_desktop_window(url)
        return 0

    server, studio = _bind_server_with_retry(
        args.host, args.port, args.wait_bind, allow_remote=args.allow_remote
    )
    print(f"{APP_NAME} v{__version__} running at http://{args.host}:{studio.port}")

    restart_lock = threading.Lock()
    restart_thread_ref: list[Optional[threading.Thread]] = [None]

    def request_restart(auto_start: bool = False) -> bool:
        with restart_lock:
            if restart_thread_ref[0] is not None:
                return False

            def _do_restart() -> None:
                time.sleep(0.25)
                try:
                    studio.manager._stop_threads = True
                    studio.manager.stop()
                except Exception:
                    pass
                try:
                    server.shutdown()
                except Exception:
                    pass
                try:
                    server.server_close()
                except Exception:
                    pass

                src_dir = Path(__file__).resolve().parents[1]
                env = os.environ.copy()
                env["PYTHONUTF8"] = "1"
                env["PYTHONIOENCODING"] = "utf-8"
                if (src_dir / "kuroishi" / "__init__.py").is_file():
                    existing_pp = env.get("PYTHONPATH", "").strip()
                    src_str = str(src_dir)
                    if existing_pp:
                        parts = existing_pp.split(os.pathsep)
                        if src_str not in parts:
                            env["PYTHONPATH"] = src_str + os.pathsep + existing_pp
                    else:
                        env["PYTHONPATH"] = src_str

                cmd = [
                    sys.executable,
                    "-m",
                    "kuroishi",
                    "--host",
                    args.host,
                    "--port",
                    str(studio.port),
                    "--no-window",
                    "--wait-bind",
                    "6.0",
                ]
                if args.allow_remote:
                    cmd.append("--allow-remote")
                if auto_start:
                    cmd.append("--auto-start")

                creationflags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
                popen_kwargs: dict[str, object] = {
                    "cwd": str(Path.cwd()),
                    "env": env,
                    "stdin": subprocess.DEVNULL,
                    "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL,
                    "close_fds": True,
                }
                if os.name == "nt":
                    popen_kwargs["creationflags"] = creationflags
                else:
                    popen_kwargs["start_new_session"] = True

                try:
                    subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
                finally:
                    os._exit(0)

            t = threading.Thread(target=_do_restart, name="kuroishi-restart", daemon=False)
            restart_thread_ref[0] = t
            t.start()
            return True

    studio.restart_callback = request_restart

    def _shutdown_handler(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _shutdown_handler)
        except Exception:
            pass

    window_proc = None
    if not args.no_window:
        def _open_window() -> None:
            nonlocal window_proc
            window_proc = launch_desktop_window(f"http://{probe_host}:{studio.port}")

        threading.Timer(0.45, _open_window).start()

    if args.auto_start:
        threading.Timer(0.4, studio.manager.start).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\nShutting down {APP_NAME}...")
    finally:
        rt = restart_thread_ref[0]
        if rt is not None:
            rt.join(timeout=10.0)
        else:
            studio.manager._stop_threads = True
            studio.manager.stop()
            server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
