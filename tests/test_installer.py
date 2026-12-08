"""Cross-platform installer asset selection, ZipSlip/TarSlip guards, and semver tests."""

from __future__ import annotations

import io
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kuroishi.installer import (
    extract_archive_safely,
    is_newer_version,
    resolve_update_target,
    select_release_asset,
)


class TestInstaller(unittest.TestCase):
    def test_platform_asset_selection(self) -> None:
        assets = [
            {"name": "basalt-v0.7.0-windows-x64.zip", "size": 100},
            {"name": "basalt-v0.7.0-linux-x64.tar.gz", "size": 100},
            {"name": "basalt-v0.7.0-linux-arm64.tar.gz", "size": 100},
        ]
        win = select_release_asset(assets, platform_sys="Windows", machine="AMD64")
        self.assertEqual(win["name"], "basalt-v0.7.0-windows-x64.zip")

        lin64 = select_release_asset(assets, platform_sys="Linux", machine="x86_64")
        self.assertEqual(lin64["name"], "basalt-v0.7.0-linux-x64.tar.gz")

        arm64 = select_release_asset(assets, platform_sys="Linux", machine="aarch64")
        self.assertEqual(arm64["name"], "basalt-v0.7.0-linux-arm64.tar.gz")

    def test_semver_comparison(self) -> None:
        self.assertTrue(is_newer_version("v0.7.1", "v0.7.0"))
        self.assertTrue(is_newer_version("v1.0.0", "v0.7.9"))
        self.assertTrue(is_newer_version("v0.7.0", "v0.7.0-rc1"))
        self.assertFalse(is_newer_version("v0.7.0", "v0.7.0"))
        self.assertFalse(is_newer_version("v0.6.9", "v0.7.0"))

    def test_zip_safe_extract_and_zipslip_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            good_zip = base / "good.zip"
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("basalt/bin/basalt.exe", b"stub")
            out_ok = base / "out_ok"
            out_ok.mkdir()
            extract_archive_safely(good_zip, out_ok)
            self.assertTrue((out_ok / "basalt" / "bin" / "basalt.exe").is_file())

            bad_zip = base / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", b"pwned")
            out_bad = base / "out_bad"
            out_bad.mkdir()
            with self.assertRaises(ValueError):
                extract_archive_safely(bad_zip, out_bad)

    def test_tar_safe_extract_and_tarslip_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            good_tar = base / "good.tar.gz"
            with tarfile.open(good_tar, "w:gz") as tf:
                info = tarfile.TarInfo("basalt/bin/basalt")
                payload = b"#!/bin/sh\necho v0.7.0\n"
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
            out_ok = base / "out_ok"
            out_ok.mkdir()
            extract_archive_safely(good_tar, out_ok)
            self.assertTrue((out_ok / "basalt" / "bin" / "basalt").is_file())

            bad_tar = base / "bad_rel.tar.gz"
            with tarfile.open(bad_tar, "w:gz") as tf:
                info = tarfile.TarInfo("../escape.txt")
                info.size = 4
                tf.addfile(info, io.BytesIO(b"nope"))
            out_bad = base / "out_bad"
            out_bad.mkdir()
            with self.assertRaises(ValueError):
                extract_archive_safely(bad_tar, out_bad)

            sym_tar = base / "bad_sym.tar.gz"
            with tarfile.open(sym_tar, "w:gz") as tf:
                info = tarfile.TarInfo("basalt/escape_link")
                info.type = tarfile.SYMTYPE
                info.linkname = "../../../etc/passwd"
                tf.addfile(info)
            out_sym = base / "out_sym"
            out_sym.mkdir()
            with self.assertRaises(ValueError):
                extract_archive_safely(sym_tar, out_sym)

    def test_git_checkout_redirect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "basalt_git"
            (repo / ".git").mkdir(parents=True)
            (repo / "bin").mkdir(parents=True)
            exe_name = "basalt.exe" if sys.platform.startswith("win") else "basalt"
            (repo / "bin" / exe_name).write_bytes(b"stub")
            dest, old_models, redirected = resolve_update_target(repo)
            self.assertTrue(redirected)
            self.assertNotEqual(dest, repo.resolve())
            self.assertEqual(old_models, repo.resolve() / "models")


if __name__ == "__main__":
    unittest.main()
