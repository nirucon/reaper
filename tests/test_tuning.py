"""The realtime tuning against fake system roots.

Nothing here touches the machine the tests run on: every system path is read
from and written to a temporary tree (REAPER_SUITE_ROOT), root work goes
through a fake that records the commands, and subprocess is blocked.
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reaperlib as core  # noqa: E402

USER = "tester"


class FakeOps:
    """Root work in the fake tree: writes go there, commands are recorded."""

    def __init__(self, root: Path, *, can: bool = True, fail: tuple[str, ...] = ()):
        self.root = root
        self.can = can
        self.fail = fail
        self.cmds: list[list[str]] = []
        self.writes: list[Path] = []

    def can_root(self) -> bool:
        return self.can

    def _inside(self, path: Path) -> Path:
        path = Path(path)
        assert str(path).startswith(str(self.root)), f"outside the fake root: {path}"
        return path

    def run(self, cmd, *, show=False) -> int:
        self.cmds.append(list(cmd))
        name = Path(cmd[0]).name
        if name in self.fail:
            return 1
        if name == "usermod":
            group, user = cmd[2], cmd[3]
            path = self.root / "etc/group"
            lines = []
            for line in path.read_text().splitlines():
                fields = line.split(":")
                if fields[0] == group:
                    members = [m for m in fields[3].split(",") if m]
                    if user not in members:
                        members.append(user)
                    fields[3] = ",".join(members)
                lines.append(":".join(fields))
            path.write_text("\n".join(lines) + "\n")
        if name == "pacman" and "realtime-privileges" in cmd:
            with (self.root / "etc/group").open("a") as fh:
                fh.write("realtime:x:977:\n")
        if name == "sh" and cmd[1] == "-c":
            self._inside(Path(cmd[-1])).write_text("on\n")
        return 0

    def write(self, path, content, mode="0644") -> bool:
        path = self._inside(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        self.writes.append(path)
        return True

    def backup(self, path):
        path = Path(path)
        if not path.exists():
            return None
        backup = path.with_name(path.name + ".bak.test")
        shutil.copy2(path, backup)
        return backup

    def restore(self, backup, path) -> bool:
        shutil.copy2(backup, path)
        return True


def _no_subprocess(*args, **kwargs):
    raise AssertionError(f"a real command was run: {args}")


class FakeSystem(unittest.TestCase):
    """A fake root shaped like one of the three distros."""

    distro = core.Distro("debian", "Debian 13")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "root"
        self.home = Path(self.tmp.name) / "home"
        self.state = Path(self.tmp.name) / "state"
        for d in ("etc/security/limits.d", "etc/pam.d", "proc/1", "sys/class/power_supply",
                  "sys/devices/system/cpu/cpu0/cpufreq", "sys/bus/usb/devices", "proc/sys/vm",
                  "usr/libexec"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.write("etc/group", f"root:x:0:\naudio:x:29:{USER}\nusers:x:100:\n")
        self.write("etc/security/limits.d/25-pw-rlimits.conf",
                   "@pipewire - rtprio 95\n@pipewire - memlock 4194304\n")
        self.write("etc/pam.d/greetd", "@include login\n")
        self.write("etc/pam.d/login", "session    required   pam_limits.so\n@include common-session\n")
        self.write("etc/pam.d/common-session", "session required pam_unix.so\n")
        self.write("proc/1/comm", "systemd\n")
        self.write("proc/cmdline", "BOOT_IMAGE=/vmlinuz ro quiet splash\n")
        self.write("proc/sys/vm/swappiness", "60\n")
        self.write("sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "powersave\n")
        self.write("sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors",
                   "performance powersave\n")
        self.usb("3-6", "1.0", "01", "RODE NT-USB", "auto")
        self.usb("3-4", "1.0", "0e", "Webcam", "auto")
        self.pipewire(policy=0)
        self.ppd = True
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {"REAPER_SUITE_ROOT": str(self.root)}).start()
        patch.object(core, "STATE_DIR", self.state).start()
        patch.object(core, "PIPEWIRE_USER_CONF", self.home / ".config/pipewire/pipewire.conf.d").start()
        patch.object(core, "user_name", return_value=USER).start()
        patch.object(core, "user_groups", side_effect=lambda: {"users", "audio"} & self.session).start()
        self.session = {"users", "audio"}
        self.rlimits = (0, 8192)
        patch.object(core, "session_rlimits", side_effect=lambda: self.rlimits).start()
        patch.object(core, "have", side_effect=self.fake_have).start()
        patch.object(core, "find_program", side_effect=self.fake_find).start()
        self.kconfig = "CONFIG_PREEMPT_VOLUNTARY=y\nCONFIG_PREEMPT_DYNAMIC=y\n"
        patch.object(core, "kernel_config_text", side_effect=lambda: self.kconfig).start()
        patch.object(core, "run", side_effect=_no_subprocess).start()
        patch.object(core.subprocess, "run", side_effect=_no_subprocess).start()

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def usb(self, dev, iface, cls, product, control):
        base = self.root / "sys/bus/usb/devices"
        self.write(f"sys/bus/usb/devices/{dev}:{iface}/bInterfaceClass", cls + "\n")
        self.write(f"sys/bus/usb/devices/{dev}/product", product + "\n")
        self.write(f"sys/bus/usb/devices/{dev}/power/control", control + "\n")
        return base / dev

    def pipewire(self, *, policy: int, pid: int = 4242):
        uid = os.getuid()
        self.write(f"proc/{pid}/comm", "pipewire\n")
        self.write(f"proc/{pid}/status", f"Name:\tpipewire\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
        rest = ["S"] + ["0"] * 36 + ["88" if policy else "0", str(policy)] + ["0"] * 10
        self.write(f"proc/{pid}/task/{pid}/comm", "pipewire\n")
        self.write(f"proc/{pid}/task/{pid}/stat", f"{pid} (pipewire) " + " ".join(["S"] + ["0"] * 48) + "\n")
        # A thread name with a space and a ')' must not shift the fields.
        self.write(f"proc/{pid}/task/{pid + 1}/comm", "data-loop.0\n")
        self.write(f"proc/{pid}/task/{pid + 1}/stat",
                   f"{pid + 1} (data loop) 0) " + " ".join(rest) + "\n")

    def fake_have(self, name):
        if name == "powerprofilesctl":
            return "/usr/bin/powerprofilesctl" if self.ppd else None
        if name in ("pipewire", "chrt", "taskset"):
            return f"/usr/bin/{name}"
        return None

    def fake_find(self, *names):
        for name in names:
            if name in ("update-grub",) and (self.root / "etc/default/grub").exists():
                return "/usr/sbin/update-grub"
        return None

    def tune(self, ops=None, **kw):
        ops = ops or FakeOps(self.root)
        return core.tune(self.distro, ops=ops, **kw), ops

    def item(self, key):
        return next(f for f in core.audio_diagnostics() if f.key == key)


class DebianTuning(FakeSystem):
    def test_tunes_once_and_then_changes_nothing(self):
        res, ops = self.tune()
        self.assertTrue(res.ok, res.failed)
        limits = self.root / "etc/security/limits.d/99-reaper-suite.conf"
        self.assertEqual(limits.read_text(), core.LIMITS_CONTENT)
        self.assertIn(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y",
                       "--no-install-recommends", "rtkit"], ops.cmds)
        self.assertEqual((self.root / "etc/udev/rules.d/90-reaper-suite-usb-audio.rules").read_text(),
                         core.USB_AUDIO_RULE_CONTENT)
        self.assertEqual((self.root / "sys/bus/usb/devices/3-6/power/control").read_text(), "on\n")
        self.assertEqual((self.root / "sys/bus/usb/devices/3-4/power/control").read_text(), "auto\n",
                         "only audio-class devices are kept awake")
        self.assertIn("vm.swappiness = 10", (self.root / "etc/sysctl.d/99-reaper-suite.conf").read_text())
        profile = core.PIPEWIRE_USER_CONF / core.PIPEWIRE_DAW_FILE
        self.assertIn("default.clock.quantum       = 1024", profile.read_text())
        self.assertTrue(res.needs_relogin, "the limits apply at the next login")
        self.assertFalse(res.needs_reboot)
        # power-profiles-daemon is there: no governor service of ours.
        self.assertFalse((self.root / "etc/systemd/system/reaper-performance.service").exists())
        self.assertTrue(any("power-profiles-daemon" in s for s in res.skipped))
        # The bootloader is never touched without --kernel.
        self.assertFalse(any("grub" in " ".join(c) for c in ops.cmds))
        self.assertTrue(any("kernel options left alone" in s for s in res.skipped))
        state = json.loads((self.state / "tuning.json").read_text())
        self.assertEqual(state["tuning_version"], core.TUNING_VERSION)

        # Second run: everything is in place, so no root work at all.
        (self.root / "usr/libexec/rtkit-daemon").write_text("")
        self.write("proc/sys/vm/swappiness", "10\n")
        again = FakeOps(self.root, can=False)
        res2, _ = self.tune(again)
        self.assertTrue(res2.ok, res2.failed)
        self.assertEqual(again.cmds, [])
        self.assertEqual(again.writes, [])

    def test_status_reports_relogin_until_the_session_has_the_limits(self):
        self.tune()
        status = core.tune_status("1.1.0")
        self.assertEqual(status["format"], 1)
        self.assertTrue(status["needs_relogin"])
        self.assertFalse(status["realtime"]["usable"])
        self.assertEqual(status["realtime"]["via"], "none")
        limits = next(i for i in status["items"] if i["key"] == "limits")
        self.assertTrue(limits["ok"])
        self.assertEqual(limits["needs"], "relogin")
        # After the login: the session has rtprio 95 and PipeWire runs realtime.
        self.rlimits = (95, -1)
        self.pipewire(policy=1)
        status = core.tune_status("1.1.0")
        self.assertTrue(status["realtime"]["usable"])
        self.assertEqual(status["realtime"]["via"], "limits")
        self.assertTrue(status["realtime"]["pipewire_rt"])
        self.assertEqual(status["realtime"]["memlock_kib"], -1)
        self.assertFalse(status["needs_relogin"])

    def test_rtkit_alone_is_reported_as_partial(self):
        self.pipewire(policy=2)
        rt = core.realtime_status()
        self.assertEqual(rt["via"], "rtkit")
        self.assertTrue(rt["usable"])
        self.assertFalse(self.item("rt-usable").ok, "REAPER's own threads still need the limits")

    def test_existing_rules_and_profiles_are_respected(self):
        self.write("etc/security/limits.d/95-daw-audio.conf",
                   "@audio - rtprio 95\n@audio - memlock unlimited\n")
        own = core.PIPEWIRE_USER_CONF / "90-lynx.conf"
        own.parent.mkdir(parents=True)
        own.write_text("context.properties = {\n    default.clock.quantum = 1024\n}\n")
        res, ops = self.tune()
        self.assertTrue(res.ok)
        self.assertFalse((self.root / "etc/security/limits.d/99-reaper-suite.conf").exists())
        self.assertFalse((core.PIPEWIRE_USER_CONF / core.PIPEWIRE_DAW_FILE).exists())
        self.assertTrue(any("90-lynx.conf kept" in s for s in res.skipped))

    def test_the_old_low_latency_profile_is_replaced(self):
        old = core.PIPEWIRE_USER_CONF / core.PIPEWIRE_DAW_FILE
        old.parent.mkdir(parents=True)
        old.write_text(core._OLD_PIPEWIRE_MARK + "\ncontext.properties = {\n"
                       "    default.clock.quantum       = 256\n}\n")
        self.assertFalse(self.item("pw-conf").ok)
        self.tune()
        self.assertEqual(old.read_text(), core.PIPEWIRE_DAW_CONF)
        self.assertTrue(self.item("pw-conf").ok)

    def test_without_a_password_nothing_is_tried(self):
        ops = FakeOps(self.root, can=False)
        res, _ = self.tune(ops)
        self.assertFalse(res.ok)
        self.assertIn("root access", res.failed[0])
        self.assertEqual(ops.cmds, [])
        self.assertFalse((self.root / "etc/security/limits.d/99-reaper-suite.conf").exists())
        self.assertFalse((self.state / "tuning.json").exists(), "NIRUX tries again next time")

    def test_pam_follows_includes(self):
        self.assertTrue(self.item("pam-limits").ok)
        self.write("etc/pam.d/login", "@include common-session\n")
        item = self.item("pam-limits")
        self.assertFalse(item.ok)
        self.assertIn("greetd", item.detail)
        res, _ = self.tune()
        self.assertTrue(res.ok, "a PAM note is not a failure")
        self.assertTrue(any("pam_limits" in n for n in res.notes))

    def test_a_user_not_yet_in_audio_is_added(self):
        self.write("etc/group", "root:x:0:\naudio:x:29:\nusers:x:100:tester\n")
        self.session = {"users"}
        res, ops = self.tune()
        self.assertIn(["usermod", "-aG", "audio", USER], ops.cmds)
        self.assertTrue(res.needs_relogin)
        item = self.item("group")
        self.assertFalse(item.ok)
        self.assertEqual(item.needs, "relogin")


class KernelOptions(FakeSystem):
    def setUp(self):
        super().setUp()
        self.grub = self.write("etc/default/grub",
                               'GRUB_DEFAULT=0\nGRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\n'
                               'GRUB_CMDLINE_LINUX=""\n')

    def test_kernel_options_only_with_kernel(self):
        res, ops = self.tune(kernel=True)
        self.assertTrue(res.ok, res.failed)
        self.assertIn('GRUB_CMDLINE_LINUX_DEFAULT="quiet splash threadirqs preempt=full"',
                      self.grub.read_text())
        self.assertIn(["/usr/sbin/update-grub"], ops.cmds)
        self.assertTrue(res.needs_reboot)
        self.assertEqual(self.item("threadirqs").needs, "reboot")
        # Idempotent: a second run leaves the file alone.
        before = self.grub.read_text()
        res2, ops2 = self.tune(kernel=True)
        self.assertEqual(self.grub.read_text(), before)
        self.assertNotIn(["/usr/sbin/update-grub"], ops2.cmds)

    def test_a_failing_update_grub_puts_the_old_file_back(self):
        before = self.grub.read_text()
        res, _ = self.tune(FakeOps(self.root, fail=("update-grub",)), kernel=True)
        self.assertFalse(res.ok)
        self.assertEqual(self.grub.read_text(), before)
        self.assertTrue(any("put back" in f for f in res.failed))

    def test_preempt_full_needs_a_dynamic_kernel(self):
        self.kconfig = "CONFIG_PREEMPT_VOLUNTARY=y\n"
        res, _ = self.tune(kernel=True)
        text = self.grub.read_text()
        self.assertIn("threadirqs", text)
        self.assertNotIn("preempt=full", text)
        self.assertFalse(self.item("preempt").fixable)

    def test_tokens_already_running_are_not_added(self):
        self.write("proc/cmdline", "ro quiet threadirqs preempt=full\n")
        res, ops = self.tune(kernel=True)
        self.assertNotIn("threadirqs", self.grub.read_text())
        self.assertNotIn(["/usr/sbin/update-grub"], ops.cmds)


class VoidTuning(FakeSystem):
    distro = core.Distro("void", "Void Linux")

    def setUp(self):
        super().setUp()
        self.write("proc/1/comm", "runit\n")
        self.write("etc/group", f"root:x:0:\naudio:x:12:{USER}\n_pipewire:x:994:\n")
        (self.root / "etc/pam.d/greetd").write_text(
            "auth include system-local-login\nsession include system-local-login\n")
        self.write("etc/pam.d/system-local-login", "session include system-login\n")
        self.write("etc/pam.d/system-login", "session optional pam_loginuid.so\nsession include system-auth\n")
        self.write("etc/pam.d/system-auth", "session required pam_limits.so\nsession required pam_unix.so\n")
        (self.root / "etc/pam.d/login").write_text("session include system-local-login\n")
        self.write("usr/libexec/rtkit-daemon", "")

    def test_void_gets_limits_and_a_runit_governor_without_ppd(self):
        self.ppd = False
        self.assertTrue(self.item("pam-limits").ok)
        res, ops = self.tune()
        self.assertTrue(res.ok, res.failed)
        self.assertNotIn("realtime", " ".join(" ".join(c) for c in ops.cmds),
                         "Void has no realtime group; audio is enough")
        self.assertFalse(any(c[0] == "xbps-install" for c in ops.cmds), "rtkit is installed")
        run = self.root / "etc/sv/reaper-governor/run"
        self.assertIn("reaper-suite-governor", run.read_text())
        script = (self.root / "usr/local/libexec/reaper-suite-governor").read_text()
        self.assertIn('set_all "$prev"', script, "the old governor comes back, never powersave")
        self.assertIn(["ln", "-sfn", str(self.root / "etc/sv/reaper-governor"),
                       str(self.root / "var/service/reaper-governor")], ops.cmds)
        self.assertTrue(any("runit" in d for d in res.done))

    def test_void_with_ppd_leaves_the_governor_alone(self):
        res, ops = self.tune()
        self.assertFalse((self.root / "etc/sv/reaper-governor").exists())


class ArchTuning(FakeSystem):
    distro = core.Distro("arch", "Arch Linux")

    def test_arch_gets_realtime_privileges_and_the_group(self):
        res, ops = self.tune()
        self.assertTrue(res.ok, res.failed)
        self.assertIn(["pacman", "-S", "--needed", "--noconfirm", "rtkit", "realtime-privileges"], ops.cmds)
        self.assertIn(["usermod", "-aG", "realtime", USER], ops.cmds)
        self.assertTrue(res.needs_relogin)


class Cli(FakeSystem):
    def load(self):
        path = Path(__file__).resolve().parents[1] / "scripts" / "reaper-suite.py"
        spec = importlib.util.spec_from_file_location("reaper_suite_cli", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_tune_status_json_is_offline_and_complete(self):
        cli = self.load()
        with patch.object(core, "http_get", side_effect=AssertionError("network")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["--tune-status", "--json"]), 0)
        data = json.loads(out.getvalue())
        for key in ("format", "version", "tuning_version", "distro", "laptop", "init", "realtime",
                    "items", "missing", "needs_relogin", "needs_reboot", "applied", "tune_command"):
            self.assertIn(key, data)
        for key in ("usable", "via", "rtprio", "memlock_kib", "rtkit", "pipewire_rt", "groups"):
            self.assertIn(key, data["realtime"])
        keys = {i["key"] for i in data["items"]}
        self.assertTrue({"group", "limits", "pam-limits", "rtkit", "pipewire-rt", "pw-conf",
                         "governor", "usb-audio", "threadirqs", "preempt", "rt-usable"} <= keys)
        self.assertEqual(data["tune_command"], ["reaper-suite", "--tune"])

    def test_tune_yes_never_asks_and_skips_the_kernel(self):
        cli = self.load()
        self.write("etc/default/grub", 'GRUB_CMDLINE_LINUX_DEFAULT="quiet"\n')
        ops = FakeOps(self.root)
        with patch.object(core, "SystemOps", return_value=ops), \
                patch.object(cli.tui, "confirm", side_effect=AssertionError("asked")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli.main(["--tune", "--yes", "--json"])
        self.assertEqual(rc, 0, out.getvalue())
        result = json.loads(out.getvalue())
        self.assertTrue(result["ok"])
        self.assertTrue(result["needs_relogin"])
        self.assertNotIn("threadirqs", (self.root / "etc/default/grub").read_text())


if __name__ == "__main__":
    unittest.main()
