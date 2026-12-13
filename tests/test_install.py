"""End-to-end installer, uninstaller, configuration preservation, and Model.js safety tests."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestInstallAndUiSafety(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.fake_home = Path(self.td.name) / "home"
        self.fake_home.mkdir(parents=True, exist_ok=True)
        self.omarchy_cfg = self.fake_home / ".config" / "omarchy"
        self.omarchy_cfg.mkdir(parents=True, exist_ok=True)
        self.shell_json = self.omarchy_cfg / "shell.json"
        self.initial_shell = {
            "version": 1,
            "bar": {
                "position": "top",
                "layout": {
                    "left": [{"id": "omarchy.menu"}, {"id": "omarchy.workspaces"}],
                    "center": [{"id": "omarchy.clock"}],
                    "right": [
                        {"id": "omarchy.tray"},
                        {"id": "omarchy.network"},
                        {"id": "omarchy.monitor"},
                        {"id": "omarchy.power"},
                    ],
                },
            },
            "plugins": [],
        }
        self.shell_json.write_text(json.dumps(self.initial_shell, indent=2) + "\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.td.cleanup()

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["HOME"] = str(self.fake_home)
        env["XDG_CONFIG_HOME"] = str(self.fake_home / ".config")
        env["XDG_STATE_HOME"] = str(self.fake_home / ".local" / "state")
        env["XDG_CACHE_HOME"] = str(self.fake_home / ".cache")
        env["XDG_DATA_HOME"] = str(self.fake_home / ".local" / "share")
        env["OMARCHY_GPU_MANAGER_OFFLINE"] = "1"
        return env

    def test_install_idempotent_preserves_widgets_and_uninstalls_cleanly(self) -> None:
        env = self._env()
        # Run install.sh (avoid touching real running bar by using --mode omarchy with isolated HOME)
        # Note: if `omarchy bar put` reads $HOME/.config/omarchy/shell.json, it works on fake_home!
        res1 = subprocess.run(
            ["bash", str(REPO_ROOT / "install.sh"), "--mode", "omarchy"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res1.returncode, 0, msg=res1.stderr + res1.stdout)

        plugin_dir = self.fake_home / ".config" / "omarchy" / "plugins" / "mohanx13.gpu-manager"
        cli_path = self.fake_home / ".local" / "bin" / "omarchy-gpu-manager"
        self.assertTrue((plugin_dir / "manifest.json").is_file())
        self.assertTrue((plugin_dir / "Panel.qml").is_file())
        self.assertTrue(cli_path.is_file())

        # Verify ZERO symlinks inside plugin_dir
        symlinks = [p for p in plugin_dir.rglob("*") if p.is_symlink()]
        self.assertEqual(symlinks, [])

        # Verify backup and baseline recorded
        backups = list((self.fake_home / ".local" / "state" / "omarchy-gpu-manager" / "backups").glob("*/shell.json"))
        self.assertGreaterEqual(len(backups), 1)
        baseline = self.fake_home / ".local" / "state" / "omarchy-gpu-manager" / "install-baseline.json"
        self.assertTrue(baseline.is_file())

        # Verify shell.json preserves ALL existing widgets and adds ours once
        after1 = json.loads(self.shell_json.read_text(encoding="utf-8"))
        right_ids = [w["id"] for w in after1["bar"]["layout"]["right"]]
        self.assertIn("mohanx13.gpu-manager", right_ids)
        for existing in ("omarchy.tray", "omarchy.network", "omarchy.monitor", "omarchy.power"):
            self.assertIn(existing, right_ids)
        self.assertEqual(right_ids.count("mohanx13.gpu-manager"), 1)

        # Idempotency: run install.sh a second time
        res2 = subprocess.run(
            ["bash", str(REPO_ROOT / "install.sh"), "--mode", "omarchy"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res2.returncode, 0, msg=res2.stderr + res2.stdout)
        after2 = json.loads(self.shell_json.read_text(encoding="utf-8"))
        right_ids2 = [w["id"] for w in after2["bar"]["layout"]["right"]]
        self.assertEqual(right_ids2.count("mohanx13.gpu-manager"), 1)

        # Verify installed CLI works
        cli_res = subprocess.run(
            [str(cli_path), "--version"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(cli_res.returncode, 0)
        self.assertIn("0.1.0", cli_res.stdout)

        # Uninstall cleanly
        unres = subprocess.run(
            ["bash", str(REPO_ROOT / "uninstall.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(unres.returncode, 0, msg=unres.stderr + unres.stdout)
        self.assertFalse(plugin_dir.exists())
        self.assertFalse(cli_path.exists())

        after_un = json.loads(self.shell_json.read_text(encoding="utf-8"))
        right_ids_un = [w["id"] for w in after_un["bar"]["layout"]["right"]]
        self.assertNotIn("mohanx13.gpu-manager", right_ids_un)
        for existing in ("omarchy.tray", "omarchy.network", "omarchy.monitor", "omarchy.power"):
            self.assertIn(existing, right_ids_un)

    def test_qml_plain_text_and_markup_safety(self) -> None:
        # Ensure Panel.qml never uses bare Text {} without textFormat: Text.PlainText
        panel_src = (REPO_ROOT / "Panel.qml").read_text(encoding="utf-8")
        self.assertIn("component PlainText: Text {", panel_src)
        self.assertIn("textFormat: Text.PlainText", panel_src)
        # Ensure Model.js neutralizes HTML/img tags if node is available
        if shutil.which("node"):
            model_js = (REPO_ROOT / "Model.js").read_text(encoding="utf-8").replace(".pragma library", "")
            check_js = (
                model_js
                + "\nconst out = sanitizePlain('<img src=\"https://example.invalid/tracker\"><b>GPU</b>');\n"
                + "if (out.includes('<') || out.includes('>')) { process.exit(1); }\n"
                + "const tip = buildTooltip({dgpu:{name:'<img src=x>RTX',runtime_label:'Active'},igpu:{name:'AMD'},hardware_mode:{mode:'Hybrid'},power:{}}, 'hint');\n"
                + "if (tip.includes('<img')) { process.exit(2); }\n"
            )
            r = subprocess.run(["node", "-e", check_js], capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, msg=r.stderr)

    def test_security_and_release_metadata_invariants(self) -> None:
        # Ensure manifest version matches Python package version
        manifest = json.loads((REPO_ROOT / "manifest.json").read_text(encoding="utf-8"))
        import sys
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        import gpu_manager

        self.assertEqual(manifest["version"], gpu_manager.__version__)
        self.assertEqual(manifest["id"], gpu_manager.PLUGIN_ID)

        # Ensure zero shell=True invocations anywhere in backend Python code
        for py_file in (REPO_ROOT / "gpu_manager").glob("*.py"):
            src = py_file.read_text(encoding="utf-8")
            self.assertNotIn("shell=True", src, msg=f"Forbidden shell=True in {py_file.name}")


if __name__ == "__main__":
    unittest.main()
