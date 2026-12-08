"""End-to-end tests for interactive `kuroishi --demo` mode."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kuroishi.demo import is_demo_mode, setup_demo_environment
from kuroishi.server import create_server


class TestDemoMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_env = {
            k: os.environ.get(k)
            for k in (
                "KUROISHI_DATA_DIR",
                "CLAUDE_PROJECTS_DIR",
                "KUROISHI_SKIP_NVIDIA_SMI",
                "KUROISHI_DISABLE_AUTO_UPDATE",
                "KUROISHI_DEMO_MODE",
            )
        }
        cls._demo_root = setup_demo_environment()
        cls.server, cls.studio = create_server("127.0.0.1", 0)
        cls.port = cls.studio.port
        cls._thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls._thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.studio.manager._stop_threads = True
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls._demo_root, ignore_errors=True)
        for k, v in cls._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _req(self, method: str, path: str, body: bytes | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": f"127.0.0.1:{self.port}"}
        if body is not None:
            headers["Origin"] = f"http://127.0.0.1:{self.port}"
            headers["Sec-Fetch-Site"] = "same-origin"
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, json.loads(raw)

    def test_demo_state_preflight_and_sessions(self) -> None:
        self.assertTrue(is_demo_mode())

        s_state, st = self._req("GET", "/api/state")
        self.assertEqual(s_state, 200)
        self.assertTrue(st["demo_mode"])
        self.assertTrue(st["running"])
        self.assertTrue(st["telemetry"]["model_loaded"])
        self.assertGreater(st["telemetry"]["decode_tps"], 150.0)
        self.assertTrue(st["energy"]["has_power_data"])
        self.assertTrue(len(st["requests"]) >= 3)

        s_pf, pf = self._req("GET", "/api/preflight")
        self.assertEqual(s_pf, 200)
        self.assertTrue(pf["demo_mode"])
        self.assertTrue(pf["gpu"]["is_blackwell"])
        self.assertFalse(pf["needs_onboarding"])

        s_sess, sess = self._req("GET", "/api/claude/sessions")
        self.assertEqual(s_sess, 200)
        sids = {item["session_id"] for item in sess.get("sessions", [])}
        self.assertIn("demo-vox-001", sids)
        self.assertIn("demo-vox-002", sids)

        # Start/stop/restart are safe no-ops in demo mode
        for ep in ("/api/start", "/api/restart", "/api/stop"):
            code, d = self._req("POST", ep, body=b"{}")
            self.assertEqual(code, 200)
            self.assertTrue(d["ok"])
            self.assertTrue(d["demo_mode"])


if __name__ == "__main__":
    unittest.main()
