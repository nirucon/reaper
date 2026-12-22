"""NIRUVAULT in REAPER, for reaper-suite.

NIRUVAULT (a NIRUX program) keeps DAW projects the same on several
computers. reaper-suite's part is one script, Scripts/NIRUX/nirux_vault.lua,
started from its own marked block in Scripts/__startup.lua. While REAPER
runs it looks at the project tabs twice a second and, in the background,
tells `niruvault` what happens: `open` when a project is opened (and opens
it again when the vault fetched a newer version and nothing changed here),
`saved` after a save, `close` when a tab closes or REAPER quits. Warnings
("Open on niruxwork since 19:10", conflicts) are desktop notifications.

Nothing in reaper.ini or reaper-kb.ini changes, so this can be written while
REAPER runs; it starts with REAPER's next start. Without the niruvault
program the script stops at once.

`--vault auto` (what install.sh runs) puts it in place only where niruvault
is installed and the owner has not turned it off; `--vault apply` puts it in
place anyway (and clears an off), `--vault off` takes it out and keeps it
out of `auto`.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import reaperkeys as keys
import reaperstudio as studio

VAULT_VERSION = 1
MODULE = "nirux_vault.lua"
PROGRAM = "niruvault"

STARTUP_BEGIN = "-- >>> NIRUX NIRUVAULT (reaper-suite) >>>"
STARTUP_END = "-- <<< NIRUX NIRUVAULT (reaper-suite) <<<"
STARTUP_BLOCK = f"""{STARTUP_BEGIN}
-- NIRUVAULT: tells the niruvault program which projects are opened, saved
-- and closed, in the background. Does nothing without niruvault.
-- 'reaper-suite --vault off' takes this block out.
do
  local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/{MODULE}"
  if reaper.file_exists(path) then
    local ok, err = pcall(function() dofile(path).startup() end)
    if not ok then reaper.ShowConsoleMsg("NIRUX NIRUVAULT: " .. tostring(err) .. "\\n") end
  end
end
{STARTUP_END}
"""


def program() -> str | None:
    """The niruvault program (PATH, then ~/.local/bin), like the script."""
    found = shutil.which(PROGRAM)
    if found:
        return found
    local = Path.home() / ".local" / "bin" / PROGRAM
    return str(local) if local.is_file() and os.access(local, os.X_OK) else None


def scripts_dir(rdir: Path) -> Path:
    return rdir / "Scripts" / keys.SCRIPTS_SUBDIR


def source() -> str | None:
    try:
        return keys._read(keys.LUA_DIR / MODULE)
    except OSError:
        return None   # a half-done self-update: the next one brings it


def installed(rdir: Path) -> bool:
    return (scripts_dir(rdir) / MODULE).is_file()


def startup_path(rdir: Path) -> Path:
    return rdir / "Scripts" / studio.STARTUP_NAME


def startup_has_block(rdir: Path) -> bool:
    try:
        return STARTUP_BEGIN in keys._read(startup_path(rdir))
    except OSError:
        return False


def install_file(rdir: Path) -> list[str]:
    content = source()
    if content is None:
        return []
    target = scripts_dir(rdir) / MODULE
    try:
        if target.is_file() and keys._read(target) == content:
            return []
    except OSError:
        pass
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(target)
    return [f"script {MODULE}"]


def ensure_startup(rdir: Path) -> list[str]:
    path = startup_path(rdir)
    old = keys._read(path) if path.exists() else ""
    new = studio.ensure_block(old, STARTUP_BEGIN, STARTUP_END, STARTUP_BLOCK)
    if new == old:
        return []
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        keys.write_atomic(path, new)
    else:
        path.write_text(new, encoding="utf-8")
    return ["start NIRUVAULT with REAPER (Scripts/__startup.lua)"]


def remove(rdir: Path) -> list[str]:
    done = []
    path = startup_path(rdir)
    if path.exists():
        old = keys._read(path)
        new = studio.remove_block(old, STARTUP_BEGIN, STARTUP_END)
        if new != old:
            if new.strip():
                keys.write_atomic(path, new)
            else:
                path.unlink()
            done.append("removed the start block from __startup.lua")
    target = scripts_dir(rdir) / MODULE
    if target.exists():
        target.unlink()
        done.append(f"removed {MODULE}")
    return done


def _st(dir_st: dict) -> dict:
    return dir_st.setdefault("vault", {})


def apply(rdir: Path, dir_st: dict) -> list[str]:
    st = _st(dir_st)
    done = install_file(rdir) + ensure_startup(rdir)
    st.update({"off": False, "version": VAULT_VERSION, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return done


def off(rdir: Path, dir_st: dict) -> list[str]:
    st = _st(dir_st)
    st.update({"off": True, "version": None})
    return remove(rdir)


def dir_status(rdir: Path, dir_st: dict | None = None) -> dict:
    st = (dir_st or {}).get("vault", {})
    script, startup = installed(rdir), startup_has_block(rdir)
    return {"path": str(rdir), "off": bool(st.get("off")), "script": script, "startup": startup,
            "on": script and startup, "current": script and keys._read(scripts_dir(rdir) / MODULE) == source()}


def status(version: str = "") -> dict:
    state = keys.load_state()
    prog = program()
    dirs = [dir_status(d, state.get("dirs", {}).get(str(d), {})) for d in keys.resource_dirs()]
    return {"format": 1, "version": version, "vault_version": VAULT_VERSION,
            "niruvault": prog, "reaper_running": keys.reaper_running(), "dirs": dirs,
            "command": ["reaper-suite", "--vault", "apply"]}


def run(cmd: str, *, dirs: list[Path] | None = None) -> keys.Result:
    """apply, off, remove (uninstall.sh) or auto (install.sh: only with niruvault and not off;
    an installed script is kept current either way)."""
    res = keys.Result()
    dirs = keys.resource_dirs() if dirs is None else dirs
    if not dirs:
        res.code = keys.EXIT_NO_CONFIG
        return res
    state = keys.load_state()
    have = program() is not None
    for rdir in dirs:
        dir_st = keys.dir_state(state, rdir)
        try:
            if cmd == "off":
                done = off(rdir, dir_st)
            elif cmd == "remove":
                done = remove(rdir)   # uninstall.sh: gone, but not "off"
            elif cmd == "apply":
                done = apply(rdir, dir_st)
            elif _st(dir_st).get("off"):
                done = []
            elif have or installed(rdir) or startup_has_block(rdir):
                done = apply(rdir, dir_st)
            else:
                done = []
                res.skipped.append(f"{rdir}: niruvault is not installed")
        except (OSError, studio.IniError) as exc:
            res.failed.append(f"{rdir}: {exc}")
            continue
        finally:
            state.setdefault("format", 1)
            keys.save_state(state)
        res.done += [f"{rdir}: {x}" for x in done]
    if res.failed:
        res.code = 1
    return res
