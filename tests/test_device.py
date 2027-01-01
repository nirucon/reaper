"""REAPER's ALSA device gone: reaper.ini switches to JACK (reaperdevice.py).
Against temporary trees only: a fake /proc/asound, a fake reaper.ini, a
temporary HOME with fake launchers, a temporary state directory."""
import contextlib
import io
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
import reaperdevice as dev  # noqa: E402

# othala on 2027-01-01: the UMC1820 went to studio, the Scarlett 4i4 stayed.
OTHALA_INI = """[REAPER]
alsa_indev=hw:UMC1820
alsa_outdev=hw:UMC1820
alsa_rtprio=10
jack_options=1
linux_audio_bits=24
linux_audio_bsize=128
linux_audio_mode=1
linux_audio_nch_in=18
linux_audio_nch_out=20
linux_audio_srate=48000

[REAPER-fxadd]
fx0=ReaComp
"""

SCARLETT_STREAM = """Focusrite Scarlett 4i4 USB at usb-0000:00:14.0-10, high speed : USB Audio

Playback:
  Status: Stop
  Interface 1
    Altset 1
    Format: S32_LE
    Channels: 4
    Endpoint: 0x01 (1 OUT) (ASYNC)

Capture:
  Status: Stop
  Interface 2
    Altset 1
    Format: S32_LE
    Channels: 6
    Endpoint: 0x82 (2 IN) (ASYNC)
"""

WEBCAM_STREAM = """BRIO 4K Stream Edition

Capture:
  Status: Stop
  Interface 5
    Altset 1
    Channels: 2
"""

HEADSET_STREAM = """RODE NT-USB

Playback:
  Interface 1
    Altset 1
    Channels: 2

Capture:
  Interface 2
    Altset 1
    Channels: 2
"""


def card(proc: Path, n: int, cid: str, long: str, stream: str | None = None, pcms=("pcm0p", "pcm0c")):
    d = proc / f"card{n}"
    d.mkdir(parents=True)
    (d / "id").write_text(cid + "\n")
    for p in pcms:
        (d / p).mkdir()
    if stream is not None:
        (d / "stream0").write_text(stream)
    (proc / cid).symlink_to(f"card{n}")
    with open(proc / "cards", "a") as f:
        f.write(f"{n:2d} [{cid:<15}]: USB-Audio - {long}\n                      {long} at usb\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rs-device-"))
        self.proc = self.tmp / "asound"
        self.proc.mkdir()
        (self.proc / "cards").write_text("")
        self.res = self.tmp / "REAPER"
        self.res.mkdir()
        self.ini = self.res / "reaper.ini"
        self.ini.write_text(OTHALA_INI)
        self.home = self.tmp / "home"
        (self.home / ".local" / "bin").mkdir(parents=True)
        self.state = self.tmp / "state"
        self.env = {"REAPER_SUITE_RESOURCE_DIRS": str(self.res), "HOME": str(self.home),
                    "REAPER_SUITE_PROC_ASOUND": str(self.proc), "REAPER_SUITE_REAPER_RUNNING": "0",
                    "REAPER_SUITE_STATE": str(self.state)}
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ, self.env))
        os.environ.pop(dev.OPT_OUT_ENV, None)
        os.environ.pop("DISPLAY", None)
        os.environ.pop("WAYLAND_DISPLAY", None)
        self.stack.enter_context(patch.object(core, "STATE_DIR", self.state))

    def tearDown(self):
        self.stack.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def othala_cards(self):
        card(self.proc, 0, "PCH", "HDA Intel PCH", None, ("pcm0p", "pcm0c"))
        card(self.proc, 1, "Edition", "BRIO 4K Stream Edition", WEBCAM_STREAM, ("pcm0c",))
        card(self.proc, 3, "M3", "MPK mini 3", None, ())
        card(self.proc, 4, "USB", "Scarlett 4i4 USB", SCARLETT_STREAM)
        card(self.proc, 6, "NTUSB", "RODE NT-USB", HEADSET_STREAM)


class Names(Base):
    def test_alsa_names(self):
        self.assertEqual(dev.parse_alsa_name("hw:UMC1820"), ("UMC1820", None))
        self.assertEqual(dev.parse_alsa_name("hw:1,0"), ("1", "0"))
        self.assertEqual(dev.parse_alsa_name("plughw:CARD=USB,DEV=0"), ("USB", "0"))
        self.assertEqual(dev.parse_alsa_name("front:CARD=USB,DEV=0"), ("USB", "0"))
        for virtual in ("", "default", "pipewire", "pulse", None, "weird name", "hw:", "hw:CARD=a b"):
            self.assertIsNone(dev.parse_alsa_name(virtual), virtual)

    def test_presence(self):
        self.othala_cards()
        self.assertTrue(dev.device_present("hw:CARD=USB,DEV=0", self.proc))
        self.assertTrue(dev.device_present("hw:4", self.proc))
        self.assertTrue(dev.device_present("hw:usb", self.proc))      # case
        self.assertFalse(dev.device_present("hw:UMC1820", self.proc))
        self.assertFalse(dev.device_present("hw:9,0", self.proc))
        self.assertFalse(dev.device_present("hw:CARD=USB,DEV=3", self.proc))  # no such device
        self.assertIsNone(dev.device_present("default", self.proc))
        self.assertIsNone(dev.device_present("hw:USB", self.tmp / "no-proc"))

    def test_the_interface_is_the_card_with_most_channels_both_ways(self):
        self.othala_cards()
        i = dev.connected_interface(self.proc)
        self.assertEqual((i.card, i.nch_in, i.nch_out), ("USB", 6, 4))
        self.assertEqual(i.name, "Scarlett 4i4 USB")

    def test_two_equal_interfaces_are_not_guessed(self):
        card(self.proc, 1, "A", "A", HEADSET_STREAM)
        card(self.proc, 2, "B", "B", HEADSET_STREAM)
        self.assertIsNone(dev.connected_interface(self.proc))


class Plans(Base):
    def test_gone_device_plans_jack_with_the_interface_channels(self):
        self.othala_cards()
        p = dev.plan(OTHALA_INI, self.proc)
        self.assertEqual(p.state, "gone")
        self.assertEqual(p.missing, ["hw:UMC1820"])
        self.assertEqual(p.changes, {"linux_audio_mode": "0", "linux_audio_nch_in": "6",
                                     "linux_audio_nch_out": "4"})

    def test_present_device_is_left_alone(self):
        self.othala_cards()
        ini = OTHALA_INI.replace("hw:UMC1820", "hw:CARD=USB,DEV=0")
        self.assertEqual(dev.plan(ini, self.proc).state, "alsa-ok")
        # One of two present: REAPER's own choice stays.
        ini = OTHALA_INI.replace("alsa_outdev=hw:UMC1820", "alsa_outdev=hw:USB")
        self.assertEqual(dev.plan(ini, self.proc).state, "alsa-ok")

    def test_jack_and_virtual_names_are_left_alone(self):
        self.othala_cards()
        self.assertEqual(dev.plan(OTHALA_INI.replace("linux_audio_mode=1", "linux_audio_mode=0"),
                                  self.proc).state, "jack")
        self.assertEqual(dev.plan(OTHALA_INI.replace("linux_audio_mode=1", "linux_audio_mode=2"),
                                  self.proc).state, "other")
        ini = OTHALA_INI.replace("alsa_indev=hw:UMC1820", "alsa_indev=default")
        self.assertEqual(dev.plan(ini, self.proc).state, "unknown")
        ini = "[REAPER]\nlinux_audio_mode=1\n"
        self.assertEqual(dev.plan(ini, self.proc).state, "unknown")

    def test_no_interface_keeps_the_channel_counts(self):
        card(self.proc, 0, "PCH", "HDA Intel PCH")
        p = dev.plan(OTHALA_INI, self.proc)
        self.assertEqual(p.changes, {"linux_audio_mode": "0"})


class Switch(Base):
    def test_switch_writes_a_backup_and_only_the_three_keys(self):
        self.othala_cards()
        res = dev.switch(stamp="20270101-120000")
        self.assertEqual(res.failed, [])
        self.assertEqual(len(res.notices), 1)
        self.assertIn("hw:UMC1820 is gone, switched REAPER to JACK", res.notices[0])
        self.assertIn("6 in / 4 out", res.notices[0])
        self.assertNotIn("\n", res.notices[0])
        text = self.ini.read_text()
        self.assertIn("linux_audio_mode=0\n", text)
        self.assertIn("linux_audio_nch_in=6\n", text)
        self.assertIn("linux_audio_nch_out=4\n", text)
        self.assertIn("alsa_indev=hw:UMC1820\n", text)   # kept, to switch back
        backup = self.res / "reaper.ini.before-jack-20270101-120000"
        self.assertEqual(backup.read_text(), OTHALA_INI)
        diff = [line for line in text.splitlines() if line not in OTHALA_INI.splitlines()]
        self.assertEqual(sorted(diff), ["linux_audio_mode=0", "linux_audio_nch_in=6", "linux_audio_nch_out=4"])
        # Again: nothing (already JACK), and a second backup never appears.
        res = dev.switch(stamp="20270101-120001")
        self.assertEqual(res.notices, [])
        self.assertEqual(len(list(self.res.glob("reaper.ini.before-jack-*"))), 1)

    def test_never_while_reaper_runs(self):
        self.othala_cards()
        res = dev.switch(running=True)
        self.assertEqual(res.notices, [])
        self.assertIn("REAPER is running", res.skipped[0])
        self.assertEqual(self.ini.read_text(), OTHALA_INI)

    def test_never_when_the_device_is_there(self):
        self.othala_cards()
        card(self.proc, 7, "UMC1820", "UMC1820", SCARLETT_STREAM)
        res = dev.switch()
        self.assertEqual(res.notices, [])
        self.assertEqual(self.ini.read_text(), OTHALA_INI)

    def test_off_by_state_and_by_environment(self):
        self.othala_cards()
        dev.save_state({"off": True})
        self.assertIn("turned off", dev.switch().skipped[0])
        self.assertEqual(self.ini.read_text(), OTHALA_INI)
        dev.save_state({"off": False})
        with patch.dict(os.environ, {dev.OPT_OUT_ENV: "1"}):
            self.assertIn("turned off", dev.switch().skipped[0])
        self.assertEqual(self.ini.read_text(), OTHALA_INI)


REAPER_DAW = """#!/usr/bin/env bash
# REAPER with yabridge's own Wine.
set -e
export PIPEWIRE_LATENCY="${PIPEWIRE_LATENCY:-128/48000}"
cmd=("$HOME/yb-env")

exec "${cmd[@]}" /opt/REAPER/reaper "$@"
"""


class Launchers(Base):
    def launcher(self, name="reaper-daw", text=REAPER_DAW):
        p = self.home / ".local" / "bin" / name
        p.write_text(text)
        p.chmod(0o755)
        return p

    def test_the_block_goes_before_exec_once_and_comes_out_again(self):
        p = self.launcher()
        self.assertEqual(dev.hook_state(p), "off")
        done = dev.install_hooks()
        self.assertEqual(len(done), 1)
        text = p.read_text()
        self.assertEqual(text.count(dev.HOOK_BEGIN), 1)
        self.assertLess(text.index(dev.HOOK_BEGIN), text.index('exec "${cmd[@]}"'))
        self.assertEqual((p.parent / "reaper-daw.before-reaper-suite").read_text(), REAPER_DAW)
        self.assertEqual(dev.hook_state(p), "on")
        self.assertEqual(dev.install_hooks(), [])           # nothing new
        self.assertEqual(p.read_text(), text)
        self.assertTrue(os.access(p, os.X_OK))
        subprocess.run(["bash", "-n", str(p)], check=True)
        dev.remove_hooks()
        self.assertEqual(p.read_text(), REAPER_DAW)

    def test_a_symlink_and_a_foreign_reaper_are_left_alone(self):
        target = self.launcher()
        (self.home / ".local" / "bin" / "reaper").symlink_to(target)
        foreign = self.launcher("reaper-other", "#!/bin/sh\nexec /opt/REAPER/reaper\n")
        dev.install_hooks()
        self.assertNotIn(dev.HOOK_BEGIN, foreign.read_text())
        self.assertEqual([p.name for p in dev.launcher_paths()], ["reaper-daw"])
        # reaper-suite's own launcher gets it.
        (self.home / ".local" / "bin" / "reaper").unlink()
        own = self.launcher("reaper", "#!/bin/sh\n" + core.SHIM_MARK + "\nexec pw-jack /opt/REAPER/reaper \"$@\"\n")
        dev.install_hooks()
        self.assertIn(dev.HOOK_BEGIN, own.read_text())

    def test_the_launcher_runs_the_check_and_reaper_starts_anyway(self):
        """The real block in a real shell: a fake reaper-suite that fails
        still lets the launcher reach its exec."""
        self.launcher(text="#!/usr/bin/env bash\nset -e\nexec echo REAPER-STARTED\n")
        dev.install_hooks()
        suite = self.home / ".local" / "bin" / "reaper-suite"
        log = self.tmp / "suite.log"
        suite.write_text(f"#!/bin/sh\necho \"$*\" >> {log}\nexit 3\n")
        suite.chmod(0o755)
        out = subprocess.run([str(self.home / ".local" / "bin" / "reaper-daw")], capture_output=True,
                             text=True, env=dict(os.environ, HOME=str(self.home)), check=True)
        self.assertEqual(out.stdout.strip(), "REAPER-STARTED")
        self.assertEqual(log.read_text().strip(), "--audio-device launch")


class Cli(Base):
    def suite(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), *args],
                              capture_output=True, text=True, env=dict(os.environ))

    def test_launch_switches_with_one_line_and_exits_zero(self):
        self.othala_cards()
        r = self.suite("--audio-device", "launch")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [line for line in r.stderr.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertIn("switched REAPER to JACK", lines[0])
        self.assertIn("linux_audio_mode=0", self.ini.read_text())

    def test_launch_never_fails_and_never_switches_while_running(self):
        self.othala_cards()
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "reaper-suite.py"), "--audio-device", "launch"],
                           capture_output=True, text=True,
                           env=dict(os.environ, REAPER_SUITE_REAPER_RUNNING="1"))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.ini.read_text(), OTHALA_INI)
        (self.res / "reaper.ini").write_text("[REAPER]\n[REAPER]\nlinux_audio_mode=1\n")
        self.assertEqual(self.suite("--audio-device", "launch").returncode, 0)

    def test_status_json_changes_nothing(self):
        self.othala_cards()
        r = self.suite("--audio-device", "status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        st = json.loads(r.stdout)
        self.assertEqual(st["dirs"][0]["state"], "gone")
        self.assertEqual(st["interface"]["nch_in"], 6)
        self.assertEqual(self.ini.read_text(), OTHALA_INI)
        r = self.suite("--audio-device")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("GONE", r.stdout)

    def test_off_and_on(self):
        self.othala_cards()
        self.assertEqual(self.suite("--audio-device", "off").returncode, 0)
        self.suite("--audio-device", "launch")
        self.assertEqual(self.ini.read_text(), OTHALA_INI)
        self.assertEqual(self.suite("--audio-device", "on").returncode, 0)
        r = self.suite("--audio-device", "apply", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("linux_audio_mode=0", self.ini.read_text())


if __name__ == "__main__":
    unittest.main()
