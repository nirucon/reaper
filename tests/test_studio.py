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


# A reaper.ini laid out the way the portable Linux tarball writes it (as on
# niruxwork): the main section is lowercase [reaper], with sections around it
# whose names start the same way. Values are made up.
NIRUXWORK_INI = """[.swell]
ui_scale=1.0 // scales the sizes in libSwell.colortheme

[.swell_recent_path]
path0=/home/x/Music/Reaper-projects

[midiedit]
scnotes=128

[nag]
nag=0123456789ABCDEF

[reaper]
alsa_indev=hw:CARD=Scarlett,DEV=0
alsa_outdev=hw:CARD=Scarlett,DEV=0
altpeaks=4
autosavedir=
defsavepath=/home/x/Songs
linux_audio_bits=24
linux_audio_bsize=256
linux_audio_mode=0
linux_audio_nch_in=2
linux_audio_srate=48000
loopnewitems=46
midiins=1
midiins_h0=5
peakcachegenmode=3
projdefrecpath=Media
saveopts=12981
vstpath=/home/x/.vst

[REAPER-fxadd]
fx0=ReaEQ

[Recent]
recent01=/home/x/Songs/a/a.RPP

[SWS]
lastver=2.14.0

[verchk]
lastt=1795969527

[wave sink defaults]
wav_bits=24
"""

# The othala layout: the main section is [REAPER] in capitals, more sections.
OTHALA_INI = """[REAPER]
audioclosestop=0
copyimpmedia=17
lastthemefn5=/x/ColorThemes/Niru Noir.ReaperThemeZip
linux_audio_mode=1
jack_rtprio=80
reccfg=65766177180001CC
reccfg_sz=7
saveopts=12981
autosaveint=5

[REAPER-fxadd]
fx0=ReaComp

[.swell]
ui_scale=1.25

[Recent]
recent01=/home/x/a.RPP
recent02=/home/x/b.RPP

[recentfx]
count=0

[midiedit]
scnotes=128

[toolbar:1]
title=Main

[wave sink defaults]
wav_bits=24
"""


def sections(text):
    return [line.strip() for line in text.splitlines() if line.strip().startswith("[")]


def legacy_120_ini_set(text, section, key, value):
    """reaper-suite 1.2.0's broken lookup: exact-case section names, and a
    missing section appended at the end. Kept here to reproduce the bug."""
    lines = text.splitlines(keepends=True)
    if not any(line.strip() == f"[{section}]" for line in lines):
        return text + f"[{section}]\n{key}={value}\n"
    raise AssertionError("not the case under test")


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
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.stack.enter_context(patch.dict(os.environ, {"REAPER_SUITE_RESOURCE_DIRS": str(self.res),
                                                         "HOME": str(self.home)}))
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

    def test_missing_section_is_refused_and_crlf(self):
        with self.assertRaises(studio.IniError):
            studio.ini_set("[A]\r\nx=1", "SWS", "AutoColorEnable", "0")
        out = studio.ini_set("[SWS]\r\nAutoColorEnable=1\r\n", "SWS", "AutoColorEnable", "0")
        self.assertEqual(out, "[SWS]\r\nAutoColorEnable=0\r\n")

    def test_same_key_in_another_section_is_left(self):
        text = "[X]\nsaveopts=1\n[REAPER]\nsaveopts=2\n"
        self.assertEqual(studio.ini_set(text, "REAPER", "saveopts", "3"), "[X]\nsaveopts=1\n[REAPER]\nsaveopts=3\n")


class Settings(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rs-home-")
        self.env = patch.dict(os.environ, {"HOME": self.home})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        os.rmdir(self.home)

    def changes(self, text, applied=None):
        return {s.key: (old, new) for s, old, new in studio.pending_settings(text, applied)}

    def test_bits_are_preserved(self):
        ch = self.changes(REAPER_INI)
        # 46 = 32|8|4|2: MIDI (2) and imported (4) off, the rest kept.
        self.assertEqual(ch["loopnewitems"], ("46", "40"))
        # .rpp-bak timestamped into Backups, auto-save into autosavedir; the
        # project-directory auto-save (4) and AutoSaves/ (8192) off.
        self.assertEqual(ch["saveopts"], ("12964", str((12964 | 1 | 16 | 4096 | 8) & ~(4 | 8192))))
        self.assertEqual(ch["saveundostatesproj"], ("513", "1"))
        self.assertEqual(ch["autosaveint"], (None, "5"))
        self.assertEqual(ch["autosavedir"], ("", "Backups"))
        self.assertEqual(ch["reccfg"], ("65766177100001C4", studio.WAV24_RECCFG))
        self.assertEqual(ch["projdefrecpath"], (None, "Audio"))  # absent means Media

    def test_absent_keys_use_reaper_defaults(self):
        ch = self.changes("[REAPER]\n")
        self.assertEqual(ch["loopnewitems"], (None, "8"))            # 14 & ~6
        self.assertEqual(ch["saveopts"], (None, "4793"))             # 12977 | 8 & ~8192
        self.assertEqual(ch["saveFlags"], (None, "1"))
        self.assertEqual(ch["altpeaks"], (None, "5"))                # 4 | 1
        self.assertNotIn("saveundostatesproj", ch)
        self.assertNotIn("copyimpmedia", ch)                         # absent = 1: copying already
        self.assertNotIn("reccfg", ch)                               # WAV 24 is REAPER's default
        root = os.path.join(self.home, "Music", "Reaper-projects")
        self.assertEqual(ch["defsavepath"], (None, root))
        self.assertEqual(ch["altpeakspath"], (None, root + "/_Peaks"))
        self.assertEqual(ch["defrecpath"], (None, root + "/_Unsaved"))
        self.assertEqual(ch["defrenderpath"], (None, "Renders"))
        self.assertEqual(ch["autosavedir"], (None, "Backups"))
        self.assertEqual(set(ch), {"loopnewitems", "saveopts", "saveFlags", "altpeaks", "autosaveint",
                                   "autosavedir", "defsavepath", "altpeakspath", "defrecpath",
                                   "defrenderpath", "projdefrecpath", "preroll"})
        self.assertEqual(ch["preroll"], (None, "2"))                 # version 3: pre-roll on record

    def test_values_are_the_owners_even_over_the_users(self):
        # Once per version, the approved value replaces what was there.
        ch = self.changes("[REAPER]\nprojdefrecpath=Media\nautosaveint=5\nreccfg=65766177180101CD\n"
                          "defsavepath=/somewhere/else\n")
        self.assertEqual(ch["projdefrecpath"], ("Media", "Audio"))
        self.assertTrue(ch["defsavepath"][1].endswith("/Music/Reaper-projects"))
        self.assertNotIn("autosaveint", ch)
        self.assertNotIn("reccfg", ch)  # already WAV 24-bit, its options stay
        ch = self.changes("[REAPER]\nprojdefrecpath=Audio\n")
        self.assertNotIn("projdefrecpath", ch)

    def test_home_is_expanded(self):
        self.assertEqual(studio.expand("~/Music"), self.home + "/Music")
        self.assertEqual(studio.expand("Renders"), "Renders")
        self.assertEqual(studio.projects_root(), Path(self.home) / "Music" / "Reaper-projects")

    def test_non_wav_format_becomes_wav24(self):
        text = "[REAPER]\nreccfg=63616c66100000\nreccfg_sz=9\n"
        ch = self.changes(text)
        self.assertEqual(ch["reccfg"][1], studio.WAV24_RECCFG)
        out = studio.apply_settings(text, studio.pending_settings(text, None))
        self.assertIn("reccfg=65766177180001CC\nreccfg_sz=7\n", out)

    def test_wav24_checksum(self):
        data = bytes.fromhex(studio.WAV24_RECCFG[:-2])
        self.assertEqual(sum(data) & 0xFF, int(studio.WAV24_RECCFG[-2:], 16))

    def test_nothing_after_the_version(self):
        self.assertEqual(self.changes(REAPER_INI, applied=studio.DEFAULTS_VERSION), {})

    def test_version_1_gets_everything_again(self):
        # 1.2.0's version 1 could break reaper.ini, so every setting is new in 2
        # (pre-roll came with version 3).
        self.assertEqual(studio.DEFAULTS_VERSION, 3)
        self.assertTrue(all(s.since == 2 for s in studio.SETTINGS if not s.key.startswith("preroll")))
        self.assertEqual({s.key for s in studio.SETTINGS if s.since == 3}, {"preroll", "prerollmeas"})
        self.assertEqual(self.changes(REAPER_INI, applied=1), self.changes(REAPER_INI))


class Guard(unittest.TestCase):
    def test_a_clean_edit_passes(self):
        new = studio.ini_set(NIRUXWORK_INI, "REAPER", "autosaveint", "5")
        self.assertEqual(studio.verify_ini_edit(NIRUXWORK_INI, new, {"REAPER": {"autosaveint"}}), [])

    def test_appended_section_is_caught(self):
        bad = NIRUXWORK_INI + "[REAPER]\nautosaveint=5\n"
        problems = studio.verify_ini_edit(NIRUXWORK_INI, bad, {"REAPER": {"autosaveint"}})
        self.assertTrue(any("sections before" in p for p in problems), problems)
        self.assertTrue(any("twice" in p for p in problems), problems)

    def test_lost_and_changed_lines_are_caught(self):
        lost = NIRUXWORK_INI.replace("alsa_indev=hw:CARD=Scarlett,DEV=0\n", "")
        self.assertTrue(studio.verify_ini_edit(NIRUXWORK_INI, lost, {"REAPER": {"autosaveint"}}))
        changed = NIRUXWORK_INI.replace("wav_bits=24", "wav_bits=16")
        self.assertTrue(studio.verify_ini_edit(NIRUXWORK_INI, changed, {"REAPER": {"wav_bits"}}))
        gone = NIRUXWORK_INI.replace("[verchk]\nlastt=1795969527\n", "")
        self.assertTrue(studio.verify_ini_edit(NIRUXWORK_INI, gone, {}))

    def test_unexpected_and_duplicate_keys_are_caught(self):
        extra = NIRUXWORK_INI.replace("vstpath=/home/x/.vst\n", "vstpath=/home/x/.vst\nfoo=1\n")
        self.assertTrue(studio.verify_ini_edit(NIRUXWORK_INI, extra, {"REAPER": {"autosaveint"}}))
        dup = NIRUXWORK_INI.replace("vstpath=/home/x/.vst\n", "vstpath=/home/x/.vst\nsaveopts=1\n")
        problems = studio.verify_ini_edit(NIRUXWORK_INI, dup, {"REAPER": {"saveopts"}})
        self.assertTrue(any("key twice" in p for p in problems), problems)

    def test_duplicate_main_section_in_the_file_is_refused(self):
        text = "[reaper]\na=1\n[REAPER]\nb=2\n"
        with self.assertRaises(studio.IniError):
            studio.ini_get(text, "REAPER", "a")
        with self.assertRaises(studio.IniError):
            studio.pending_settings(text, None)


class Layouts(unittest.TestCase):
    """Both real layouts: the edit lands in the one main section, whatever its
    case, and nothing else in the file changes."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="rs-home-")
        self.env = patch.dict(os.environ, {"HOME": self.home})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        os.rmdir(self.home)

    def check(self, text, header):
        changes = studio.pending_settings(text, None)
        out = studio.apply_settings(text, changes)
        self.assertEqual(sections(out), sections(text))
        self.assertEqual(sum(1 for x in sections(out) if x.lower() == "[reaper]"), 1)
        changed = {s.key.lower() for s, _, _ in changes} | {"reccfg_sz"}
        old_lines = [l for l in text.splitlines() if l.strip()]
        new_lines = set(out.splitlines())
        for line in old_lines:
            if line.partition("=")[0].lower() not in changed:
                self.assertIn(line, new_lines)
        # Every changed key sits in the main section, once.
        lines = out.splitlines()
        start = lines.index(header)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
        main = lines[start + 1:end]
        for s, _, new in changes:
            self.assertEqual([l for l in lines if l.partition("=")[0] == s.key], [f"{s.key}={new}"])
            self.assertIn(f"{s.key}={new}", main)
        self.assertEqual(studio.verify_ini_edit(text, out, {"REAPER": changed}), [])
        return out, changes

    def test_niruxwork_lowercase(self):
        out, changes = self.check(NIRUXWORK_INI, "[reaper]")
        keys = {s.key for s, _, _ in changes}
        self.assertIn("projdefrecpath", keys)          # present: Media -> Audio, in place
        self.assertIn("projdefrecpath=Audio", out)
        self.assertNotIn("projdefrecpath=Media", out)
        self.assertIn("saveFlags", keys)               # absent: added to [reaper]
        self.assertIn("altpeaks=5\n", out)                # present: in place
        # Absent keys go at the end of [reaper], before the blank line and
        # the next section.
        self.assertRegex(out, r"vstpath=/home/x/\.vst\nautosaveint=5\nsaveFlags=1\n(.+\n)+\n\[REAPER-fxadd\]")
        self.assertNotIn("[REAPER]", out)
        self.assertIn("[REAPER-fxadd]\nfx0=ReaEQ\n", out)
        self.assertIn("[wave sink defaults]\nwav_bits=24\n", out)
        self.assertTrue(out.endswith("[wave sink defaults]\nwav_bits=24\n"))

    def test_othala_uppercase(self):
        out, changes = self.check(OTHALA_INI, "[REAPER]")
        keys = {s.key for s, _, _ in changes}
        self.assertNotIn("autosaveint", keys)          # already 5
        self.assertNotIn("reccfg", keys)               # already WAV 24
        self.assertNotIn("copyimpmedia", keys)         # 17 has bit 1 already
        self.assertIn("copyimpmedia=17", out)
        self.assertIn("saveopts=4793", out)            # 12981 | 8 & ~(4|8192)
        self.assertIn("[REAPER-fxadd]\nfx0=ReaComp\n", out)

    def test_sws_section_in_any_case(self):
        text = "[sws]\nAutoColorEnable=1\nAutoColorMarkerEnable=1\n[Other]\nx=1\n"
        self.assertTrue(studio.sws_track_autocolor(text))
        out = studio.sws_disable_track_autocolor(text)
        self.assertEqual(out, text.replace("AutoColorEnable=1", "AutoColorEnable=0"))


class Regression120(Base):
    """reaper-suite 1.2.0 appended a second [REAPER] to a reaper.ini whose
    main section was [reaper], and REAPER then lost the user's settings."""

    def test_the_old_lookup_appended_a_section(self):
        broken = legacy_120_ini_set(NIRUXWORK_INI, "REAPER", "autosaveint", "5")
        self.assertEqual(len(sections(broken)), len(sections(NIRUXWORK_INI)) + 1)
        # The guard refuses exactly that result.
        self.assertTrue(studio.verify_ini_edit(NIRUXWORK_INI, broken, {"REAPER": {"autosaveint"}}))
        # The new lookup finds [reaper] and edits it in place.
        fixed = studio.ini_set(NIRUXWORK_INI, "REAPER", "autosaveint", "5")
        self.assertEqual(sections(fixed), sections(NIRUXWORK_INI))
        self.assertEqual(studio.ini_get(fixed, "REAPER", "autosaveint"), "5")

    def test_apply_on_a_lowercase_file_keeps_everything(self):
        (self.res / "reaper.ini").write_text(NIRUXWORK_INI)
        res = studio.apply_defaults()
        self.assertEqual(res.code, 0, res.failed)
        out = self.ini()
        self.assertEqual(sections(out), sections(NIRUXWORK_INI))
        for line in ("alsa_indev=hw:CARD=Scarlett,DEV=0", "linux_audio_srate=48000", "midiins_h0=5",
                     "peakcachegenmode=3", "recent01=/home/x/Songs/a/a.RPP", "nag=0123456789ABCDEF"):
            self.assertIn(line, out)
        self.assertEqual((self.res / "reaper.ini.reaper-suite-defaults-v3.bak").read_text(), NIRUXWORK_INI)

    def test_no_main_section_writes_nothing(self):
        text = "[.swell]\nui_scale=1.0\n\n[Recent]\nrecent01=/x.RPP\n"
        (self.res / "reaper.ini").write_text(text)
        (self.res / studio.SWS_AUTOCOLOR_FILE).write_text(SWS_INI)
        res = studio.apply_defaults()
        self.assertEqual(res.code, 1)
        self.assertTrue(any("no [REAPER] section" in f for f in res.failed), res.failed)
        self.assertEqual(self.ini(), text)
        self.assertEqual((self.res / studio.SWS_AUTOCOLOR_FILE).read_text(), SWS_INI)
        self.assertFalse(list(self.res.glob("*.bak")))
        self.assertFalse((self.state / studio.STATE_FILE).exists())
        self.assertFalse((self.res / "Scripts").exists())
        st = studio.status("x")
        self.assertIn("no [REAPER] section", st["dirs"][0]["error"])
        self.assertTrue(st["errors"])

    def test_guard_failure_writes_nothing(self):
        def bad(text, changes):
            raise studio.IniError("reaper.ini edit refused: test")
        with patch.object(studio, "apply_settings", bad):
            res = studio.apply_defaults()
        self.assertEqual(res.code, 1)
        self.assertEqual(self.ini(), REAPER_INI)
        self.assertFalse((self.state / studio.STATE_FILE).exists())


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

    def test_status_lamp_comes_with_auto_color(self):
        studio.install_autocolor(self.res)
        nirux = self.res / "Scripts" / "NIRUX"
        self.assertTrue((nirux / "nirux_status.lua").is_file())
        startup = (self.res / "Scripts" / "__startup.lua").read_text()
        self.assertEqual(startup.count("nirux_status.lua"), 1)
        self.assertEqual(startup.count(studio.STARTUP_BEGIN), 1)
        studio.remove_autocolor(self.res, running=False)
        self.assertFalse((nirux / "nirux_status.lua").exists())

    def test_refresh_upgrades_a_1_3_block_once(self):
        # A REAPER set up by 1.3.0: the old block (Auto Color only) and the
        # user's own code around it. A refresh adds the status lamp to the
        # same block, once, and a second refresh changes nothing.
        old_block = (f"{studio.STARTUP_BEGIN}\n-- Starts NIRUX Auto Color with REAPER.\n"
                     "do\n  dofile(path).startup()\nend\n"
                     f"{studio.STARTUP_END}\n")
        nirux = self.res / "Scripts" / "NIRUX"
        nirux.mkdir(parents=True)
        for name, src in studio.SCRIPT_FILES.items():
            if name != "nirux_status.lua":
                (nirux / name).write_text((studio.LUA_DIR / src).read_text())
        (nirux / studio.RULES_NAME).write_text(studio.default_rules_text())
        startup = self.res / "Scripts" / "__startup.lua"
        startup.write_text("-- mine\n\n" + old_block + "-- after\n")
        done = studio.install_autocolor(self.res, refresh_only=True)
        self.assertIn("script nirux_status.lua", done)
        text = startup.read_text()
        self.assertEqual(text, "-- mine\n\n" + studio.STARTUP_BLOCK + "-- after\n")
        self.assertEqual(studio.install_autocolor(self.res, refresh_only=True), [])
        self.assertEqual(startup.read_text(), text)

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


class SendToMasterlabInstall(Base):
    """The "NIRUX - Send to MASTERLAB" action comes with Auto Color. It is
    registered by REAPER itself when Auto Color starts (AddRemoveReaScript),
    so installing it writes neither reaper.ini nor reaper-kb.ini."""

    SEND = "NIRUX - Send to MASTERLAB.lua"
    KB = ('KEY 1 65 40001 0\n'
          'SCR 4 0 RS1 "Custom: NIRUX - Auto Color (toggle).lua" "NIRUX/NIRUX - Auto Color (toggle).lua"\n'
          'SCR 4 0 RS9 "Custom: NIRUX - Send to MASTERLAB.lua" "NIRUX/NIRUX - Send to MASTERLAB.lua"\n'
          'SCR 4 0 RS2 "Custom: x.lua" "x.lua"\n'
          'ACT 0 0 "abc" "Custom: mine" 40001 40002\n')

    def setUp(self):
        super().setUp()
        self.kb = self.res / "reaper-kb.ini"
        self.kb.write_text(self.KB)
        self.nirux = self.res / "Scripts" / "NIRUX"

    def snapshot(self):
        return (self.res / "reaper.ini").read_bytes(), self.kb.read_bytes()

    def test_installed_next_to_auto_color(self):
        before = self.snapshot()
        done = studio.install_autocolor(self.res)
        self.assertIn(f"script {self.SEND}", done)
        self.assertEqual((self.nirux / self.SEND).read_text(),
                         (studio.LUA_DIR / "nirux_send_to_masterlab_run.lua").read_text())
        self.assertEqual((self.nirux / "nirux_send_to_masterlab.lua").read_text(),
                         (studio.LUA_DIR / "nirux_send_to_masterlab.lua").read_text())
        # The action loads the module from where it is installed.
        self.assertIn('"/Scripts/NIRUX/nirux_send_to_masterlab.lua"', (self.nirux / self.SEND).read_text())
        self.assertEqual(self.snapshot(), before, "reaper.ini and reaper-kb.ini untouched")
        self.assertEqual(studio.install_autocolor(self.res), [])  # idempotent
        self.assertEqual(self.snapshot(), before)

    def test_refresh_of_a_1_4_install_adds_it_once(self):
        studio.install_autocolor(self.res)
        (self.nirux / self.SEND).unlink()
        (self.nirux / "nirux_send_to_masterlab.lua").unlink()
        startup = (self.res / "Scripts" / "__startup.lua").read_text()
        before = self.snapshot()
        done = studio.install_autocolor(self.res, refresh_only=True)
        self.assertEqual(sorted(done), sorted([f"script {self.SEND}", "script nirux_send_to_masterlab.lua"]))
        self.assertEqual(studio.install_autocolor(self.res, refresh_only=True), [])
        self.assertEqual((self.res / "Scripts" / "__startup.lua").read_text(), startup)
        self.assertEqual(self.snapshot(), before)

    def test_not_installed_without_auto_color(self):
        self.assertEqual(studio.install_autocolor(self.res, refresh_only=True), [])
        self.assertFalse((self.nirux / self.SEND).exists())

    def test_remove_takes_only_our_action_lines(self):
        studio.install_autocolor(self.res)
        ini = (self.res / "reaper.ini").read_bytes()
        studio.remove_autocolor(self.res, running=False)
        self.assertFalse((self.nirux / self.SEND).exists())
        self.assertFalse((self.nirux / "nirux_send_to_masterlab.lua").exists())
        kept = [line for line in self.KB.splitlines(keepends=True) if "NIRUX/" not in line]
        self.assertEqual(self.kb.read_text(), "".join(kept))
        self.assertIn('SCR 4 0 RS2 "Custom: x.lua" "x.lua"', self.kb.read_text())
        self.assertEqual((self.res / "reaper.ini").read_bytes(), ini)
        after = self.kb.read_bytes()
        studio.remove_autocolor(self.res, running=False)  # idempotent
        self.assertEqual(self.kb.read_bytes(), after)

    def test_remove_while_running_leaves_the_action_list(self):
        studio.install_autocolor(self.res)
        done = studio.remove_autocolor(self.res, running=True)
        self.assertEqual(self.kb.read_text(), self.KB)
        self.assertTrue(any("stay until" in d for d in done))

    def test_self_update_fetches_every_script(self):
        cli = load_cli()
        for src in studio.SCRIPT_FILES.values():
            self.assertTrue((studio.LUA_DIR / src).is_file(), src)
            self.assertIn(f"scripts/lua/{src}", cli.SELF_FILES)

    def test_install_sh_refreshes_a_temporary_reaper(self):
        # The real installer, with HOME and the REAPER resource folder both
        # temporary: an installed Auto Color gets the new action, and
        # reaper.ini and reaper-kb.ini stay byte for byte.
        import shutil
        import subprocess
        studio.install_autocolor(self.res)
        (self.nirux / self.SEND).unlink()
        before = self.snapshot()
        root = Path(__file__).resolve().parents[1]
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
               "REAPER_SUITE_RESOURCE_DIRS": str(self.res),
               "REAPER_SUITE_STATE": str(self.state), "XDG_CACHE_HOME": str(self.tmp / "cache")}
        res = subprocess.run(["bash", str(root / "install.sh")], env=env, capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue((self.nirux / self.SEND).is_file())
        self.assertTrue((self.home / ".local/share/reaper-suite/lua/nirux_send_to_masterlab.lua").is_file())
        self.assertEqual(self.snapshot(), before)
        shutil.rmtree(self.home / ".local", ignore_errors=True)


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
        self.assertTrue((self.res / "reaper.ini.reaper-suite-defaults-v3.bak").read_text() == REAPER_INI)
        self.assertIn("projdefrecpath=Audio\n", ini)
        root = self.home / "Music" / "Reaper-projects"
        self.assertTrue((root / "_Peaks").is_dir())
        self.assertTrue((root / "_Unsaved").is_dir())
        self.assertIn("AutoColorEnable=0", (self.res / studio.SWS_AUTOCOLOR_FILE).read_text())
        state = json.loads((self.state / studio.STATE_FILE).read_text())
        self.assertEqual(state["dirs"][str(self.res.resolve())]["defaults_version"], 3)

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
        newer = studio.Setting("vstpath", 4, "test2", kind="value", value="/vst")
        with patch.object(studio, "DEFAULTS_VERSION", 4), \
                patch.object(studio, "SETTINGS", studio.SETTINGS + (newer,)):
            res = studio.apply_defaults()
        self.assertEqual(res.code, 0, res.failed)
        self.assertIn("autosaveint=30", self.ini())   # v2 key not re-applied
        self.assertIn("vstpath=/vst", self.ini())
        self.assertTrue((self.res / "reaper.ini.reaper-suite-defaults-v4.bak").exists())

    def test_version_1_state_gets_version_2(self):
        state_file = self.state / studio.STATE_FILE
        self.state.mkdir()
        state_file.write_text(json.dumps({"format": 1, "dirs": {str(self.res.resolve()): {"defaults_version": 1}}}))
        res = studio.apply_defaults()
        self.assertEqual(res.code, 0, res.failed)
        self.assertIn("loopnewitems=40", self.ini())
        self.assertIn("autosavedir=Backups", self.ini())
        self.assertEqual(json.loads(state_file.read_text())["dirs"][str(self.res.resolve())]["defaults_version"], 3)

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
        self.assertEqual(st["applied"], 3)
        self.assertEqual(st["errors"], [])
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
