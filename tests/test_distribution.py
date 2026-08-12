from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ("local-grok", "local-deepseek", "local-gemini", "local-opus", "model-roundtable")


class DistributionTests(unittest.TestCase):
    def test_marketplace_and_manifests_are_consistent(self) -> None:
        marketplace = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        entries = marketplace["plugins"]
        self.assertEqual([entry["name"] for entry in entries], list(PLUGINS))
        for entry in entries:
            name = entry["name"]
            manifest = json.loads((ROOT / "plugins" / name / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["name"], name)
            self.assertEqual(entry["source"]["path"], f"./plugins/{name}")
            self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")

    def test_no_personal_paths_or_secret_files(self) -> None:
        personal_user_marker = "".join(chr(value) for value in (25343, 38081, 21152, 20912))
        forbidden = (
            personal_user_marker,
            "C:" + "/Users/",
            "C:" + "\\Users\\",
            "D:" + "/doc/",
            "D:" + "\\doc\\",
        )
        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or path.suffix in {".pyc"}:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for marker in forbidden:
                self.assertNotIn(marker, text, str(path))
            self.assertFalse(path.name.startswith(".env"), str(path))

    def test_install_verify_uninstall_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="codex-router-home-") as temporary:
            command = [sys.executable, str(ROOT / "scripts/manage.py")]
            options = {"text": True, "encoding": "utf-8", "errors": "replace", "capture_output": True}
            install = subprocess.run(command + ["install", "--codex-home", temporary, "--json"], **options)
            self.assertEqual(install.returncode, 0, (install.stdout or "") + (install.stderr or ""))
            verify = subprocess.run(command + ["verify", "--codex-home", temporary, "--json"], **options)
            self.assertEqual(verify.returncode, 0, (verify.stdout or "") + (verify.stderr or ""))
            uninstall = subprocess.run(command + ["uninstall", "--codex-home", temporary, "--json"], **options)
            self.assertEqual(uninstall.returncode, 0, (uninstall.stdout or "") + (uninstall.stderr or ""))


if __name__ == "__main__":
    unittest.main()
