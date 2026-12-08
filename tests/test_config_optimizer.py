"""Configuration, optimizer, fitment, preflight, and package resource tests."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kuroishi.config import DEFAULT_CONFIG
from kuroishi.hardware import parse_driver_version, run_preflight
from kuroishi.model_hub import FEATURED_REPOS, _estimate_active_vram_ram_gib, score_fitment
from kuroishi.optimizer import (
    WORKLOAD_MODES,
    evaluate_config_warnings,
    recommend_all,
    recommend_flags,
)
from kuroishi.paths import get_assets_dir, get_ui_dir


class TestConfigAndOptimizer(unittest.TestCase):
    def test_safe_defaults(self) -> None:
        self.assertEqual(DEFAULT_CONFIG["model"], "")
        self.assertFalse(DEFAULT_CONFIG["vram_elastic"])
        self.assertTrue(DEFAULT_CONFIG["fit_max_tokens"])
        self.assertEqual(DEFAULT_CONFIG["ultracode_model"], "claude-opus-5-5")

    def test_optimizer_safe_opt_in_bypass_permissions(self) -> None:
        hw = {"vram_total_mib": 24576, "ram_total_gib": 64.0, "is_windows": True, "gpu_name": "RTX 5090 Laptop"}
        recs = recommend_all(hw, selected_model="Qwen4-35B-A3B-NVFP4.basalt", ultracode_model="custom-ultra-1")
        self.assertEqual(len(recs), len(WORKLOAD_MODES))
        for mode_id, rec in recs.items():
            cenv = rec["claude_env"]
            self.assertFalse(cenv["bypass_permissions"], f"{mode_id} must default bypass_permissions=False")
            self.assertNotIn("--dangerously-skip-permissions", cenv["launch_cmd"])
        self.assertEqual(recs["claude_ultra"]["claude_env"]["anthropic_model"], "custom-ultra-1")

    def test_max_thinking_solo_preset(self) -> None:
        hw24 = {"vram_total_mib": 24576, "ram_total_gib": 64.0, "is_windows": True, "gpu_name": "RTX 5090 Laptop"}
        rec = recommend_flags("claude_max_think", hw24, selected_model="Qwen4-35B-A3B-NVFP4.basalt")
        f = rec["flags"]
        self.assertEqual(f["max_running"], 1)
        self.assertEqual(f["max_context"], 524288)
        self.assertEqual(f["kv"], "int8")
        self.assertEqual(f["answer_room"], "32768")
        self.assertFalse(f["vram_elastic"])
        self.assertEqual(f["ple_io"], "ram")
        self.assertEqual(f["conversation_cache_mib"], 4096)
        self.assertEqual(f["conversation_cache_disk_mib"], 16384)
        self.assertEqual(rec["claude_env"]["launch_cmd"], "claude --effort max")
        self.assertTrue(rec["claude_env"]["disable_workflows"])
        self.assertEqual(rec["claude_env"]["auto_compact_window"], 400000)

        hw48 = {"vram_total_mib": 49152, "ram_total_gib": 96.0, "is_windows": False, "gpu_name": "RTX PRO 6000"}
        rec48 = recommend_flags("claude_max_think", hw48, selected_model="Qwen4-35B-A3B-NVFP4.basalt")
        self.assertEqual(rec48["flags"]["max_context"], 1048576)
        self.assertEqual(rec48["claude_env"]["auto_compact_window"], 800000)

    def test_qwen4_v070_32gib_fitment_fix(self) -> None:
        size_32_02_gib = int(32.02 * (1024 ** 3))
        active = _estimate_active_vram_ram_gib("Qwen4-35B-A3B-NVFP4.basalt", 32.02)
        self.assertEqual(active, 19.6)

        hw_24g = {"vram_total_mib": 24576, "ram_total_gib": 64.0, "disk_free_gib": 200.0}
        fit = score_fitment("Qwen4-35B-A3B-NVFP4.basalt", size_32_02_gib, hw_24g)
        self.assertEqual(fit["status"], "vram")
        self.assertEqual(fit["active_gib"], 19.6)

    def test_featured_repos_expanded(self) -> None:
        ids = {r["id"] for r in FEATURED_REPOS}
        self.assertIn("jesdga/Qwen4-35B-A3B-Basalt", ids)
        self.assertIn("jesdga/Inkling-2-Mini-Basalt", ids)
        self.assertIn("jesdga/DeepSeek-V4.1-Flash-1017-Basalt", ids)

    def test_preflight_blackwell_vs_non_blackwell_and_drivers(self) -> None:
        self.assertEqual(parse_driver_version("580.42.01"), (580, 42))
        self.assertEqual(parse_driver_version("615.20"), (615, 20))

        hw_5090 = {
            "is_windows": True,
            "gpu_name": "NVIDIA GeForce RTX 5090",
            "compute_cap": "12.0",
            "is_blackwell": True,
            "nvidia_smi_ok": True,
            "last_gpu_poll_ts": 1.0,
            "vram_total_gib": 32.0,
            "driver_version": "580.88",
            "cuda_version": "13.0",
            "cuda_13_ok": True,
            "ram_total_gib": 64.0,
            "ram_free_gib": 40.0,
            "disk_free_gib": 200.0,
        }
        pf_ok = run_preflight(
            hw_5090,
            engine_dir="",
            models=[],
            cuda_runtime={"found": True, "cudart": "cudart64_13.dll", "cublas": "cublas64_13.dll"},
        )
        self.assertTrue(pf_ok["gpu"]["ok"])
        self.assertTrue(pf_ok["gpu"]["is_blackwell"])
        self.assertTrue(pf_ok["driver"]["ok"])
        self.assertTrue(pf_ok["cuda"]["ok"])
        self.assertTrue(pf_ok["needs_onboarding"])

        hw_4090 = dict(hw_5090, gpu_name="NVIDIA GeForce RTX 4090", compute_cap="8.9", is_blackwell=False)
        pf_4090 = run_preflight(hw_4090, engine_dir="", models=[], cuda_runtime={"found": True, "cudart": "cudart64_13.dll", "cublas": "cublas64_13.dll"})
        self.assertFalse(pf_4090["gpu"]["ok"])
        self.assertFalse(pf_4090["gpu"]["is_blackwell"])
        self.assertEqual(pf_4090["gpu"]["severity"], "error")
        self.assertIn("Blackwell", pf_4090["gpu"]["message"])

        hw_linux_615 = dict(hw_5090, is_windows=False, driver_version="615.71.08")
        pf_615 = run_preflight(hw_linux_615, engine_dir="", models=[], cuda_runtime={"found": True, "cudart": "libcudart.so.13", "cublas": "libcublas.so.13"})
        self.assertFalse(pf_615["driver"]["ok"])
        self.assertTrue(pf_615["driver"]["buggy_linux_615"])

        hw_linux_615_ok = dict(hw_5090, is_windows=False, driver_version="615.71.09")
        pf_615_ok = run_preflight(hw_linux_615_ok, engine_dir="", models=[], cuda_runtime={"found": True, "cudart": "libcudart.so.13", "cublas": "libcublas.so.13"})
        self.assertTrue(pf_615_ok["driver"]["ok"])
        self.assertFalse(pf_615_ok["driver"]["buggy_linux_615"])

    def test_bundled_ui_and_assets_present(self) -> None:
        ui = get_ui_dir()
        assets = get_assets_dir()
        for f in ("index.html", "styles.css", "app.js"):
            self.assertTrue((ui / f).is_file(), f"Missing UI file {f}")
        for f in ("kuroishi.svg", "kuroishi.ico"):
            self.assertTrue((assets / f).is_file(), f"Missing asset {f}")

    def test_auto_presets_zero_warnings_and_plain_explanations(self) -> None:
        tiers = [
            {"gpu_name": "RTX 5080", "vram_total_mib": 16384, "ram_total_gib": 32.0, "is_windows": True},
            {"gpu_name": "RTX 5090 Laptop", "vram_total_mib": 24463, "ram_total_gib": 64.0, "is_windows": True},
            {"gpu_name": "RTX PRO 6000", "vram_total_mib": 49152, "ram_total_gib": 96.0, "is_windows": False},
        ]
        for hw in tiers:
            recs = recommend_all(hw)
            for mode_id, rec in recs.items():
                self.assertTrue(len(rec["plain_explanations"]) >= 5, f"{mode_id} missing plain_explanations")
                val = evaluate_config_warnings(rec["flags"], hw, mode=mode_id)
                self.assertTrue(val["ok"])
                self.assertFalse(val["is_custom"], f"{mode_id} on {hw['gpu_name']} should not be custom")
                self.assertEqual(val["warnings"], [], f"{mode_id} on {hw['gpu_name']} unexpected warnings: {val['warnings']}")

    def test_manual_override_hardware_warnings(self) -> None:
        hw_24 = {"gpu_name": "RTX 5090 Laptop", "vram_total_mib": 24463, "ram_total_gib": 64.0, "is_windows": True}
        # 1M int8 on 24 GB VRAM should warn with nvfp4 quick-fix
        val_1m = evaluate_config_warnings(
            {"max_context": 1048576, "kv": "int8", "max_running": 1, "ple_io": "ram", "vram_reserve_mib": 2048},
            hw_24,
            mode="claude_max_think",
        )
        self.assertTrue(val_1m["is_custom"])
        self.assertTrue(any(w["field"] == "max_context" and w["fix_value"] == "nvfp4" for w in val_1m["warnings"]))

        # 1M nvfp4 solo on 24 GB VRAM should be clean (0 warnings!) while marking custom
        val_1m_nvfp4 = evaluate_config_warnings(
            {"max_context": 1048576, "kv": "nvfp4", "max_running": 1, "ple_io": "ram", "vram_reserve_mib": 2048, "conversation_cache_mib": 4096},
            hw_24,
            mode="claude_max_think",
        )
        self.assertTrue(val_1m_nvfp4["is_custom"])
        self.assertEqual(val_1m_nvfp4["warnings"], [])

        # nvfp4 + 2 slots + low reserve + resident_experts + ple ram + 8G cache should flag all relevant warnings
        val_risky = evaluate_config_warnings(
            {
                "max_context": 524288,
                "kv": "nvfp4",
                "max_running": 2,
                "ple_io": "ram",
                "conversation_cache_mib": 8192,
                "vram_reserve_mib": 512,
                "resident_experts": True,
            },
            hw_24,
            mode="claude_ultra",
        )
        fields = {w["field"] for w in val_risky["warnings"]}
        self.assertTrue({"kv", "max_running", "ple_io", "vram_reserve_mib", "resident_experts"}.issubset(fields))


if __name__ == "__main__":
    unittest.main()
