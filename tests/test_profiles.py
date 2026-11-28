import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reaperlib as core
import reaperprofiles as profiles


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / "source"
        self.dest = self.base / "dest"
        self.source.mkdir(); self.dest.mkdir()
        self.source.joinpath("ColorThemes").mkdir()
        self.source.joinpath("ColorThemes", "Theme.ReaperThemeZip").write_bytes(b"theme")
        self.source.joinpath("reaper.ini").write_text(
            "[reaper]\nautoxfade=133\nlinux_audio_mode=1\nalsa_indev=hw:UMC\n"
            f"lastthemefn5={self.source}/ColorThemes/Theme.ReaperThemeZip\n"
            "[alias_in_JackIn]\ninput1=Mic\n[other]\nkeep=yes\n")
        self.source.joinpath("reaper-kb.ini").write_text("KEY original\n")
        self.source.joinpath("reaper-midihw-linux.ini").write_text("[MIDI]\nin=one\n")
        self.dest.joinpath("reaper.ini").write_text(
            "[reaper]\nautoxfade=129\nlinux_audio_mode=3\nalsa_indev=other\n"
            "unrelated=keep\n[other]\nkeep=yes\n")
        self.dest.joinpath("reaper-kb.ini").write_text("KEY before\n")
        self.addCleanup(patch.stopall)
        patch.object(core, "reaper_running", return_value=False).start()
        patch.object(core, "host_label", return_value="othala").start()
        patch.object(core, "STATE_DIR", self.base / "state").start()

    def test_shared_keeps_audio_and_relocates_theme(self):
        path = profiles.save_profile("shared", self.base / "shared.json", root=self.source)
        plan = profiles.preview_profile(path, root=self.dest)
        self.assertIn("autoxfade", plan["settings"])
        self.assertNotIn("alsa_indev", plan["settings"])
        _, rollback = profiles.apply_profile(path, root=self.dest)
        text = self.dest.joinpath("reaper.ini").read_text()
        self.assertIn("autoxfade=133", text)
        self.assertIn("linux_audio_mode=3", text)
        self.assertIn("alsa_indev=other", text)
        self.assertIn("unrelated=keep", text)
        self.assertIn(str(self.dest / "ColorThemes/Theme.ReaperThemeZip"), text)
        self.assertEqual(self.dest.joinpath("reaper-kb.ini").read_text(), "KEY original\n")
        self.assertEqual(rollback.joinpath("reaper-kb.ini").read_text(), "KEY before\n")
        self.assertEqual(profiles.apply_profile(path, root=self.dest)[1], None)

    def test_machine_keeps_shared_settings_and_rejects_other_host(self):
        path = profiles.save_profile("machine", self.base / "machine.json", root=self.source)
        with patch.object(core, "host_label", return_value="niruxwork"):
            with self.assertRaisesRegex(ValueError, "another computer"):
                profiles.apply_profile(path, root=self.dest)
        profiles.apply_profile(path, root=self.dest)
        text = self.dest.joinpath("reaper.ini").read_text()
        self.assertIn("alsa_indev=hw:UMC", text)
        self.assertIn("linux_audio_mode=1", text)
        self.assertIn("autoxfade=129", text)
        self.assertIn("[alias_in_JackIn]\ninput1=Mic", text)
        self.assertTrue(self.dest.joinpath("reaper-midihw-linux.ini").is_file())

    def test_tampered_payload_and_unknown_settings_are_rejected(self):
        path = profiles.save_profile("shared", self.base / "shared.json", root=self.source)
        doc = json.loads(path.read_text())
        doc["files"]["reaper-kb.ini"]["sha256"] = "0" * 64
        path.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "checksum"):
            profiles.apply_profile(path, root=self.dest)
        self.assertIn("autoxfade=129", self.dest.joinpath("reaper.ini").read_text())
        doc["settings"]["linux_audio_mode"] = "1"
        path.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "setting"):
            profiles.read_profile(path)

    def test_no_overwrite_no_live_edits_and_symlink_rejected(self):
        path = profiles.save_profile("shared", self.base / "shared.json", root=self.source)
        with self.assertRaises(FileExistsError):
            profiles.save_profile("shared", path, root=self.source)
        with patch.object(core, "reaper_running", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "Close REAPER"):
                profiles.apply_profile(path, root=self.dest)
        self.dest.joinpath("reaper-kb.ini").unlink()
        self.dest.joinpath("reaper-kb.ini").symlink_to(self.source / "reaper-kb.ini")
        with self.assertRaisesRegex(ValueError, "symlink"):
            profiles.apply_profile(path, root=self.dest)

    def test_failed_apply_rolls_back_prior_files(self):
        path = profiles.save_profile("shared", self.base / "shared.json", root=self.source)
        old_ini = self.dest.joinpath("reaper.ini").read_bytes()
        old_keys = self.dest.joinpath("reaper-kb.ini").read_bytes()
        original = os.replace
        calls = 0
        def fail_second(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated disk failure")
            return original(*args)
        with patch.object(profiles.os, "replace", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "simulated"):
                profiles.apply_profile(path, root=self.dest)
        self.assertEqual(self.dest.joinpath("reaper.ini").read_bytes(), old_ini)
        self.assertEqual(self.dest.joinpath("reaper-kb.ini").read_bytes(), old_keys)
        self.assertFalse(self.dest.joinpath("ColorThemes/Theme.ReaperThemeZip").exists())

    def test_wrapper_not_mistaken_for_install_directory(self):
        wrapper = self.base / "bin" / "reaper"
        wrapper.parent.mkdir()
        wrapper.write_text("#!/bin/sh\n# reaper-suite launcher\n")
        install = self.base / "install"
        install.mkdir()
        install.joinpath("reaper").write_text("binary")
        with patch.object(core, "have", return_value=str(wrapper)), \
             patch.object(core, "reaper_install_candidates", return_value=[install]):
            self.assertEqual(core.find_reaper_install(), install)

    def test_incomplete_self_update_does_not_replace_installed_files(self):
        path = Path(__file__).resolve().parents[1] / "scripts" / "reaper-suite.py"
        spec = importlib.util.spec_from_file_location("suite_under_test", path)
        suite = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(suite)
        installed = self.base / "installed"
        installed.mkdir()
        current = installed / "reaper-suite.py"
        current.write_bytes(b"old installed code")
        with patch.object(suite, "__file__", str(current)), \
             patch.object(suite, "SELF_FILES", ("scripts/reaper-suite.py", "scripts/missing.py")), \
             patch.object(core, "github_headers", return_value={}), \
             patch.object(core, "http_get", side_effect=[b"a" * 100, core.NetworkError("offline")]):
            self.assertEqual(suite.action_self_update(), 1)
        self.assertEqual(current.read_bytes(), b"old installed code")


if __name__ == "__main__":
    unittest.main()
