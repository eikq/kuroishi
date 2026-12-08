"""Unit tests for Electricity Cost Estimator and Rich Agent Session Summary."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kuroishi.claude_monitor import ClaudeMonitor
from kuroishi.config import DEFAULT_CONFIG, sanitize_config
from kuroishi.engine import BasaltManager


class TestEnergyEstimator(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = {
            k: os.environ.get(k)
            for k in (
                "KUROISHI_DATA_DIR",
                "KUROISHI_SKIP_NVIDIA_SMI",
                "KUROISHI_DISABLE_AUTO_UPDATE",
            )
        }
        os.environ["KUROISHI_DATA_DIR"] = self._tmp.name
        os.environ["KUROISHI_SKIP_NVIDIA_SMI"] = "1"
        os.environ["KUROISHI_DISABLE_AUTO_UPDATE"] = "1"

    def tearDown(self) -> None:
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_config_electricity_sanitization(self) -> None:
        self.assertEqual(DEFAULT_CONFIG["electricity_rate_kwh"], 0.15)
        self.assertEqual(DEFAULT_CONFIG["electricity_currency"], "$")
        self.assertEqual(DEFAULT_CONFIG["system_overhead_w"], 65)
        self.assertEqual(DEFAULT_CONFIG["psu_efficiency"], 0.90)

        clean = sanitize_config(
            {
                "electricity_rate_kwh": 999.0,
                "electricity_currency": "  EURXXX  ",
                "system_overhead_w": -50,
                "psu_efficiency": 0.10,
            }
        )
        self.assertEqual(clean["electricity_rate_kwh"], 100.0)
        self.assertEqual(clean["electricity_currency"], "EURX")
        self.assertEqual(clean["system_overhead_w"], 0)
        self.assertEqual(clean["psu_efficiency"], 0.50)

    def test_energy_integration_dt_clamping_wall_formula_and_reset(self) -> None:
        mgr = BasaltManager()
        try:
            mgr._stop_threads = True
            with mgr.lock:
                mgr.config["electricity_rate_kwh"] = 0.20
                mgr.config["electricity_currency"] = "$"
                mgr.config["system_overhead_w"] = 65
                mgr.config["psu_efficiency"] = 0.90

                # Sample 1 at t=100.0 (sets baseline timestamp, no dt yet)
                mgr._integrate_energy_sample_locked(165.0, now_ts=100.0)
                self.assertEqual(mgr._energy_samples, 1)
                self.assertEqual(mgr._energy_active_s, 0.0)

                # Sample 2 at t=105.0 (dt=5.0s)
                mgr._integrate_energy_sample_locked(165.0, now_ts=105.0)
                self.assertAlmostEqual(mgr._energy_active_s, 5.0, places=4)

                # Sample 3 after simulated 1-hour sleep at t=3705.0 -> dt MUST clamp to 10.0s!
                mgr._integrate_energy_sample_locked(165.0, now_ts=3705.0)
                self.assertAlmostEqual(mgr._energy_active_s, 15.0, places=4)

                expected_wall_w = (165.0 + 65.0) / 0.90
                expected_gpu_wh = 165.0 * (15.0 / 3600.0)
                expected_wall_wh = expected_wall_w * (15.0 / 3600.0)
                self.assertAlmostEqual(mgr._energy_gpu_wh, expected_gpu_wh, places=6)
                self.assertAlmostEqual(mgr._energy_wall_wh, expected_wall_wh, places=6)

                snap = mgr._compute_energy_snapshot(
                    cfg=mgr.config,
                    gpu_w=165.0,
                    reachable=True,
                    totals_prompt=1_500_000,
                    totals_written=500_000,
                    gpu_wh=mgr._energy_gpu_wh,
                    wall_wh=mgr._energy_wall_wh,
                    active_s=mgr._energy_active_s,
                    samples=mgr._energy_samples,
                    gpu_w_sum=mgr._energy_gpu_w_sum,
                    wall_w_sum=mgr._energy_wall_w_sum,
                )

            self.assertTrue(snap["has_power_data"])
            self.assertEqual(snap["gpu_w"], 165.0)
            self.assertAlmostEqual(snap["est_wall_w"], round(expected_wall_w, 1), places=1)
            self.assertEqual(snap["active_seconds"], 15)
            self.assertEqual(snap["total_tokens_counted"], 2_000_000)
            self.assertGreater(snap["est_cost"], 0.0)
            self.assertGreater(snap["est_cost"], snap["est_cost_gpu_only"])
            self.assertGreater(snap["cost_per_million_tokens"], 0.0)
            self.assertAlmostEqual(
                snap["live_cost_per_hour"],
                round((round(expected_wall_w, 1) / 1000.0) * 0.20, 4),
                places=4,
            )

            # Reset clears accumulators and sets has_power_data=False
            res = mgr.reset_energy()
            self.assertTrue(res["ok"])
            self.assertFalse(res["energy"]["has_power_data"])
            self.assertEqual(res["energy"]["est_wall_wh"], 0.0)
            self.assertEqual(res["energy"]["active_seconds"], 0)
        finally:
            mgr._stop_threads = True

    def test_energy_zero_when_stopped(self) -> None:
        snap = BasaltManager._compute_energy_snapshot(
            cfg=DEFAULT_CONFIG,
            gpu_w=0.0,
            reachable=False,
            totals_prompt=0,
            totals_written=0,
            gpu_wh=0.0,
            wall_wh=0.0,
            active_s=0.0,
            samples=0,
            gpu_w_sum=0.0,
            wall_w_sum=0.0,
        )
        self.assertFalse(snap["has_power_data"])
        self.assertEqual(snap["est_cost"], 0.0)
        self.assertEqual(snap["cost_per_million_tokens"], 0.0)
        self.assertEqual(snap["live_cost_per_hour"], 0.0)


class TestRichSessionSummary(unittest.TestCase):
    def test_session_summary_totals_cache_hit_active_work_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "demo-project"
            proj.mkdir()
            jsonl = proj / "sess-summary-test.jsonl"
            records = [
                {
                    "type": "user",
                    "timestamp": "2026-12-06T10:00:00.000Z",
                    "cwd": "/workspace/demo-app",
                    "message": {"role": "user", "content": "Refactor parser and add tests"},
                },
                {
                    "type": "assistant",
                    "timestamp": "2026-12-06T10:00:02.000Z",
                    "requestId": "req-1",
                    "message": {
                        "id": "msg-1",
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "Checking parser.py"},
                            {
                                "type": "tool_use",
                                "id": "tu-1",
                                "name": "Edit",
                                "input": {
                                    "file_path": "/workspace/demo-app/parser.py",
                                    "old_string": "a = 1",
                                    "new_string": "a = 2",
                                },
                            },
                        ],
                        "usage": {
                            "input_tokens": 1000,
                            "cache_creation_input_tokens": 500,
                            "cache_read_input_tokens": 4500,
                            "output_tokens": 300,
                        },
                        "stop_reason": "tool_use",
                    },
                },
                {
                    "type": "assistant",
                    "timestamp": "2026-12-06T10:00:12.000Z",
                    "requestId": "req-1",
                    "message": {
                        "id": "msg-1",
                        "role": "assistant",
                        "content": [{"type": "text", "text": "Updated parser.py."}],
                        "usage": {
                            "input_tokens": 1000,
                            "cache_creation_input_tokens": 500,
                            "cache_read_input_tokens": 4500,
                            "output_tokens": 300,
                        },
                        "stop_reason": "end_turn",
                    },
                },
                # 10-minute idle gap before turn 2 (elapsed_s >> active_work_s)
                {
                    "type": "assistant",
                    "timestamp": "2026-12-06T10:10:12.000Z",
                    "requestId": "req-2",
                    "message": {
                        "id": "msg-2",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "tu-2",
                                "name": "Write",
                                "input": {
                                    "file_path": "/workspace/demo-app/test_parser.py",
                                    "content": "assert True\n",
                                },
                            },
                        ],
                        "usage": {
                            "input_tokens": 500,
                            "cache_creation_input_tokens": 0,
                            "cache_read_input_tokens": 3500,
                            "output_tokens": 200,
                        },
                        "stop_reason": "tool_use",
                    },
                },
                {
                    "type": "assistant",
                    "timestamp": "2026-12-06T10:10:17.000Z",
                    "requestId": "req-2",
                    "message": {
                        "id": "msg-2",
                        "role": "assistant",
                        "content": [{"type": "text", "text": "Created tests."}],
                        "usage": {
                            "input_tokens": 500,
                            "cache_creation_input_tokens": 0,
                            "cache_read_input_tokens": 3500,
                            "output_tokens": 200,
                        },
                        "stop_reason": "end_turn",
                    },
                },
            ]
            jsonl.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

            mon = ClaudeMonitor(projects_dir=Path(td))
            chat = mon.get_session_chat(session_id="sess-summary-test")
            self.assertTrue(chat["available"])
            s = chat["session"]

            # Input = (1000+500) + 500 = 2000; Cache read = 4500 + 3500 = 8000; Output = 300 + 200 = 500
            self.assertEqual(s["total_input_tokens"], 2000)
            self.assertEqual(s["total_cache_read_tokens"], 8000)
            self.assertEqual(s["total_output_tokens"], 500)
            self.assertEqual(s["total_tokens"], 10500)
            self.assertEqual(s["cache_hit_pct"], 80.0)
            self.assertEqual(s["turns"], 2)
            self.assertEqual(s["total_turns"], 2)
            self.assertEqual(s["total_tool_calls"], 2)
            self.assertEqual(s["files_changed_count"], 2)
            # Wall time = 617s (10m17s), active work = 10s + 5s = 15s (distinct!)
            self.assertEqual(s["elapsed_s"], 617)
            self.assertEqual(s["active_work_s"], 15)


if __name__ == "__main__":
    unittest.main()
