"""ClaudeMonitor safety/formatting and engine CLI builder tests."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kuroishi.claude_monitor import ClaudeMonitor, _build_step_summary, _clean_session_title
from kuroishi.engine import build_command


class TestMonitorAndEngine(unittest.TestCase):
    def test_image_id_allowlist_blocks_traversal(self) -> None:
        mon = ClaudeMonitor()
        self.assertIsNone(mon.get_image("../../windows/win.ini"))
        self.assertIsNone(mon.get_image("not-a-hex-id"))
        self.assertIsNone(mon.get_image("0123456789abcdef"))

    def test_clean_session_title_strips_xml_tags(self) -> None:
        title = _clean_session_title("<command-message>fix-bug</command-message> Fix parser crash")
        self.assertNotIn("<command-message>", title)
        self.assertIn("Fix parser crash", title)

    def test_no_double_verb_step_summary(self) -> None:
        line = _build_step_summary([{"name": "Bash", "summary": "Read config files", "target": "ls"}])
        self.assertFalse(line.lower().startswith("ran read "))

    def test_build_command_no_duplicate_flags(self) -> None:
        cfg = {
            "engine_dir": "/tmp/basalt",
            "model": "Qwen4-35B-A3B-NVFP4.basalt",
            "alias": "qwen4-35b-a3b",
            "port": 8080,
            "kv": "int8",
            "max_context": 262144,
            "max_running": 2,
            "answer_room": "16384",
            "vision": "dynamic",
            "vram_reserve_mib": 2048,
            "vram_elastic": False,
            "fit_max_tokens": True,
            "ple_io": "direct",
            "conversation_cache_mib": 8192,
            "conversation_cache_slots": 12,
            "conversation_cache_disk_mib": 16384,
            "extra_args": "--fit-max-tokens --ple-io ram",
        }
        cmd = build_command(cfg)
        self.assertEqual(cmd.count("--fit-max-tokens"), 1)
        self.assertEqual(cmd.count("--ple-io"), 1)
        self.assertIn("--conversation-cache-mib", cmd)
        self.assertIn("--conversation-cache-disk-mib", cmd)


if __name__ == "__main__":
    unittest.main()
