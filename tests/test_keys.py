"""Studio keys and the FCB1010 pedal layout, against temporary trees only.

Every resource directory, the state and HOME are temporary; "is REAPER
running" is faked (REAPER_SUITE_REAPER_RUNNING); MIDI goes through virtual
ALSA sequencer ports made by the test itself (skipped without /dev/snd/seq).
"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import reaperalsa  # noqa: E402
import reaperkeys as keys  # noqa: E402
import reaperlib as core  # noqa: E402
import reaperprofiles as profiles  # noqa: E402
import reaperstudio as studio  # noqa: E402

# A reaper-kb.ini like the owner's (shortened): his two custom actions, C on
# the metronome, E and Alt+E on them, MIDI bindings, a disabled default, and
# R explicitly on Transport: Toggle repeat.
OWNER_KB = """SCR 4 0 RS1ee9bb229dabffe151848d7efa3c10f748e1a1cf "Custom: lyrics.lua" Cockos/lyrics.lua
ACT 0 0 "4fbf38c97317e54060e57b70707b278a" "Custom: REC: DEL & REC AGAIN" 40668 1013
ACT 0 0 "18d2208583d720ce9c5fa55c7a010d56" "Custom: REC: STOP & SAVE" 40667
ACT 0 32060 "e7bfa466a8aca61a3951102e267c106e" "Custom: Drum mode" 40043 40450 40045 40740 40409
KEY 0 91 0 0\t\t # Main : [ : DISABLED DEFAULT
KEY 192 8201 9 0\t\t # Main : MIDI Chan 1 PC 9 : Track: Toggle record arm for selected tracks
KEY 1 82 1068 0\t\t # Main : R : OVERRIDE DEFAULT : Transport: Toggle repeat
KEY 1 67 40364 0\t\t # Main : C : Options: Toggle metronome
KEY 192 8197 _4fbf38c97317e54060e57b70707b278a 0\t\t # Main : MIDI Chan 1 PC 5 : Custom: REC: DEL & REC AGAIN
KEY 1 69 _4fbf38c97317e54060e57b70707b278a 0\t\t # Main : E : OVERRIDE DEFAULT : Custom: REC: DEL & REC AGAIN
KEY 192 8192 _18d2208583d720ce9c5fa55c7a010d56 0\t\t # Main : MIDI Chan 1 PC 0 : Custom: REC: STOP & SAVE
KEY 17 69 _18d2208583d720ce9c5fa55c7a010d56 0\t\t # Main : Alt+E : Custom: REC: STOP & SAVE
"""

REAPER_INI = "[REAPER]\nmidiins=0\nmidiins_cs=0\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rs-keys-"))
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
            "REAPER_SUITE_REAPER_RUNNING": "0"}))
        self.stack.enter_context(patch.object(core, "STATE_DIR", self.state))

    def tearDown(self):
        self.stack.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def kb(self, rdir=None):
        return ((rdir or self.res) / "reaper-kb.ini").read_text()

    def keylines(self, rdir=None):
        return [keys.norm(x) for x in self.kb(rdir).splitlines() if x.startswith("KEY ")]


class Parsing(unittest.TestCase):
    def test_tokens_quotes_and_comments(self):
        t = keys.tokens('ACT 0 0 "4fbf" "Custom: REC: DEL & REC AGAIN" 40668 1013')
        self.assertEqual(t, ["ACT", "0", "0", "4fbf", "Custom: REC: DEL & REC AGAIN", "40668", "1013"])
        t = keys.tokens("SCR 4 0 RS1 'Custom: say \"hi\".lua' Cockos/lyrics.lua")
        self.assertEqual(t[4], 'Custom: say "hi".lua')
        self.assertEqual(keys.tokens("KEY 1 69 _x 0\t\t # Main : E : OVERRIDE DEFAULT : y")[:5],
                         ["KEY", "1", "69", "_x", "0"])

    def test_norm_drops_reaper_comment(self):
        self.assertEqual(keys.norm("KEY 1 69 _x 0\t\t # Main : E : y\n"), "KEY 1 69 _x 0")

    def test_midi_identity_ignores_flag_bits(self):
        # REAPER treats Note 44 with 16300 and with 8236 as the same shortcut.
        kb = keys.parse_kb("KEY 144 16300 40286 0\n")
        self.assertIn(keys.Kb.identity(144, 8236, 0), kb.keys)
        self.assertNotIn(keys.Kb.identity(1, 8236 & 127, 0), kb.keys)

    def test_midi_key_encoding(self):
        # Checked in REAPER 7.82 (see the README).
        self.assertEqual(keys.midi_key("pc", 1, 0), (192, 8192))
        self.assertEqual(keys.midi_key("pc", 10, 10), (201, 8202))
        self.assertEqual(keys.midi_key("note", 1, 44), (144, 16300))
        self.assertEqual(keys.midi_key("cc", 1, 80), (176, 336))           # switch: relative, press only
        self.assertEqual(keys.midi_key("cc", 2, 27, expression=True), (177, 27))  # pedal: absolute
        self.assertEqual(keys.describe_midi(192, 8192), "MIDI Chan 1 PC 0")
        self.assertEqual(keys.describe_midi(176, 336), "MIDI Chan 1 CC 80")

    def test_every_action_is_known(self):
        for k in keys.KEYS:
            self.assertIn(k.action, keys.ACTIONS)
        for bank in keys.BANKS.values():
            self.assertEqual(len(bank[1]), 10)
            for a in bank[1]:
                self.assertIn(a, keys.ACTIONS)
        combos = [(k.mods, k.code) for k in keys.KEYS]
        self.assertEqual(len(combos), len(set(combos)))

    def test_owner_ids_are_kept(self):
        self.assertEqual(keys.ACTIONS["retake"].act[0], "4fbf38c97317e54060e57b70707b278a")
        self.assertEqual(keys.ACTIONS["stop_save"].act[0], "18d2208583d720ce9c5fa55c7a010d56")
        self.assertEqual(keys.ACTIONS["save_retake"].act[2], "40667 1013")
        self.assertEqual(keys.ACTIONS["retake"].act[2], "40668 1013")


class Merge(Base):
    def test_merge_adds_ours_keeps_everything(self):
        res = keys.apply_keys()
        self.assertEqual(res.code, 0, res.failed)
        text = self.kb()
        for line in OWNER_KB.splitlines():
            self.assertIn(line, text)          # byte for byte, comments too
        lines = self.keylines()
        self.assertIn(f"KEY 5 69 _{keys.SAVE_RETAKE_ID} 0", lines)
        self.assertIn("KEY 5 67 _NIRUX_TOGGLE_COUNTIN 0", lines)
        self.assertIn("KEY 25 67 41819 0", lines)
        self.assertIn("KEY 1 114 40345 0", lines)
        self.assertIn(f'ACT 0 0 "{keys.SAVE_RETAKE_ID}" "Custom: REC: SAVE & REC AGAIN" 40667 1013', text)
        # Our new ACT/SCR lines sit with the other ACT/SCR lines, before KEY lines.
        first_key = text.index("KEY ")
        self.assertLess(text.index(keys.SAVE_RETAKE_ID), first_key)
        self.assertLess(text.index("SCR 4 0 NIRUX_NEW_TRACK"), first_key)
        # Comments as REAPER writes them, OVERRIDE DEFAULT where REAPER has one.
        self.assertIn("# Main : Shift+E : OVERRIDE DEFAULT : Custom: REC: SAVE & REC AGAIN", text)
        self.assertIn("# Main : I : Script: NIRUX - Toggle input monitoring.lua", text)
        # The scripts the keys run are installed.
        nirux = self.res / "Scripts" / "NIRUX"
        for name in ("NIRUX - Toggle count-in.lua", "NIRUX - New track (named).lua",
                     "NIRUX - Toggle input monitoring.lua", "nirux_studiokeys.lua",
                     "NIRUX - Send to MASTERLAB.lua", "nirux_send_to_masterlab.lua"):
            self.assertTrue((nirux / name).is_file(), name)

    def test_no_duplicates(self):
        keys.apply_keys()
        once = self.kb()
        # Same version again: nothing. Forced (keys on): nothing new either.
        self.assertEqual(keys.apply_keys().done, [])
        keys.keys_on()
        self.assertEqual(self.kb().count(keys.SAVE_RETAKE_ID), once.count(keys.SAVE_RETAKE_ID))
        self.assertEqual(self.keylines().count("KEY 1 67 40364 0"), 1)
        self.assertEqual(self.kb().count('"4fbf38c97317e54060e57b70707b278a"'), 1)
        self.assertEqual(self.kb().count("NIRUX_NEW_TRACK \""), 1)

    def test_conflict_keeps_yours(self):
        res = keys.apply_keys()
        self.assertIn("KEY 1 82 1068 0", self.keylines())
        self.assertNotIn("KEY 1 82 9 0", self.keylines())
        self.assertTrue(any("R: kept yours (Transport: Toggle repeat)" in s for s in res.skipped), res.skipped)
        st = keys.key_status(self.res)
        row = next(r for r in st["keys"] if r["key"] == "R")
        self.assertTrue(row["status"].startswith("skipped: yours"))

    def test_disabled_default_counts_as_yours(self):
        (self.res / "reaper-kb.ini").write_text(OWNER_KB + "KEY 1 73 0 0\t\t # Main : I : DISABLED DEFAULT\n")
        res = keys.apply_keys()
        self.assertTrue(any(s.split(": ", 1)[1].startswith("I:") for s in res.skipped), res.skipped)
        self.assertNotIn("KEY 1 73 _NIRUX_TOGGLE_INPUT_MONITORING 0", self.keylines())

    def test_existing_script_id_is_reused(self):
        kb = OWNER_KB + 'SCR 4 0 RSabc "Custom: NIRUX - Send to MASTERLAB.lua" "NIRUX/NIRUX - Send to MASTERLAB.lua"\n'
        (self.res / "reaper-kb.ini").write_text(kb)
        keys.apply_keys()
        self.assertIn("KEY 17 77 _RSabc 0", self.keylines())
        self.assertNotIn("NIRUX_SEND_TO_MASTERLAB", self.kb())

    def test_backup_before_write(self):
        res = keys.apply_keys()
        # One for the studio keys, one for the nanoKONTROL2 layout after them.
        self.assertEqual(len(res.backups), 2)
        b = Path(sorted(res.backups)[0])
        self.assertEqual(b.parent, self.res)
        self.assertRegex(b.name, r"^reaper-kb\.ini\.reaper-suite-keys-\d{8}-\d{6}\.bak$")
        self.assertEqual(b.read_text(), OWNER_KB)

    def test_missing_kb_is_created(self):
        (self.res / "reaper-kb.ini").unlink()
        res = keys.apply_keys()
        self.assertEqual(res.code, 0)
        self.assertIn("KEY 1 69 _4fbf38c97317e54060e57b70707b278a 0", self.keylines())
        self.assertIn('"4fbf38c97317e54060e57b70707b278a" "Custom: REC: DEL & REC AGAIN" 40668 1013', self.kb())

    def test_reaper_rewrite_is_understood(self):
        # REAPER rewrites the file with its own comments and order; status
        # and off still recognise our lines.
        keys.apply_keys()
        text = self.kb().replace("\t\t # Main : Shift+E : OVERRIDE DEFAULT : Custom: REC: SAVE & REC AGAIN",
                                 "\t\t # Main : Shift+E : something REAPER wrote")
        lines = text.splitlines(keepends=True)
        (self.res / "reaper-kb.ini").write_text("".join(sorted(lines)))
        st = keys.key_status(self.res)
        self.assertEqual(next(r for r in st["keys"] if r["key"] == "Shift+E")["status"], "set")
        keys.keys_off()
        self.assertNotIn(keys.SAVE_RETAKE_ID, self.kb())


class Running(Base):
    def test_running_reaper_defers_and_writes_nothing(self):
        res = keys.apply_keys(running=True)
        self.assertEqual(res.code, keys.EXIT_REAPER_RUNNING)
        self.assertEqual(res.deferred, [str(self.res)])
        self.assertEqual(self.kb(), OWNER_KB)
        self.assertFalse((self.state / keys.STATE_FILE).exists())
        # Next run with REAPER closed applies.
        self.assertEqual(keys.apply_keys(running=False).code, 0)
        self.assertIn(keys.SAVE_RETAKE_ID, self.kb())

    def test_off_waits_for_reaper(self):
        keys.apply_keys()
        before = self.kb()
        self.assertEqual(keys.keys_off(running=True).code, keys.EXIT_REAPER_RUNNING)
        self.assertEqual(self.kb(), before)

    def test_cli_exit_code_while_running(self):
        env = dict(os.environ, REAPER_SUITE_REAPER_RUNNING="1", REAPER_SUITE_STATE=str(self.state))
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), "--keys", "apply", "--json"],
                           env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, keys.EXIT_REAPER_RUNNING, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["deferred"], [str(self.res.resolve())])
        self.assertEqual(self.kb(), OWNER_KB)


class OffAndStatus(Base):
    def test_off_removes_only_ours(self):
        keys.apply_keys()
        res = keys.keys_off()
        self.assertEqual(res.code, 0)
        self.assertEqual(self.kb(), OWNER_KB)    # the owner's E, Alt+E, C and ACTs stay
        st = keys.key_status(self.res)
        self.assertTrue(st["off"])
        # Off stays off through later updates ...
        self.assertEqual(keys.apply_keys().done, [])
        self.assertEqual(self.kb(), OWNER_KB)
        # ... until on.
        keys.keys_on()
        self.assertIn(keys.SAVE_RETAKE_ID, self.kb())

    def test_status_lists_set_and_skipped(self):
        st0 = keys.key_status(self.res)
        self.assertTrue(st0["due"])
        rows = {r["key"]: r["status"] for r in st0["keys"]}
        self.assertEqual(rows["E"], "set")          # the owner's own
        self.assertEqual(rows["Shift+E"], "not set")
        keys.apply_keys()
        st = keys.status("test")
        self.assertEqual(st["keys_version"], keys.KEYS_VERSION)
        rows = {r["key"]: r["status"] for r in st["dirs"][0]["keys"]}
        self.assertEqual(rows["Shift+E"], "set")
        self.assertEqual(rows["Ctrl+Alt+C"], "set")
        self.assertTrue(rows["R"].startswith("skipped"))
        self.assertFalse(st["pending"])

    def test_status_table_columns_line_up(self):
        keys.apply_keys()
        rows = keys.status("test")["dirs"][0]["keys"]
        lines = keys.key_rows_text(rows)
        self.assertEqual(len(lines), len(rows))
        # Every action and every status starts in the same column, the
        # Ctrl+Alt+C row included (it was pushed out by its long key).
        acts = {line.index(r["action"], 6 + len(r["key"])) for line, r in zip(lines, rows)}
        stats = {line.rindex(r["status"]) for line, r in zip(lines, rows)}
        self.assertEqual(len(acts), 1, lines)
        self.assertEqual(len(stats), 1, lines)
        self.assertTrue(all(line.startswith("      ") for line in lines))

    def test_cli_status_text(self):
        env = dict(os.environ, REAPER_SUITE_STATE=str(self.state))
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), "--keys", "status"],
                           env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [x for x in r.stdout.splitlines() if x.startswith("      ")]
        starts = {re.match(r"      \S+\s+", x).end() for x in rows}
        self.assertGreater(len(rows), 5, r.stdout)
        self.assertEqual(len(starts), 1, r.stdout)

    def test_cli_status_json(self):
        env = dict(os.environ, REAPER_SUITE_STATE=str(self.state))
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), "--keys", "status", "--json"],
                           env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["keys_version"], keys.KEYS_VERSION)
        self.assertEqual(data["exit_codes"]["reaper_running"], 75)
        self.assertEqual(self.kb(), OWNER_KB)    # status only reads


class Versions(Base):
    def test_once_per_version_then_only_new_keys(self):
        keys.apply_keys()
        # The owner removes Shift+C in REAPER: the same version does not put it back.
        text = "".join(x for x in self.kb().splitlines(keepends=True) if not x.startswith("KEY 5 67 "))
        (self.res / "reaper-kb.ini").write_text(text)
        self.assertEqual(keys.apply_keys().done, [])
        self.assertNotIn("KEY 5 67 _NIRUX_TOGGLE_COUNTIN 0", self.keylines())
        # Version 2 adds one key: only that one is written.
        newer = keys.Key("Shift+M", 5, 77, "marker", since=keys.KEYS_VERSION + 1)
        with patch.object(keys, "KEYS_VERSION", keys.KEYS_VERSION + 1), \
                patch.object(keys, "KEYS", keys.KEYS + (newer,)):
            res = keys.apply_keys()
        self.assertEqual(res.code, 0)
        self.assertIn("KEY 5 77 40157 0", self.keylines())
        self.assertNotIn("KEY 5 67 _NIRUX_TOGGLE_COUNTIN 0", self.keylines())
        state = json.loads((self.state / keys.STATE_FILE).read_text())
        self.assertEqual(state["dirs"][str(self.res)]["keys_version"], keys.KEYS_VERSION + 1)


class BothDirs(Base):
    def test_config_and_portable_dirs(self):
        portable = self.tmp / "opt" / "reaper"
        portable.mkdir(parents=True)
        (portable / "reaper.ini").write_text(REAPER_INI)   # no reaper-kb.ini yet
        with patch.dict(os.environ, {"REAPER_SUITE_RESOURCE_DIRS": f"{self.res}{os.pathsep}{portable}"}):
            dirs = keys.resource_dirs()
            self.assertEqual(len(dirs), 2)
            res = keys.apply_keys()
            self.assertEqual(res.code, 0, res.failed)
            for d in dirs:
                self.assertIn("KEY 5 69 _" + keys.SAVE_RETAKE_ID + " 0", self.keylines(d))
            st = keys.status()
            self.assertEqual(len(st["dirs"]), 2)
            keys.keys_off()
        self.assertEqual(self.kb(), OWNER_KB)
        self.assertNotIn("KEY ", self.kb(portable))


class Pedal(Base):
    LEARNED = {
        "0:1": {"msg": {"kind": "pc", "channel": 1, "number": 0},
                "replace": "KEY 192 8192 _18d2208583d720ce9c5fa55c7a010d56 0"},
        "0:2": {"msg": {"kind": "pc", "channel": 1, "number": 1}, "replace": None},
        "0:6": {"msg": {"kind": "cc", "channel": 1, "number": 80}, "replace": None},
        "1:3": {"msg": {"kind": "pc", "channel": 1, "number": 9}, "replace": None},   # already arm: present
        "A": {"msg": {"kind": "cc", "channel": 1, "number": 27}, "replace": None},
        "B": {"msg": {"kind": "cc", "channel": 2, "number": 28}, "replace": None},
    }

    def test_store_apply_reset(self):
        keys.store_learned(self.res, self.LEARNED, "FCB1010")
        data = json.loads((self.res / keys.PEDAL_FILE).read_text())
        self.assertTrue(data["pending"])
        self.assertEqual(data["slots"]["A"]["msg"]["number"], 27)
        self.assertEqual(self.kb(), OWNER_KB)          # nothing in REAPER yet
        # REAPER running: keys apply defers the pedal too.
        res = keys.apply_keys(running=True)
        self.assertEqual(res.deferred, [str(self.res)])
        res = keys.apply_pedal(self.res)
        lines = self.keylines()
        self.assertIn("KEY 192 8192 _4fbf38c97317e54060e57b70707b278a 0", lines)     # replaced, as agreed
        self.assertNotIn("KEY 192 8192 _18d2208583d720ce9c5fa55c7a010d56 0", lines)
        self.assertIn("KEY 192 8193 _18d2208583d720ce9c5fa55c7a010d56 0", lines)
        self.assertIn("KEY 176 336 40364 0", lines)                                   # CC switch: press only
        self.assertIn("KEY 176 27 _NIRUX_PEDAL_MASTER_VOLUME 0", lines)               # pedal: absolute
        self.assertIn("KEY 177 28 _NIRUX_PEDAL_METRONOME_VOLUME 0", lines)
        self.assertEqual(lines.count("KEY 192 8201 9 0"), 1)                         # already there
        self.assertTrue((self.res / "Scripts/NIRUX/NIRUX - Pedal master volume.lua").is_file())
        summ = keys.pedal_summary(self.res)
        status = {r["slot"]: r["status"] for r in summ["rows"]}
        self.assertEqual(status["0:1"], "set")
        self.assertEqual(status["A"], "set")
        self.assertEqual(status["0:3"], "not learned")
        self.assertFalse(summ["pending"])
        # Applying again changes nothing.
        before = self.kb()
        keys.store_learned(self.res, {}, "")
        keys.apply_pedal(self.res)
        self.assertEqual(sorted(self.kb().splitlines()), sorted(before.splitlines()))
        # Reset: our lines out, the owner's PC 0 back.
        keys.pedal_reset(self.res)
        self.assertEqual(sorted(keys.norm(x) for x in self.kb().splitlines()),
                         sorted(keys.norm(x) for x in OWNER_KB.splitlines()))
        self.assertFalse((self.res / keys.PEDAL_FILE).exists())

    def test_relearn_replaces_our_old_line(self):
        keys.store_learned(self.res, {"0:4": {"msg": {"kind": "pc", "channel": 3, "number": 40}, "replace": None}}, "")
        keys.apply_pedal(self.res)
        self.assertIn("KEY 194 8232 40044 0", self.keylines())
        keys.store_learned(self.res, {"0:4": {"msg": {"kind": "pc", "channel": 3, "number": 41}, "replace": None}}, "")
        keys.apply_pedal(self.res)
        self.assertNotIn("KEY 194 8232 40044 0", self.keylines())
        self.assertIn("KEY 194 8233 40044 0", self.keylines())

    def test_conflict_without_consent_keeps_yours(self):
        keys.store_learned(self.res, {"0:5": {"msg": {"kind": "pc", "channel": 1, "number": 5}, "replace": None}}, "")
        res = keys.apply_pedal(self.res)
        self.assertIn("KEY 192 8197 _4fbf38c97317e54060e57b70707b278a 0", self.keylines())
        self.assertTrue(res.skipped)

    def test_keys_off_keeps_actions_the_pedal_uses(self):
        keys.apply_keys()
        keys.store_learned(self.res, {"0:3": {"msg": {"kind": "pc", "channel": 1, "number": 2}, "replace": None}}, "")
        keys.apply_pedal(self.res)
        keys.keys_off()
        # Shift+E is gone, but the pedal still runs SAVE & REC AGAIN.
        self.assertNotIn(f"KEY 5 69 _{keys.SAVE_RETAKE_ID} 0", self.keylines())
        self.assertIn(f"KEY 192 8194 _{keys.SAVE_RETAKE_ID} 0", self.keylines())
        self.assertIn(f'"{keys.SAVE_RETAKE_ID}"', self.kb())

    def test_mapping_moves_with_shared_profile(self):
        keys.store_learned(self.res, {"A": {"msg": {"kind": "cc", "channel": 1, "number": 27}, "replace": None}}, "")
        keys.apply_pedal(self.res)
        self.assertIn(keys.PEDAL_FILE, profiles.SHARED_FILES)
        prof = self.tmp / "shared.json"
        with patch.object(profiles.core, "reaper_running", lambda: False):
            profiles.save_profile("shared", prof, root=self.res)
            other = self.tmp / "other"
            other.mkdir()
            (other / "reaper.ini").write_text(REAPER_INI)
            profiles.apply_profile(prof, root=other)
        self.assertEqual(json.loads((other / keys.PEDAL_FILE).read_text())["slots"]["A"]["msg"]["number"], 27)
        self.assertIn("KEY 176 27 _NIRUX_PEDAL_MASTER_VOLUME 0",
                      [keys.norm(x) for x in (other / "reaper-kb.ini").read_text().splitlines()])

    def test_control_input_hint(self):
        self.assertFalse(keys.control_inputs(self.res))
        (self.res / "reaper.ini").write_text("[REAPER]\nmidiins_cs=4\n")
        self.assertTrue(keys.control_inputs(self.res))

    def test_learn_slots(self):
        self.assertEqual(keys.learn_slots("0")[0], "0:1")
        self.assertEqual(len(keys.learn_slots("all")), 22)
        self.assertEqual(keys.learn_slots("exp"), ["A", "B"])
        with self.assertRaises(ValueError):
            keys.learn_slots("7")


@unittest.skipUnless(reaperalsa.available(), "no ALSA sequencer (/dev/snd/seq)")
class LearnWithVirtualMidi(Base):
    """The learn flow against a fake FCB1010: a virtual ALSA sequencer port
    that sends Program Changes, a CC switch and expression pedal sweeps."""

    def fake_board(self, name, script, start_after):
        board = reaperalsa.Sequencer(name, receive=False)

        def play():
            time.sleep(start_after)
            for delay, msg in script:
                time.sleep(delay)
                board.send(msg)
        t = threading.Thread(target=play, daemon=True)
        return board, t

    def test_learn_bank_and_pedals_in_process(self):
        M = reaperalsa.Message
        name = f"rs-test-fcb-{os.getpid()}"
        script = []
        for sw in range(10):
            if sw == 5:   # switch 6 sends a CC (127 on press, 0 on release)
                script += [(0.6, M("cc", 1, 80, 127)), (0.05, M("cc", 1, 80, 0))]
            else:
                script.append((0.6, M("pc", 1, sw)))
        for cc in (27, 28):
            script += [(0.6 if v == 0 else 0.02, M("cc", 1, cc, v)) for v in (0, 20, 40, 60, 80, 100, 127)]
        board, player = self.fake_board(name, script, 0.3)
        out = []
        with board, reaperalsa.Sequencer("rs-test-learn", receive=True) as seq:
            for p in seq.sources(name):
                seq.connect_from(p)
            player.start()
            r0 = keys.learn("0", seq=seq, dirs=[self.res], out=out.append)
            r1 = keys.learn("exp", seq=seq, dirs=[self.res], out=out.append)
            player.join(5)
        self.assertEqual(len(r0["learned"]), 10, out)
        data = keys.load_pedal(self.res)
        self.assertEqual(data["slots"]["0:2"]["msg"], {"kind": "pc", "channel": 1, "number": 1})
        self.assertEqual(data["slots"]["0:6"]["msg"], {"kind": "cc", "channel": 1, "number": 80})
        self.assertEqual(data["slots"]["A"]["msg"]["number"], 27, out)
        self.assertEqual(data["slots"]["B"]["msg"]["number"], 28, out)
        self.assertEqual(len(r1["learned"]), 2)
        # Without a terminal the owner's PC 0 binding is kept (no consent).
        self.assertIsNone(data["slots"]["0:1"].get("replace"))
        keys.apply_pedal(self.res)
        lines = self.keylines()
        self.assertIn("KEY 192 8192 _18d2208583d720ce9c5fa55c7a010d56 0", lines)   # owner's, kept
        self.assertIn("KEY 192 8193 _18d2208583d720ce9c5fa55c7a010d56 0", lines)
        self.assertIn("KEY 176 336 40364 0", lines)
        self.assertIn("KEY 176 28 _NIRUX_PEDAL_METRONOME_VOLUME 0", lines)

    def test_cli_learn_program_change_and_cc(self):
        M = reaperalsa.Message
        name = f"rs-test-cli-{os.getpid()}"
        # Bank 1 from another channel; switch 4 as a CC; a doubled press is ignored.
        script = [(0.8, M("pc", 16, 10)), (0.05, M("pc", 16, 10)), (0.6, M("pc", 16, 11)),
                  (0.6, M("pc", 16, 12)), (0.6, M("cc", 16, 64, 127)), (0.05, M("cc", 16, 64, 0))]
        script += [(0.6, M("pc", 16, n)) for n in range(14, 20)]
        board, player = self.fake_board(name, script, 1.5)
        env = dict(os.environ, REAPER_SUITE_STATE=str(self.state), REAPER_SUITE_PEDAL_PORT=name)
        with board:
            player.start()
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), "--pedal", "learn", "1"],
                               env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            player.join(5)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Learned 10", r.stdout)
        lines = self.keylines()
        self.assertIn("KEY 207 8202 40286 0", lines)                                    # bank 1 sw 1
        self.assertIn("KEY 191 320 _NIRUX_TOGGLE_INPUT_MONITORING 0", lines)           # sw 4: CC 64, mode 1
        self.assertIn("KEY 207 8211 40345 0", lines)                                    # sw 10: panic
        show = subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), "--pedal", "show", "--json"],
                              env=env, capture_output=True, text=True, timeout=60)
        data = json.loads(show.stdout)[0]
        self.assertEqual(sum(1 for r in data["rows"] if r["status"] == "set"), 10)


class PreRollDefaults(unittest.TestCase):
    """Defaults version 3: pre-roll before recording, 2 measures."""

    def changes(self, text, applied=None):
        with patch.dict(os.environ, {"HOME": tempfile.gettempdir()}):
            return {s.key: (old, new) for s, old, new in studio.pending_settings(text, applied)}

    def test_preroll_on_record_off_on_play(self):
        ch = self.changes("[REAPER]\n", applied=2)
        self.assertEqual(ch, {"preroll": (None, "2")})          # prerollmeas absent = 2 already
        ch = self.changes("[REAPER]\npreroll=1\nprerollmeas=4.00000000000000\n", applied=2)
        self.assertEqual(ch["preroll"], ("1", "2"))             # playback pre-roll off, record on
        self.assertEqual(ch["prerollmeas"], ("4.00000000000000", "2"))
        ch = self.changes("[REAPER]\npreroll=2\nprerollmeas=2.00000000000000\n", applied=2)
        self.assertEqual(ch, {})
        ch = self.changes("[REAPER]\npreroll=3\n", applied=3)  # version 3 applied: never again
        self.assertEqual(ch, {})

    def test_preroll_key_is_the_verified_toggle(self):
        k = next(k for k in keys.KEYS if k.combo == "Ctrl+Alt+C")
        self.assertEqual((k.mods, k.code), (25, 67))
        self.assertEqual(keys.ACTIONS[k.action].command, "41819")


if __name__ == "__main__":
    unittest.main()
