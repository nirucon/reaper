"""Studio defaults and NIRUX Auto Color installation, against temporary trees.

Nothing here reads or writes a real REAPER configuration: every resource
directory is a temporary one (REAPER_SUITE_RESOURCE_DIRS), the state lives in
a temporary directory and "is REAPER running" is faked.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reaperlib as core  # noqa: E402
import reaperstudio as studio  # noqa: E402

# A reaper.ini as REAPER 7.86 writes it after some use (REAPER only writes
# keys that differ from its defaults).
REAPER_INI = """[.swell]
ui_scale=1.0 // scales the sizes in libSwell.colortheme

[REAPER]
afxcfg_sz=0
autosavedir=
lastthemefn5=/x/ColorThemes/Niru Noir.ReaperThemeZip
loopnewitems=46
reccfg=65766177100001C4
reccfg_sz=7
saveopts=12964
saveundostatesproj=513
vstpath=

[Recent]
recent01=/home/x/song.RPP
"""

SWS_INI = """[SWS]
AutoColorCount=3
AutoColorEnable=1
AutoColorMarkerEnable=1
AutoColorRegionEnable=1
AutoIconEnable=0
AutoColor 1="D:" 12345 0
AutoColor 2="(markers)" 222 0
AutoColor 3="(regions)" 333 0
"""


def load_cli():
    spec = importlib.util.spec_from_file_location(
        "reaper_suite_cli", Path(__file__).resolve().parents[1] / "scripts" / "reaper-suite.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rs-studio-"))
        self.res = self.tmp / "REAPER"
        self.res.mkdir()
        (self.res / "reaper.ini").write_text(REAPER_INI)
        self.state = self.tmp / "state"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ, {"REAPER_SUITE_RESOURCE_DIRS": str(self.res)}))
        self.stack.enter_context(patch.object(core, "STATE_DIR", self.state))
        self.running = False
        self.stack.enter_context(patch.object(studio, "reaper_running", lambda: self.running))

    def tearDown(self):
        self.stack.close()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ini(self):
        return (self.res / "reaper.ini").read_text()


class IniEdit(unittest.TestCase):
    def test_get_and_set_keep_everything_else(self):
        text = REAPER_INI
        self.assertEqual(studio.ini_get(text, "REAPER", "loopnewitems"), "46")
        self.assertIsNone(studio.ini_get(text, "REAPER", "recent01"))
        out = studio.ini_set(text, "REAPER", "loopnewitems", "40")
        self.assertEqual(out, text.replace("loopnewitems=46", "loopnewitems=40"))
        out = studio.ini_set(text, "REAPER", "autosaveint", "5")
        self.assertIn("vstpath=\nautosaveint=5\n\n[Recent]", out)
        self.assertEqual(out.replace("autosaveint=5\n", ""), text)

    def test_missing_section_and_crlf(self):
        out = studio.ini_set("[A]\r\nx=1", "SWS", "AutoColorEnable", "0")
        self.assertEqual(out, "[A]\r\nx=1\r\n[SWS]\r\nAutoColorEnable=0\r\n")
        out = studio.ini_set("[SWS]\r\nAutoColorEnable=1\r\n", "SWS", "AutoColorEnable", "0")
        self.assertEqual(out, "[SWS]\r\nAutoColorEnable=0\r\n")

    def test_same_key_in_another_section_is_left(self):
        text = "[X]\nsaveopts=1\n[REAPER]\nsaveopts=2\n"
        self.assertEqual(studio.ini_set(text, "REAPER", "saveopts", "3"), "[X]\nsaveopts=1\n[REAPER]\nsaveopts=3\n")


class Settings(unittest.TestCase):
    def changes(self, text, applied=None):
        return {s.key: (old, new) for s, old, new in studio.pending_settings(text, applied)}

    def test_bits_are_preserved(self):
        ch = self.changes(REAPER_INI)
        # 46 = 32|8|4|2: MIDI (2) and imported (4) off, the rest kept.
        self.assertEqual(ch["loopnewitems"], ("46", "40"))
        # 12964 | 1|4|16 = 12985; the other bits stay.
        self.assertEqual(ch["saveopts"], ("12964", str(12964 | 21)))
        self.assertEqual(ch["saveundostatesproj"], ("513", "1"))
        self.assertEqual(ch["autosaveint"], (None, "5"))
        self.assertEqual(ch["reccfg"], ("65766177100001C4", studio.WAV24_RECCFG))
        self.assertNotIn("projdefrecpath", ch)  # absent means Media already

    def test_absent_keys_use_reaper_defaults(self):
        ch = self.changes("[REAPER]\n")
        self.assertEqual(ch["loopnewitems"], (None, "8"))         # 14 & ~6
        self.assertEqual(ch["saveopts"], (None, str(12977 | 4)))  # timestamped already on
        self.assertNotIn("saveundostatesproj", ch)
        self.assertNotIn("reccfg", ch)                            # WAV 24 is REAPER's default
        self.assertEqual(set(ch), {"loopnewitems", "saveopts", "autosaveint"})

    def test_values(self):
        ch = self.changes("[REAPER]\nprojdefrecpath=Audio\nautosaveint=5\nreccfg=65766177180101CD\n")
        self.assertEqual(ch["projdefrecpath"], ("Audio", "Media"))
        self.assertNotIn("autosaveint", ch)
        self.assertNotIn("reccfg", ch)  # already WAV 24-bit, its options stay

    def test_non_wav_format_becomes_wav24(self):
        ch = self.changes("[REAPER]\nreccfg=63616c66100000\nreccfg_sz=9\n")
        self.assertEqual(ch["reccfg"][1], studio.WAV24_RECCFG)
        out = studio.apply_settings("[REAPER]\nreccfg=63616c66100000\nreccfg_sz=9\n",
                                    studio.pending_settings("[REAPER]\nreccfg=63616c66100000\nreccfg_sz=9\n", None))
        self.assertIn("reccfg=65766177180001CC\nreccfg_sz=7\n", out)

    def test_wav24_checksum(self):
        data = bytes.fromhex(studio.WAV24_RECCFG[:-2])
        self.assertEqual(sum(data) & 0xFF, int(studio.WAV24_RECCFG[-2:], 16))

    def test_nothing_after_the_version(self):
        self.assertEqual(self.changes(REAPER_INI, applied=studio.DEFAULTS_VERSION), {})


class Sws(unittest.TestCase):
    def test_only_track_switch_changes(self):
        self.assertTrue(studio.sws_track_autocolor(SWS_INI))
        out = studio.sws_disable_track_autocolor(SWS_INI)
        self.assertEqual(out, SWS_INI.replace("AutoColorEnable=1", "AutoColorEnable=0"))
        self.assertIn("AutoColorMarkerEnable=1", out)
        self.assertIn("AutoColorRegionEnable=1", out)
        self.assertFalse(studio.sws_track_autocolor(out))
        self.assertIsNone(studio.sws_track_autocolor("[SWS]\n"))


class Startup(unittest.TestCase):
    def test_idempotent_and_keeps_user_code(self):
        user = "-- my startup\nreaper.ShowConsoleMsg('hi')\n"
        once = studio.ensure_startup_block(user)
        self.assertTrue(once.startswith(user))
        self.assertEqual(once.count(studio.STARTUP_BEGIN), 1)
        self.assertEqual(studio.ensure_startup_block(once), once)
        self.assertEqual(studio.remove_startup_block(once), user)

    def test_empty_and_no_trailing_newline(self):
        self.assertEqual(studio.ensure_startup_block(""), studio.STARTUP_BLOCK)
        self.assertEqual(studio.remove_startup_block(studio.STARTUP_BLOCK), "")
        out = studio.ensure_startup_block("x = 1")
        self.assertTrue(out.startswith("x = 1\n\n" + studio.STARTUP_BEGIN))
        self.assertEqual(studio.remove_startup_block(out), "x = 1\n")

    def test_outdated_block_is_replaced_in_place(self):
        old = f"a()\n\n{studio.STARTUP_BEGIN}\nold stuff\n{studio.STARTUP_END}\nb()\n"
        out = studio.ensure_startup_block(old)
        self.assertEqual(out, f"a()\n\n{studio.STARTUP_BLOCK}b()\n")
        self.assertNotIn("old stuff", out)

    def test_block_goes_before_a_final_return(self):
        out = studio.ensure_startup_block("local x = 1\nreturn x\n")
        self.assertLess(out.index(studio.STARTUP_BEGIN), out.index("return x"))


class AutoColorInstall(Base):
    def test_install_refresh_remove(self):
        done = studio.install_autocolor(self.res)
        nirux = self.res / "Scripts" / "NIRUX"
        for name in studio.SCRIPT_FILES:
            self.assertTrue((nirux / name).is_file(), name)
        rules = nirux / studio.RULES_NAME
        self.assertIn("D = #C49A3C", rules.read_text())
        self.assertTrue(any("__startup" in d for d in done))
        self.assertEqual(studio.install_autocolor(self.res), [])  # idempotent

        # The user's rules survive updates.
        rules.write_text("D = #000000 Mine\n")
        (nirux / "nirux_autocolor.lua").write_text("-- old version\n")
        done = studio.install_autocolor(self.res, refresh_only=True)
        self.assertEqual(done, ["script nirux_autocolor.lua"])
        self.assertEqual(rules.read_text(), "D = #000000 Mine\n")

        # Removal: scripts and block go, edited rules and user code stay.
        startup = self.res / "Scripts" / "__startup.lua"
        startup.write_text("-- mine\n" + startup.read_text())
        kb = self.res / "reaper-kb.ini"
        kb.write_text('KEY 1 65 40001 0\nSCR 4 0 RS1 "Custom: NIRUX - Auto Color (toggle).lua" '
                      '"NIRUX/NIRUX - Auto Color (toggle).lua"\nSCR 4 0 RS2 "Custom: x.lua" "x.lua"\n')
        studio.remove_autocolor(self.res, running=False)
        self.assertFalse((nirux / "nirux_autocolor.lua").exists())
        self.assertTrue(rules.exists())
        self.assertEqual(startup.read_text(), "-- mine\n")
        self.assertEqual(kb.read_text(), 'KEY 1 65 40001 0\nSCR 4 0 RS2 "Custom: x.lua" "x.lua"\n')

    def test_refresh_does_not_install(self):
        self.assertEqual(studio.install_autocolor(self.res, refresh_only=True), [])
        self.assertFalse((self.res / "Scripts").exists())

    def test_unedited_rules_are_removed(self):
        studio.install_autocolor(self.res)
        studio.remove_autocolor(self.res, running=False)
        self.assertFalse((self.res / "Scripts" / "NIRUX").exists())
        self.assertFalse((self.res / "Scripts" / "__startup.lua").exists())

    def test_default_rules_match_the_lua_defaults(self):
        text = studio.default_rules_text()
        for line in ("D = #C49A3C  Drums", "F, FX = "):
            self.assertIn(line, text)


class Once(Base):
    def test_applied_once_and_never_again(self):
        (self.res / studio.SWS_AUTOCOLOR_FILE).write_text(SWS_INI)
        res = studio.apply_defaults()
        self.assertEqual(res.code, 0, res.failed)
        ini = self.ini()
        self.assertIn("loopnewitems=40\n", ini)
        self.assertIn("autosaveint=5\n", ini)
        self.assertIn("lastthemefn5=/x/ColorThemes/Niru Noir.ReaperThemeZip\n", ini)
        self.assertIn("recent01=/home/x/song.RPP", ini)
        self.assertTrue((self.res / "reaper.ini.reaper-suite-defaults-v1.bak").read_text() == REAPER_INI)
        self.assertIn("AutoColorEnable=0", (self.res / studio.SWS_AUTOCOLOR_FILE).read_text())
        state = json.loads((self.state / studio.STATE_FILE).read_text())
        self.assertEqual(state["dirs"][str(self.res.resolve())]["defaults_version"], 1)

        # The user turns MIDI looping back on and SWS track colouring too:
        # a later run of the same version leaves both alone.
        (self.res / "reaper.ini").write_text(ini.replace("loopnewitems=40", "loopnewitems=42"))
        (self.res / studio.SWS_AUTOCOLOR_FILE).write_text(SWS_INI)
        res = studio.apply_defaults()
        self.assertEqual(res.code, 0)
        self.assertEqual(res.done, [])
        self.assertIn("loopnewitems=42", self.ini())
        self.assertIn("AutoColorEnable=1", (self.res / studio.SWS_AUTOCOLOR_FILE).read_text())

    def test_new_version_applies_only_its_new_keys(self):
        studio.apply_defaults()
        (self.res / "reaper.ini").write_text(self.ini().replace("autosaveint=5", "autosaveint=30"))
        extra = studio.Setting("autosaveint", 2, "test", kind="value", value="7")
        newer = studio.Setting("projdefrecpath", 2, "test2", kind="value", value="Rec", absent="Media")
        with patch.object(studio, "DEFAULTS_VERSION", 2), \
                patch.object(studio, "SETTINGS", studio.SETTINGS + (newer,)):
            res = studio.apply_defaults()
        self.assertEqual(res.code, 0)
        self.assertIn("autosaveint=30", self.ini())   # v1 key not re-applied
        self.assertIn("projdefrecpath=Rec", self.ini())
        self.assertTrue((self.res / "reaper.ini.reaper-suite-defaults-v2.bak").exists())
        del extra

    def test_running_reaper_writes_nothing(self):
        self.running = True
        res = studio.apply_defaults()
        self.assertEqual(res.code, studio.EXIT_REAPER_RUNNING)
        self.assertEqual(self.ini(), REAPER_INI)
        self.assertFalse((self.res / "Scripts").exists())
        self.assertFalse((self.state / studio.STATE_FILE).exists())

    def test_no_config(self):
        (self.res / "reaper.ini").unlink()
        self.assertEqual(studio.resource_dirs(), [])
        self.assertEqual(studio.apply_defaults().code, studio.EXIT_NO_CONFIG)

    def test_status(self):
        st = studio.status("x")
        self.assertTrue(st["pending"])
        self.assertIsNone(st["applied"])
        self.assertIn("loopnewitems", st["dirs"][0]["pending"])
        studio.apply_defaults()
        st = studio.status("x")
        self.assertFalse(st["pending"])
        self.assertEqual(st["applied"], 1)
        self.assertTrue(st["dirs"][0]["autocolor_installed"])
        self.assertTrue(st["dirs"][0]["autocolor_startup"])

    def test_two_resource_dirs(self):
        other = self.tmp / "portable"
        other.mkdir()
        (other / "reaper.ini").write_text("[REAPER]\n")
        with patch.dict(os.environ, {"REAPER_SUITE_RESOURCE_DIRS": f"{self.res}{os.pathsep}{other}"}):
            self.assertEqual(len(studio.resource_dirs()), 2)
            self.assertEqual(studio.apply_defaults().code, 0)
        self.assertIn("loopnewitems=8", (other / "reaper.ini").read_text())
        self.assertTrue((other / "Scripts" / "NIRUX" / "nirux_autocolor.lua").exists())


class Cli(Base):
    def run_cli(self, *argv):
        cli = load_cli()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(sys, "stdin", io.StringIO()):
            rc = cli.main(list(argv))
        return rc, out.getvalue()

    def test_defaults_yes_and_status_json(self):
        rc, out = self.run_cli("--defaults-status", "--json")
        self.assertEqual(rc, 0)
        st = json.loads(out)
        self.assertEqual(st["defaults_version"], studio.DEFAULTS_VERSION)
        self.assertTrue(st["pending"])
        rc, _ = self.run_cli("--defaults", "--yes")
        self.assertEqual(rc, 0)
        rc, out = self.run_cli("--defaults-status", "--json")
        self.assertFalse(json.loads(out)["pending"])

    def test_running_exit_code(self):
        self.running = True
        rc, _ = self.run_cli("--defaults", "--yes")
        self.assertEqual(rc, 75)
        rc, out = self.run_cli("--defaults", "--yes", "--json")
        self.assertEqual(rc, 75)
        self.assertEqual(json.loads(out)["code"], 75)


if __name__ == "__main__":
    unittest.main()
