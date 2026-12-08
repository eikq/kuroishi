"""Security, CSRF, DNS-rebinding, CLI bind-guard, and validation tests."""

from __future__ import annotations

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kuroishi import __main__ as cli_main
from kuroishi.config import load_hf_token, masked_hf_token, save_hf_token
from kuroishi.model_hub import validate_repo_id
from kuroishi.server import MAX_BODY_BYTES, StudioState, create_server, is_allowed_host, is_allowed_origin


class TestHostAndOriginValidation(unittest.TestCase):
    def test_allowed_hosts(self) -> None:
        self.assertTrue(is_allowed_host("127.0.0.1:7860", "127.0.0.1", 7860))
        self.assertTrue(is_allowed_host("localhost:7860", "127.0.0.1", 7860))
        self.assertTrue(is_allowed_host("[::1]:7860", "127.0.0.1", 7860))
        self.assertFalse(is_allowed_host("evil.example:7860", "127.0.0.1", 7860))
        self.assertFalse(is_allowed_host("127.0.0.1:9999", "127.0.0.1", 7860))
        self.assertFalse(is_allowed_host("", "127.0.0.1", 7860))

    def test_allowed_origins(self) -> None:
        self.assertTrue(is_allowed_origin("http://127.0.0.1:7860", "127.0.0.1", 7860))
        self.assertTrue(is_allowed_origin("http://localhost:7860", "127.0.0.1", 7860))
        self.assertFalse(is_allowed_origin("https://evil.example", "127.0.0.1", 7860))
        self.assertFalse(is_allowed_origin("http://127.0.0.1:9999", "127.0.0.1", 7860))
        self.assertFalse(is_allowed_origin("null", "127.0.0.1", 7860))

    def test_repo_id_validation(self) -> None:
        self.assertEqual(validate_repo_id("jesdga/Qwen4-35B-A3B-Basalt"), "jesdga/Qwen4-35B-A3B-Basalt")
        self.assertIsNone(validate_repo_id("../../evil"))
        self.assertIsNone(validate_repo_id("owner/.."))
        self.assertIsNone(validate_repo_id("owner/repo/extra"))
        self.assertIsNone(validate_repo_id("owner/repo?foo=bar"))
        self.assertIsNone(validate_repo_id(""))

    def test_cli_refuses_non_loopback_without_allow_remote(self) -> None:
        self.assertTrue(cli_main.is_loopback_host("127.0.0.1"))
        self.assertTrue(cli_main.is_loopback_host("localhost"))
        self.assertTrue(cli_main.is_loopback_host("::1"))
        self.assertFalse(cli_main.is_loopback_host("0.0.0.0"))
        rc = cli_main.main(["--host", "0.0.0.0", "--no-window"])
        self.assertEqual(rc, 2)


class TestLiveHttpSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls._old_env = {
            k: os.environ.get(k)
            for k in (
                "KUROISHI_DATA_DIR",
                "KUROISHI_SKIP_NVIDIA_SMI",
                "KUROISHI_DISABLE_AUTO_UPDATE",
            )
        }
        os.environ["KUROISHI_DATA_DIR"] = cls._tmp.name
        os.environ["KUROISHI_SKIP_NVIDIA_SMI"] = "1"
        os.environ["KUROISHI_DISABLE_AUTO_UPDATE"] = "1"

        cls.state = StudioState()
        cls.server, cls.state = create_server("127.0.0.1", 0, studio=cls.state)
        cls.port = cls.state.port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.state.manager._stop_threads = True
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls._tmp.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            hdrs = dict(headers or {})
            if "Host" not in hdrs:
                hdrs["Host"] = f"127.0.0.1:{self.port}"
            if body and "Content-Length" not in hdrs:
                hdrs["Content-Length"] = str(len(body))
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    def test_static_root_and_security_headers(self) -> None:
        status, hdrs, raw = self._req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"<!DOCTYPE html>", raw)
        self.assertEqual(hdrs.get("x-frame-options"), "DENY")
        self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
        self.assertEqual(hdrs.get("referrer-policy"), "no-referrer")
        self.assertIn("default-src 'self'", hdrs.get("content-security-policy", ""))

        for asset_path in ("/favicon.ico", "/kuroishi.svg"):
            st, _, data = self._req("GET", asset_path)
            self.assertEqual(st, 200, f"Expected 200 for {asset_path}")
            self.assertGreater(len(data), 50)

    def test_api_health_and_preflight(self) -> None:
        status, _, raw = self._req("GET", "/api/health")
        self.assertEqual(status, 200)
        data = json.loads(raw)
        self.assertEqual(data["app"], "Kuroishi Studio")
        self.assertTrue(data["ok"])

        status, _, raw = self._req("GET", "/api/preflight")
        self.assertEqual(status, 200)
        pf = json.loads(raw)
        self.assertTrue(pf["ok"])
        for key in ("gpu", "driver", "cuda", "python", "memory", "starter_models", "needs_onboarding"):
            self.assertIn(key, pf)
        self.assertEqual(len(pf["starter_models"]), 3)

    def test_dns_rebinding_host_blocked(self) -> None:
        status, _, _ = self._req("GET", "/api/state", headers={"Host": f"evil.example:{self.port}"})
        self.assertEqual(status, 403)
        status, _, _ = self._req(
            "POST",
            "/api/config",
            body=b"{}",
            headers={
                "Host": f"evil.example:{self.port}",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 403)

    def test_csrf_origin_and_sec_fetch_blocked(self) -> None:
        status, _, _ = self._req(
            "POST",
            "/api/config",
            body=b'{"port":8080}',
            headers={
                "Origin": "https://evil.example",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 403)

        status, _, _ = self._req(
            "POST",
            "/api/config",
            body=b'{"port":8080}',
            headers={
                "Sec-Fetch-Site": "cross-site",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 403)

    def test_non_json_content_type_rejected(self) -> None:
        status, _, _ = self._req(
            "POST",
            "/api/config",
            body=b'{"port":8080}',
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)
        # Zero-byte POST without Content-Type must also return 415
        status_empty, _, _ = self._req("POST", "/api/energy/reset", body=b"", headers={})
        self.assertEqual(status_empty, 415)

    def test_oversized_body_rejected(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest("POST", "/api/config")
            conn.putheader("Host", f"127.0.0.1:{self.port}")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(MAX_BODY_BYTES + 10))
            conn.endheaders()
            resp = conn.getresponse()
            self.assertEqual(resp.status, 413)
        finally:
            conn.close()

    def test_valid_same_origin_post_succeeds(self) -> None:
        status, _, raw = self._req(
            "POST",
            "/api/config",
            body=b'{"fit_max_tokens":true}',
            headers={
                "Origin": f"http://127.0.0.1:{self.port}",
                "Sec-Fetch-Site": "same-origin",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)["ok"])

    def test_energy_reset_endpoint_and_state_energy_field(self) -> None:
        status, _, raw = self._req("GET", "/api/state")
        self.assertEqual(status, 200)
        st = json.loads(raw)
        self.assertIn("energy", st)
        self.assertIn("energy", st["api_metrics"])
        for k in ("gpu_w", "est_wall_w", "est_wall_kwh", "est_cost", "cost_per_million_tokens", "live_cost_per_hour", "has_power_data"):
            self.assertIn(k, st["energy"])
        self.assertIsInstance(st["energy"]["has_power_data"], bool)

        # CSRF & Content-Type enforced on /api/energy/reset
        s_evil, _, _ = self._req(
            "POST",
            "/api/energy/reset",
            body=b"{}",
            headers={"Origin": "https://evil.example", "Content-Type": "application/json"},
        )
        self.assertEqual(s_evil, 403)
        s_plain, _, _ = self._req(
            "POST",
            "/api/energy/reset",
            body=b"{}",
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(s_plain, 415)
        s_ok, _, raw_ok = self._req(
            "POST",
            "/api/energy/reset",
            body=b"{}",
            headers={
                "Origin": f"http://127.0.0.1:{self.port}",
                "Sec-Fetch-Site": "same-origin",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(s_ok, 200)
        self.assertTrue(json.loads(raw_ok)["ok"])

    def test_hub_repo_traversal_and_image_traversal_rejected(self) -> None:
        status, _, raw = self._req("GET", "/api/hub/files?repo=../../evil")
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(raw)["ok"])

        status, _, _ = self._req("GET", "/api/claude/image?id=../../windows/win.ini")
        self.assertEqual(status, 404)

    def test_optimizer_validate_endpoint(self) -> None:
        payload = json.dumps({
            "mode": "claude_max_think",
            "config": {"max_context": 1048576, "kv": "int8", "max_running": 1, "vram_reserve_mib": 512},
        }).encode("utf-8")
        status, _, raw = self._req(
            "POST",
            "/api/optimizer/validate",
            body=payload,
            headers={
                "Origin": f"http://127.0.0.1:{self.port}",
                "Sec-Fetch-Site": "same-origin",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 200)
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        self.assertIn("warnings", data)
        self.assertIn("plain_explanations", data)
        self.assertTrue(len(data["plain_explanations"]) >= 5)

    def test_hf_token_storage_roundtrip(self) -> None:
        save_hf_token("hf_testtoken123456")
        self.assertEqual(load_hf_token(), "hf_testtoken123456")
        self.assertEqual(masked_hf_token(), {"has_token": True, "masked": "hf_t...3456"})
        save_hf_token("")
        self.assertEqual(load_hf_token(), "")
        self.assertFalse(masked_hf_token()["has_token"])


if __name__ == "__main__":
    unittest.main()
