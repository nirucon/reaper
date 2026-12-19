"""The KORG nanoKONTROL2 layout (reapernanok2.py), against temporary trees only.

Every resource directory, the state and HOME are temporary; "is REAPER
running" is faked (REAPER_SUITE_REAPER_RUNNING). The device caches and
reaper.ini files are shaped like the ones REAPER 7.82 writes.
"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import reaperkeys as keys  # noqa: E402
import reaperlib as core  # noqa: E402
import reapernanok2 as nk  # noqa: E402

OWNER_KB = """SCR 4 0 RS1ee9 "Custom: lyrics.lua" Cockos/lyrics.lua
ACT 0 0 "4fbf38c97317e54060e57b70707b278a" "Custom: REC: DEL & REC AGAIN" 40668 1013
KEY 1 67 40364 0\t\t # Main : C : Options: Toggle metronome
KEY 191 41 40044 0\t\t # Main : MIDI Chan 16 CC 41 : Transport: Play/stop
"""

# What REAPER 7.82 writes on JACK once MIDI preferences were touched: all
# sixteen words, lowercase main section (portable install), other devices on.
REAPER_INI = """[reaper]
linux_audio_mode=0
midiins=1
midiins_cs=0
midiins_cs_h=0
midiins_cs_x=0
midiins_cs_x_h=0
midiins_h=0
midiins_x=4
midiins_x_h=0
afxcfg=0
"""

# void3-like cache: the MPK at 64 (first new device), ours at 65.
CACHE = """[mididevcache]
ot0=1
on0=Midi-Bridge:Midi Through Port-0 (playback)
it0=1
in0=Midi-Bridge:Midi Through Port-0 (capture)
it61=1
in61=MIDI Input 62
it64=1
in64=Midi-Bridge:MPK mini 3: MIDI 1 (capture)
it65=1
in65=Midi-Bridge:NIRUX nanoKONTROL2 (capture)
on65=Midi-Bridge:NIRUX nanoKONTROL2 (playback)

[mididevignore]
i0=Midi-Bridge:Oxygen 49Oxygen 49 (capture)
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rs-nk2-"))
        self.res = self.tmp / "REAPER"
        self.res.mkdir()
        (self.res / "reaper.ini").write_text(REAPER_INI)
        (self.res / "reaper-kb.ini").write_text(OWNER_KB)
        self.state = self.tmp / "state"
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ, {
            "REAPER_SUITE_RESOURCE_DIRS": str(self.res), "HOME": str(self.home),
            "REAPER_SUITE_REAPER_RUNNING": "0", "XDG_RUNTIME_DIR": str(self.tmp / "run")}))
        self.stack.enter_context(patch.object(core, "STATE_DIR", self.state))

    def tearDown(self):
        self.stack.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def kb(self):
        return (self.res / "reaper-kb.ini").read_text()

    def ini(self):
        return (self.res / "reaper.ini").read_text()

    def keylines(self):
        return [keys.norm(x) for x in self.kb().splitlines() if x.startswith("KEY ")]

    def seen(self, cache=CACHE, name="reaper-midihw-linux.ini"):
        (self.res / name).write_text(cache)

    def cli(self, *args):
        env = dict(os.environ, REAPER_SUITE_STATE=str(self.state))
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), *args],
                              env=env, capture_output=True, text=True, timeout=60)


class Layout(unittest.TestCase):
    def test_contract_ccs(self):
        ccs = {c.kind: sorted(x.cc for x in nk.CONTROLS if x.kind == c.kind) for c in nk.CONTROLS}
        self.assertEqual(ccs["fader"], list(range(0, 8)))
        self.assertEqual(ccs["knob"], list(range(16, 24)))
        self.assertEqual(ccs["button"], sorted(list(range(32, 40)) + list(range(48, 56)) + list(range(64, 72))
                                               + [41, 42, 43, 44, 45, 46, 58, 59, 60, 61, 62]))

    def test_unique_ids_and_encoding(self):
        self.assertEqual(len({c.key for c in nk.CONTROLS}), len(nk.CONTROLS))
        self.assertEqual(len({c.scr_id for c in nk.CONTROLS if c.script}), 35)
        self.assertEqual(len({c.script for c in nk.CONTROLS if c.script}), 35)
        for c in nk.CONTROLS:
            mods, code = c.midi()
            self.assertEqual(mods, 191)    # CC, channel 16
            self.assertEqual(code, c.cc + 256 if c.kind == "button" else c.cc)
            self.assertIn(c.key, keys.ACTIONS)

    def test_verified_command_ids(self):
        by = {c.name: c.command for c in nk.CONTROLS}
        self.assertEqual(by["fader 1"], 20)
        self.assertEqual(by["fader 8"], 76)
        self.assertEqual(by["knob 1"], 21)
        self.assertEqual(by["knob 8"], 77)
        self.assertEqual(by["S1"], 23)
        self.assertEqual(by["M1"], 22)
        self.assertEqual(by["R1"], 25)
        self.assertEqual(by["R8"], 81)
        self.assertEqual((by["PLAY"], by["STOP"], by["REC"], by["CYCLE"]), (1007, 1016, 1013, 1068))
        self.assertEqual((by["REW"], by["FF"]), (40084, 40085))
        self.assertEqual((by["TRACK <"], by["TRACK >"]), (40286, 40285))
        self.assertEqual((by["MARKER SET"], by["MARKER <"], by["MARKER >"]), (40157, 40172, 40173))

    def test_lua_module_agrees(self):
        """The Lua module runs what the Python layout documents."""
        lua = (ROOT / "scripts" / "lua" / nk.MODULE).read_text()
        table = {int(cc): int(cmd) for cc, cmd in re.findall(r"\[(\d+)\] = (\d+),", lua)}
        for c in nk.CONTROLS:
            if c.kind != "button":
                continue
            if c.cc < 32 or c.cc > 71 or c.cc in (41, 42, 43, 44, 45, 46, 58, 59, 60, 61, 62):
                self.assertEqual(table.get(c.cc), c.command, c.name)
        for c in nk.CONTROLS:
            if c.script:
                self.assertIn(f"M.press({c.cc})", nk.wrapper_text(c))


class Merge(Base):
    def test_apply_keys_writes_layout_and_keeps_yours(self):
        res = keys.apply_keys()
        self.assertEqual(res.code, 0, res.failed)
        text = self.kb()
        for line in OWNER_KB.splitlines():
            self.assertIn(line, text)
        lines = self.keylines()
        self.assertIn("KEY 191 0 20 0", lines)
        self.assertIn("KEY 191 23 77 0", lines)
        self.assertIn("KEY 191 288 _NIRUX_NANOK2_S1 0", lines)
        self.assertIn("KEY 191 299 _NIRUX_NANOK2_REW 0", lines)
        self.assertIn("KEY 191 314 _NIRUX_NANOK2_TRACK_PREV 0", lines)
        self.assertIn('SCR 4 0 NIRUX_NANOK2_S1 "Custom: NIRUX - nanoKONTROL2 S1 - Solo track 1.lua" '
                      '"NIRUX/NIRUX - nanoKONTROL2 S1 - Solo track 1.lua"', text)
        # The owner's CC 41 binding wins over our PLAY.
        self.assertNotIn("KEY 191 297 _NIRUX_NANOK2_PLAY 0", lines)
        self.assertTrue(any("PLAY" in s and "kept yours" in s for s in res.skipped), res.skipped)
        # Scripts and the start block.
        dest = self.res / "Scripts" / "NIRUX"
        self.assertTrue((dest / nk.MODULE).is_file())
        self.assertEqual(len(list(dest.glob("NIRUX - nanoKONTROL2 *.lua"))), 35)
        self.assertIn(nk.STARTUP_BEGIN, (self.res / "Scripts" / "__startup.lua").read_text())

    def test_second_run_changes_nothing(self):
        keys.apply_keys()
        once = self.kb()
        self.assertEqual(keys.apply_keys().done, [])
        self.assertEqual(self.kb(), once)
        st = nk.status()
        d = st["dirs"][0]
        self.assertEqual(d["bindings_set"], 50)      # all but PLAY (yours)
        self.assertFalse(d["due"])

    def test_startup_block_next_to_yours(self):
        start = self.res / "Scripts" / "__startup.lua"
        start.parent.mkdir(parents=True)
        start.write_text("-- mine\nreaper.ShowConsoleMsg('hi')\n")
        keys.apply_keys()
        self.assertTrue(start.read_text().startswith("-- mine\nreaper.ShowConsoleMsg('hi')\n"))
        nk.run("off")
        self.assertEqual(start.read_text(), "-- mine\nreaper.ShowConsoleMsg('hi')\n")

    def test_refresh_after_update(self):
        keys.apply_keys()
        target = self.res / "Scripts" / "NIRUX" / nk.MODULE
        target.write_text("-- old\n")
        self.assertIn(f"script {nk.MODULE}", keys.refresh_scripts(self.res))
        self.assertEqual(target.read_text(), (ROOT / "scripts" / "lua" / nk.MODULE).read_text())


class OffAndOn(Base):
    def test_off_removes_exactly_ours(self):
        self.seen()
        keys.apply_keys()
        self.assertNotEqual(self.ini(), REAPER_INI)
        res = nk.run("off")
        self.assertEqual(res.code, 0, res.failed)
        # Only the layout goes; the studio keys and the owner's lines stay.
        self.assertNotIn("NANOK2", self.kb())
        self.assertFalse([x for x in self.keylines() if x.startswith("KEY 191 ") and x != "KEY 191 41 40044 0"])
        self.assertIn("KEY 1 69 _4fbf38c97317e54060e57b70707b278a 0", self.keylines())
        for line in OWNER_KB.splitlines():
            self.assertIn(line, self.kb())
        keys.keys_off()
        self.assertEqual(self.kb(), OWNER_KB)
        self.assertEqual(self.ini(), REAPER_INI)              # bits back as they were
        self.assertFalse((self.res / "Scripts" / "NIRUX" / nk.MODULE).exists())
        self.assertFalse(list((self.res / "Scripts").rglob("NIRUX - nanoKONTROL2 *")))
        self.assertFalse((self.res / "Scripts" / "__startup.lua").exists())
        self.assertTrue(any("reaper.ini.reaper-suite-nanok2-" in b for b in res.backups))
        # Off stays off through later updates ...
        keys.keys_on()
        self.assertNotIn("NANOK2", self.kb())
        self.assertEqual(self.ini(), REAPER_INI)
        # ... until apply.
        nk.run("apply")
        self.assertIn("KEY 191 0 20 0", self.keylines())
        self.assertTrue(nk.input_state(self.res)["status"] == "enabled")

    def test_keys_off_takes_the_layout_too(self):
        keys.apply_keys()
        keys.keys_off()
        self.assertEqual(self.kb(), OWNER_KB)
        keys.keys_on()
        self.assertIn("KEY 191 288 _NIRUX_NANOK2_S1 0", self.keylines())

    def test_running_reaper_waits(self):
        self.seen()
        res = keys.apply_keys(running=True)
        self.assertEqual(res.code, keys.EXIT_REAPER_RUNNING)
        self.assertEqual(res.deferred, [str(self.res)])
        self.assertEqual(self.kb(), OWNER_KB)
        self.assertEqual(self.ini(), REAPER_INI)
        self.assertEqual(nk.run("apply", running=True).code, keys.EXIT_REAPER_RUNNING)
        self.assertEqual(self.ini(), REAPER_INI)


class Bits(unittest.TestCase):
    def test_positions(self):
        self.assertEqual(nk.bit_position(0), 0)
        self.assertEqual(nk.bit_position(61), 61)
        self.assertIsNone(nk.bit_position(62))    # Virtual MIDI Keyboard
        self.assertIsNone(nk.bit_position(63))
        self.assertEqual(nk.bit_position(64), 62)
        self.assertEqual(nk.bit_position(65), 63)
        self.assertEqual(nk.bit_position(66), 64)
        self.assertEqual(nk.bit_position(129), 127)
        self.assertIsNone(nk.bit_position(130))

    def test_words(self):
        self.assertEqual(nk.bit_key("midiins", 1), ("midiins", 2))
        self.assertEqual(nk.bit_key("midiins", 40), ("midiins_h", 1 << 8))
        self.assertEqual(nk.bit_key("midiins_cs", 64), ("midiins_cs_h", 1 << 30))
        self.assertEqual(nk.bit_key("midiins", 66), ("midiins_x", 1))
        self.assertEqual(nk.bit_key("midiins_cs", 70), ("midiins_cs_x", 1 << 4))
        self.assertEqual(nk.bit_key("midiins", 129), ("midiins_x_h", 1 << 31))

    def test_enable_only_our_bits(self):
        new, set_bits, added = nk.enable_bits(REAPER_INI, 66)
        self.assertEqual(set_bits, {"midiins_x": 1, "midiins_cs_x": 1})
        self.assertEqual(added, [])
        self.assertIn("midiins_x=5\n", new)          # 4 (another device) stays
        self.assertIn("midiins_cs_x=1\n", new)
        self.assertIn("midiins=1\n", new)
        self.assertEqual(len(new.splitlines()), len(REAPER_INI.splitlines()))
        self.assertEqual(nk.clear_bits(new, set_bits, added), REAPER_INI)

    def test_signed_high_bit(self):
        new, set_bits, _ = nk.enable_bits(REAPER_INI, 65)   # bit 63: _h bit 31
        self.assertIn("midiins_h=-2147483648\n", new)
        self.assertIn("midiins_cs_h=-2147483648\n", new)
        self.assertEqual(nk.bits_on(new, 65), {"midiins": True, "midiins_cs": True})
        self.assertEqual(nk.clear_bits(new, set_bits, []), REAPER_INI)

    def test_bit_already_on_is_not_ours(self):
        new, set_bits, _ = nk.enable_bits(REAPER_INI, 0)    # midiins bit 0 is on already
        self.assertEqual(set_bits, {"midiins_cs": 1})
        self.assertIn("midiins=1\n", nk.clear_bits(new, set_bits, []))

    def test_missing_keys_added_with_base(self):
        fresh = "[REAPER]\nlinux_audio_mode=0\n"
        new, set_bits, added = nk.enable_bits(fresh, 40)
        # REAPER reads midiins_h only when midiins itself is in the file.
        self.assertIn("midiins=0\n", new)
        self.assertIn("midiins_h=256\n", new)
        self.assertEqual(sorted(added), ["midiins", "midiins_cs", "midiins_cs_h", "midiins_h"])
        self.assertEqual(nk.clear_bits(new, set_bits, added), fresh)

    def test_find_device(self):
        self.assertEqual(nk.find_device(CACHE), (65, "Midi-Bridge:NIRUX nanoKONTROL2 (capture)"))
        dup = CACHE.replace("in65=Midi-Bridge:NIRUX nanoKONTROL2 (capture)",
                            "in65=Midi-Bridge:NIRUX nanoKONTROL2 (capture)-4465\nin66=Midi-Bridge:NIRUX nanoKONTROL2 (capture)")
        self.assertEqual(nk.find_device(dup)[0], 66)
        self.assertIsNone(nk.find_device("[mididevcache]\non3=Midi-Bridge:NIRUX nanoKONTROL2 (playback)\n"))
        self.assertIsNone(nk.find_device("[mididevignore]\ni0=Midi-Bridge:NIRUX nanoKONTROL2 (capture)\n"))


class Input(Base):
    def test_not_seen_then_seen(self):
        keys.apply_keys()
        st = nk.input_state(self.res)
        self.assertEqual(st["status"], "not_seen")
        self.assertIn("start REAPER once with the service running", nk.hint("not_seen"))
        self.assertIn("Enable input for control messages", nk.hint("not_seen"))
        self.assertEqual(self.ini(), REAPER_INI)
        # REAPER ran with the service and cached the device: the next update enables it.
        self.seen()
        self.assertTrue(nk.status()["pending"])
        res = keys.apply_keys()
        self.assertEqual(res.code, 0, res.failed)
        st = nk.input_state(self.res)
        self.assertEqual((st["status"], st["index"], st["input"], st["control"]), ("enabled", 65, True, True))
        self.assertIn("midiins_h=-2147483648", self.ini())
        self.assertFalse(nk.status()["pending"])
        self.assertEqual(keys.apply_keys().done, [])

    def test_turned_off_in_reaper_stays_off(self):
        self.seen()
        keys.apply_keys()
        # The owner turns it off in REAPER's preferences (REAPER writes 0).
        (self.res / "reaper.ini").write_text(REAPER_INI)
        self.assertEqual(nk.input_state(self.res, keys.load_state()["dirs"][str(self.res)]["nanok2"])["status"],
                         "disabled")
        keys.apply_keys()
        self.assertEqual(self.ini(), REAPER_INI)
        nk.run("apply")                               # asked for explicitly
        self.assertIn("midiins_h=-2147483648", self.ini())

    def test_alsa_and_dummy(self):
        ini = REAPER_INI.replace("linux_audio_mode=0", "linux_audio_mode=1")
        (self.res / "reaper.ini").write_text(ini)
        self.seen()                                     # only the JACK cache has it
        self.assertEqual(nk.input_state(self.res)["status"], "not_seen")
        (self.res / "reaper.ini").write_text(REAPER_INI.replace("linux_audio_mode=0", "linux_audio_mode=2"))
        self.assertEqual(nk.input_state(self.res)["status"], "not_jack")
        keys.apply_keys()
        self.assertNotIn("midiins_h=-", self.ini())

    def test_status_json_cli(self):
        self.seen()
        r = self.cli("--nanok2", "status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["device"], "NIRUX nanoKONTROL2")
        self.assertEqual(data["channel"], 16)
        self.assertEqual(data["state_file"], str(self.tmp / "run" / "nirunanok2" / "reaper-state"))
        self.assertTrue(data["pending"])
        d = data["dirs"][0]
        self.assertEqual(d["input"]["status"], "ready")
        self.assertEqual(d["bindings_total"], 51)
        self.assertEqual(self.kb(), OWNER_KB)          # status only reads
        r = self.cli("--nanok2", "apply")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        r = self.cli("--nanok2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("enabled", r.stdout)
        r = self.cli("--keys", "status", "--json")
        self.assertEqual(json.loads(r.stdout)["dirs"][0]["nanok2"]["input"], "enabled")

    def test_cli_waits_for_reaper(self):
        env = {"REAPER_SUITE_REAPER_RUNNING": "1"}
        with patch.dict(os.environ, env):
            r = self.cli("--nanok2", "off")
        self.assertEqual(r.returncode, keys.EXIT_REAPER_RUNNING, r.stdout)


if __name__ == "__main__":
    unittest.main()
