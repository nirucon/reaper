"""NIRUVAULT in REAPER (reapervault.py), against temporary trees only:
the REAPER resource directory, the state, HOME and PATH are temporary."""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import reaperlib as core  # noqa: E402
import reapervault as vault  # noqa: E402

OWNER_STARTUP = "-- the owner's own start code\nreaper.ShowConsoleMsg('hi')\n"


class Vault(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rs-vault-"))
        self.res = self.tmp / "REAPER"
        (self.res / "Scripts").mkdir(parents=True)
        (self.res / "reaper.ini").write_text("[REAPER]\nx=1\n")
        (self.res / "Scripts" / "__startup.lua").write_text(OWNER_STARTUP)
        self.state = self.tmp / "state"
        self.home = self.tmp / "home"
        self.bin = self.tmp / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        self.env = {"REAPER_SUITE_RESOURCE_DIRS": str(self.res), "HOME": str(self.home),
                    "REAPER_SUITE_REAPER_RUNNING": "1", "PATH": str(self.bin) + os.pathsep + "/usr/bin:/bin"}
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ, self.env))
        self.stack.enter_context(patch.object(core, "STATE_DIR", self.state))

    def tearDown(self):
        self.stack.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def startup(self):
        p = self.res / "Scripts" / "__startup.lua"
        return p.read_text() if p.exists() else ""

    def script(self):
        return self.res / "Scripts" / "NIRUX" / vault.MODULE

    def fake_niruvault(self):
        p = self.bin / "niruvault"
        p.write_text("#!/bin/sh\nexit 0\n")
        p.chmod(0o755)

    def test_auto_needs_niruvault(self):
        r = vault.run("auto")
        self.assertEqual(r.code, 0)
        self.assertEqual(r.done, [])
        self.assertIn("niruvault is not installed", r.skipped[0])
        self.assertEqual(self.startup(), OWNER_STARTUP)
        self.assertFalse(self.script().exists())

    def test_auto_installs_with_niruvault_while_reaper_runs(self):
        self.fake_niruvault()
        r = vault.run("auto")
        self.assertEqual(r.code, 0, r)
        self.assertEqual(self.script().read_text(), (ROOT / "scripts" / "lua" / vault.MODULE).read_text())
        text = self.startup()
        self.assertTrue(text.startswith(OWNER_STARTUP), "the owner's code stays first")
        self.assertEqual(text.count(vault.STARTUP_BEGIN), 1)
        self.assertEqual(vault.run("auto").done, [], "a second run changes nothing")
        self.assertEqual(self.startup().count(vault.STARTUP_BEGIN), 1)

    def test_off_stays_off_for_auto_and_apply_brings_it_back(self):
        self.fake_niruvault()
        vault.run("apply")
        r = vault.run("off")
        self.assertEqual(self.startup(), OWNER_STARTUP, "exactly the block removed")
        self.assertFalse(self.script().exists())
        self.assertTrue(r.done)
        self.assertEqual(vault.run("auto").done, [])
        self.assertFalse(self.script().exists())
        vault.run("apply")
        self.assertTrue(self.script().exists())

    def test_remove_is_not_off(self):
        self.fake_niruvault()
        vault.run("apply")
        vault.run("remove")
        self.assertEqual(self.startup(), OWNER_STARTUP)
        vault.run("auto")
        self.assertTrue(self.script().exists(), "a reinstall brings it back")

    def test_an_installed_script_is_kept_current_without_niruvault(self):
        vault.run("apply")
        self.script().write_text("-- old\n")
        vault.run("auto")
        self.assertEqual(self.script().read_text(), (ROOT / "scripts" / "lua" / vault.MODULE).read_text())

    def test_startup_alone_is_removed_whole(self):
        (self.res / "Scripts" / "__startup.lua").unlink()
        vault.run("apply")
        vault.run("off")
        self.assertFalse((self.res / "Scripts" / "__startup.lua").exists())

    def test_cli_status_json_and_self_update(self):
        self.fake_niruvault()
        env = dict(os.environ, REAPER_SUITE_STATE=str(self.state))
        cli = [sys.executable, str(ROOT / "scripts" / "reaper-suite.py")]
        out = subprocess.run(cli + ["--vault", "apply", "--json"], env=env, capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(json.loads(out.stdout)["ok"])
        out = subprocess.run(cli + ["--vault", "status", "--json"], env=env, capture_output=True, text=True,
                             timeout=60)
        st = json.loads(out.stdout)
        self.assertEqual(st["niruvault"], str(self.bin / "niruvault"))
        self.assertTrue(st["dirs"][0]["on"] and st["dirs"][0]["current"])
        src = (ROOT / "scripts" / "reaper-suite.py").read_text()
        self.assertIn('"scripts/reapervault.py"', src)
        self.assertIn('"scripts/lua/nirux_vault.lua"', src)
        self.assertIn("reapervault", (ROOT / "install.sh").read_text())


if __name__ == "__main__":
    unittest.main()
