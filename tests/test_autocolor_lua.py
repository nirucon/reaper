"""Runs the Lua unit tests of the NIRUX scripts (autocolor_spec.lua,
status_spec.lua, send_to_masterlab_spec.lua,
studiokeys_spec.lua, nanok2_spec.lua, vault_spec.lua).

The script itself runs inside REAPER (Lua 5.4); the tests use whatever Lua
is at hand: lua5.4, lua, luajit, or Neovim's built-in LuaJIT (nvim -l). They
are skipped when there is none.
"""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def lua_command() -> list[str] | None:
    for name in ("lua5.4", "lua5.3", "lua", "luajit"):
        exe = shutil.which(name)
        if exe:
            return [exe]
    nvim = shutil.which("nvim")
    if nvim:
        return [nvim, "--clean", "-l"]
    return None


class AutoColorLua(unittest.TestCase):
    def test_spec(self):
        cmd = lua_command()
        if not cmd:
            self.skipTest("no Lua interpreter (lua, luajit or nvim)")
        res = subprocess.run(cmd + [str(ROOT / "tests" / "autocolor_spec.lua"), str(ROOT)],
                             capture_output=True, text=True, timeout=60, cwd=ROOT)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn("ok ", out)

    def test_status_spec(self):
        cmd = lua_command()
        if not cmd:
            self.skipTest("no Lua interpreter (lua, luajit or nvim)")
        res = subprocess.run(cmd + [str(ROOT / "tests" / "status_spec.lua"), str(ROOT)],
                             capture_output=True, text=True, timeout=60, cwd=ROOT)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn("ok ", out)

    def test_send_to_masterlab_spec(self):
        cmd = lua_command()
        if not cmd:
            self.skipTest("no Lua interpreter (lua, luajit or nvim)")
        res = subprocess.run(cmd + [str(ROOT / "tests" / "send_to_masterlab_spec.lua"), str(ROOT)],
                             capture_output=True, text=True, timeout=60, cwd=ROOT)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn("ok ", out)

    def test_studiokeys_spec(self):
        cmd = lua_command()
        if not cmd:
            self.skipTest("no Lua interpreter (lua, luajit or nvim)")
        res = subprocess.run(cmd + [str(ROOT / "tests" / "studiokeys_spec.lua"), str(ROOT)],
                             capture_output=True, text=True, timeout=60, cwd=ROOT)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn("ok ", out)

    def test_nanok2_spec(self):
        cmd = lua_command()
        if not cmd:
            self.skipTest("no Lua interpreter (lua, luajit or nvim)")
        res = subprocess.run(cmd + [str(ROOT / "tests" / "nanok2_spec.lua"), str(ROOT)],
                             capture_output=True, text=True, timeout=60, cwd=ROOT)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn("ok ", out)

    def test_vault_spec(self):
        cmd = lua_command()
        if not cmd:
            self.skipTest("no Lua interpreter (lua, luajit or nvim)")
        res = subprocess.run(cmd + [str(ROOT / "tests" / "vault_spec.lua"), str(ROOT)],
                             capture_output=True, text=True, timeout=60, cwd=ROOT)
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertIn("ok ", out)


if __name__ == "__main__":
    unittest.main()
