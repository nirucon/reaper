"""REAPER studio defaults and NIRUX Auto Color, for reaper-suite.

Two things live here:

* The studio defaults: a few REAPER preferences written into reaper.ini once
  per defaults version, only while REAPER is closed (REAPER rewrites
  reaper.ini when it exits). Only the named keys and bits change; everything
  else in the file stays byte for byte. A version that was applied is never
  applied again, so a setting you change afterwards stays yours.
* NIRUX Auto Color: a ReaScript that colours tracks by name prefix, installed
  into <resource>/Scripts/NIRUX/ and started from Scripts/__startup.lua.

The reaper.ini keys were found by changing each preference in REAPER 7.86's
own Preferences and Project Settings windows and diffing reaper.ini, then
checked by writing them and watching what REAPER does (see the README).
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import reaperlib as core

DEFAULTS_VERSION = 1
STATE_FILE = "studio-defaults.json"

# Exit codes of `--defaults --yes`, for NIRUX: 0 applied (or nothing left),
# 1 something failed, 75 REAPER is running (nothing written: try again later),
# 76 no reaper.ini yet (REAPER was never started: nothing written).
EXIT_REAPER_RUNNING = 75
EXIT_NO_CONFIG = 76

LUA_DIR = Path(__file__).resolve().parent / "lua"
SCRIPTS_SUBDIR = "NIRUX"
# Installed name -> source file in scripts/lua.
SCRIPT_FILES = {
    "nirux_autocolor.lua": "nirux_autocolor.lua",
    "NIRUX - Auto Color (toggle).lua": "nirux_autocolor_toggle.lua",
    "NIRUX - Recolour all tracks now.lua": "nirux_autocolor_recolor.lua",
}
RULES_NAME = "nirux-autocolor.ini"
STARTUP_NAME = "__startup.lua"
STARTUP_BEGIN = "-- >>> NIRUX Auto Color (reaper-suite) >>>"
STARTUP_END = "-- <<< NIRUX Auto Color (reaper-suite) <<<"
STARTUP_BLOCK = f"""{STARTUP_BEGIN}
-- Starts NIRUX Auto Color with REAPER. reaper-suite manages this block and
-- 'reaper-suite --autocolor-remove' takes it out; the rest of the file is yours.
do
  local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_autocolor.lua"
  if reaper.file_exists(path) then
    local ok, err = pcall(function() dofile(path).startup() end)
    if not ok then reaper.ShowConsoleMsg("NIRUX Auto Color: " .. tostring(err) .. "\\n") end
  end
end
{STARTUP_END}
"""

RULES_HEADER = """\
# NIRUX Auto Color rules. This file is yours: reaper-suite writes it once and
# never overwrites it. Changes apply within a few seconds, no restart needed.
#
#   PREFIXES = #RRGGBB  Group name
#
# A track whose name starts with a prefix followed by ":", "-" or a space gets
# the colour ("D: Kick", "D Snare", "d-hat"; not "Drone"). Case does not
# matter. Several prefixes can share a line (F, FX). Each track of a group gets
# its own shade of the colour, in track order; a track without a prefix inside
# a prefixed folder belongs to the folder's group. Colours you set by hand are
# never changed. Lines starting with # are comments. With no valid rule here,
# the built-in defaults below are used.

"""

SWS_AUTOCOLOR_FILE = "sws-autocoloricon.ini"


# --------------------------------------------------------------------------
# Small ini editor: changes one key and leaves every other byte alone
# --------------------------------------------------------------------------

_SECTION_RE = re.compile(r"^\s*\[([^\]]*)\]\s*$")


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _section_span(lines: list[str], section: str) -> tuple[int, int] | None:
    """(index of the header, index after the section's last line)."""
    start = None
    for i, line in enumerate(lines):
        m = _SECTION_RE.match(line)
        if not m:
            continue
        if start is not None:
            return start, i
        if m.group(1) == section:
            start = i
    if start is None:
        return None
    return start, len(lines)


def ini_get(text: str, section: str, key: str) -> str | None:
    lines = _lines(text)
    span = _section_span(lines, section)
    if not span:
        return None
    for line in lines[span[0] + 1:span[1]]:
        k, sep, v = line.partition("=")
        if sep and k.strip() == key:
            return v.rstrip("\r\n")
    return None


def ini_set(text: str, section: str, key: str, value: str) -> str:
    """Set one key. A missing key goes at the end of its section, a missing
    section at the end of the file."""
    nl = _newline(text)
    lines = _lines(text)
    span = _section_span(lines, section)
    if span is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += nl
        lines += [f"[{section}]{nl}", f"{key}={value}{nl}"]
        return "".join(lines)
    start, end = span
    for i in range(start + 1, end):
        k, sep, _ = lines[i].partition("=")
        if sep and k.strip() == key:
            ending = lines[i][len(lines[i].rstrip("\r\n")):] or nl
            lines[i] = f"{k}={value}{ending}"
            return "".join(lines)
    # Insert after the last non-blank line of the section.
    pos = end
    while pos > start + 1 and not lines[pos - 1].strip():
        pos -= 1
    if pos > 0 and not lines[pos - 1].endswith(("\n", "\r")):
        lines[pos - 1] += nl
    lines.insert(pos, f"{key}={value}{nl}")
    return "".join(lines)


def _int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


# --------------------------------------------------------------------------
# The defaults
# --------------------------------------------------------------------------

# REAPER's WAV sink, 24-bit PCM, as REAPER 7 writes it: hex of b"evaw",
# the bit depth (0x18), two option bytes, then a one-byte checksum (the
# byte sum). Verified against REAPER 7.86's Project Settings (16-bit gives
# 65766177100001C4).
WAV24_RECCFG = "65766177180001CC"
WAV_MAGIC = "65766177"


def reccfg_is_wav24(value: str | None) -> bool:
    if not value:
        return False
    v = value.strip().upper()
    return v.startswith(WAV_MAGIC.upper()) and len(v) >= 10 and v[8:10] == "18"


@dataclass(frozen=True)
class Setting:
    key: str
    since: int
    label: str
    set_bits: int = 0
    clear_bits: int = 0
    value: str | None = None
    # REAPER's value when the key is absent (REAPER only writes non-defaults).
    absent: int | str | None = None
    kind: str = "bits"  # bits | value | reccfg

    def wanted(self, current: str | None) -> str | None:
        """The new value, or None when the key already says what we want."""
        if self.kind == "reccfg":
            # Absent means REAPER's own default, which is WAV 24-bit.
            if current is None or reccfg_is_wav24(current):
                return None
            return WAV24_RECCFG
        if self.kind == "value":
            have = current if current is not None else self.absent
            have = None if have is None else str(have)
            return None if have == self.value else self.value
        cur = _int(current)
        if cur is None:
            if self.absent is None:
                return None   # absent means off for this key: nothing to clear
            cur = int(self.absent)
        new = (cur | self.set_bits) & ~self.clear_bits
        return None if new == cur else str(new)


# Defaults version 1 (reaper-suite 1.2.0). Bits as measured in REAPER 7.86:
#   loopnewitems: 2 MIDI items, 4 imported items, 8 recorded items, 16 the
#     auto-punch loopable section, 32 glued items NOT looped; absent = 14.
#   saveopts: 1 keep .rpp-bak, 16 timestamped (with 1), 4 auto-save to a
#     timestamped file in the project directory (AutoSaves/); absent = 12977.
#   saveundostatesproj: 512 "all versions in one large .rpp-bak" (the other
#     choice of the same radio group as the timestamped backups).
#   autosaveint: the auto-save interval in minutes; absent = 15.
#   projdefrecpath: the media path of new projects; absent = "Media".
#   reccfg: the recording format of new projects; absent = WAV 24-bit.
SETTINGS: tuple[Setting, ...] = (
    Setting("loopnewitems", 1, "Loop source off for new MIDI items and imported items",
            clear_bits=2 | 4, absent=14),
    Setting("saveopts", 1, "Timestamped .rpp-bak backups, auto-save to timestamped files",
            set_bits=1 | 4 | 16, absent=12977),
    Setting("saveundostatesproj", 1, "No single large .rpp-bak with all versions",
            clear_bits=512),
    Setting("autosaveint", 1, "Auto-save every 5 minutes", kind="value", value="5", absent="15"),
    Setting("projdefrecpath", 1, "Recordings into the project's Media folder",
            kind="value", value="Media", absent="Media"),
    Setting("reccfg", 1, "Recording format WAV 24-bit only", kind="reccfg"),
)
SWS_SINCE = 1
SWS_LABEL = "SWS auto colour for tracks off (markers and regions stay)"


def pending_settings(ini_text: str, applied: int | None) -> list[tuple[Setting, str | None, str]]:
    """The settings newer than `applied` that would change: (setting, old, new)."""
    out = []
    base = applied or 0
    for s in SETTINGS:
        if not (base < s.since <= DEFAULTS_VERSION):
            continue
        current = ini_get(ini_text, "REAPER", s.key)
        new = s.wanted(current)
        if new is not None:
            out.append((s, current, new))
    return out


def apply_settings(ini_text: str, changes: list[tuple[Setting, str | None, str]]) -> str:
    for s, _old, new in changes:
        ini_text = ini_set(ini_text, "REAPER", s.key, new)
        if s.kind == "reccfg":
            ini_text = ini_set(ini_text, "REAPER", "reccfg_sz", str(len(new) // 2 - 1))
    return ini_text


def sws_track_autocolor(text: str) -> bool | None:
    v = _int(ini_get(text, "SWS", "AutoColorEnable"))
    return None if v is None else v != 0


def sws_disable_track_autocolor(text: str) -> str:
    """AutoColorEnable=0; the marker and region switches and the rules stay."""
    return ini_set(text, "SWS", "AutoColorEnable", "0")


# --------------------------------------------------------------------------
# Where REAPER keeps its configuration
# --------------------------------------------------------------------------

def resource_dirs() -> list[Path]:
    """Every REAPER resource directory with a reaper.ini: ~/.config/REAPER
    (packages, /opt installs) and portable installs (~/.local/opt/reaper)."""
    env = os.environ.get("REAPER_SUITE_RESOURCE_DIRS")
    if env:
        cands = [Path(p).expanduser() for p in env.split(os.pathsep) if p]
    else:
        cands = [Path.home() / ".config" / "REAPER", core.DEFAULT_PREFIX]
        found = core.find_reaper_install()
        if found:
            cands.append(found)
    out: list[Path] = []
    for c in cands:
        try:
            real = c.resolve()
        except OSError:
            continue
        if (real / "reaper.ini").is_file() and real not in out:
            out.append(real)
    return out


def reaper_running() -> bool:
    return core.reaper_running()


# --------------------------------------------------------------------------
# State: which defaults version each resource directory got
# --------------------------------------------------------------------------

def _state_path() -> Path:
    return core.STATE_DIR / STATE_FILE


def load_state() -> dict:
    try:
        data = json.loads(_state_path().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(path)


def applied_version(state: dict, rdir: Path) -> int | None:
    entry = state.get("dirs", {}).get(str(rdir))
    return entry.get("defaults_version") if isinstance(entry, dict) else None


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".reaper-suite.tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    try:
        os.chmod(tmp, path.stat().st_mode & 0o7777)
    except OSError:
        pass
    tmp.replace(path)


def _backup_once(path: Path, version: int) -> Path:
    dest = path.with_name(f"{path.name}.reaper-suite-defaults-v{version}.bak")
    if not dest.exists():
        dest.write_bytes(path.read_bytes())
    return dest


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="surrogateescape")


# --------------------------------------------------------------------------
# NIRUX Auto Color: install, refresh, remove
# --------------------------------------------------------------------------

def default_rules_text() -> str:
    lua = _read(LUA_DIR / "nirux_autocolor.lua")
    m = re.search(r"M\.DEFAULT_RULES = \[\[\n(.*?)\]\]", lua, re.S)
    return RULES_HEADER + (m.group(1) if m else "")


def ensure_startup_block(text: str) -> str:
    """Our block in __startup.lua, exactly once, the rest untouched."""
    begin, end = text.find(STARTUP_BEGIN), text.find(STARTUP_END)
    if begin != -1 and end != -1 and end > begin:
        stop = end + len(STARTUP_END)
        if text[stop:stop + 1] == "\n":
            stop += 1
        return text[:begin] + STARTUP_BLOCK + text[stop:]
    if not text:
        return STARTUP_BLOCK
    # Code after a top-level `return` would not run (or even parse), so the
    # block goes before a final top-level return.
    lines = text.splitlines(keepends=True)
    for i in range(len(lines) - 1, -1, -1):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("--"):
            continue
        if re.match(r"^return\b", lines[i]):
            return "".join(lines[:i]) + STARTUP_BLOCK + "\n" + "".join(lines[i:])
        break
    sep = "" if text.endswith("\n") else "\n"
    return text + sep + "\n" + STARTUP_BLOCK


def remove_startup_block(text: str) -> str:
    begin, end = text.find(STARTUP_BEGIN), text.find(STARTUP_END)
    if begin == -1 or end == -1 or end < begin:
        return text
    stop = end + len(STARTUP_END)
    if text[stop:stop + 1] == "\n":
        stop += 1
    head = text[:begin]
    # Drop the blank line we added in front of the block.
    if head.endswith("\n\n"):
        head = head[:-1]
    return head + text[stop:]


def autocolor_installed(rdir: Path) -> bool:
    return (rdir / "Scripts" / SCRIPTS_SUBDIR / "nirux_autocolor.lua").is_file()


def startup_has_block(rdir: Path) -> bool:
    path = rdir / "Scripts" / STARTUP_NAME
    try:
        return STARTUP_BEGIN in _read(path)
    except OSError:
        return False


def install_autocolor(rdir: Path, *, refresh_only: bool = False, dry_run: bool = False) -> list[str]:
    """Install or refresh the scripts, write the rules once and add the
    startup block. With refresh_only, only an existing install is updated
    (its files; the block only when it is there). Returns what changed."""
    done: list[str] = []
    dest = rdir / "Scripts" / SCRIPTS_SUBDIR
    if refresh_only and not autocolor_installed(rdir):
        return done
    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
    for name, src in SCRIPT_FILES.items():
        content = _read(LUA_DIR / src)
        target = dest / name
        try:
            same = target.is_file() and _read(target) == content
        except OSError:
            same = False
        if not same:
            if not dry_run:
                tmp = target.with_name(target.name + ".tmp")
                tmp.write_text(content, encoding="utf-8")
                tmp.replace(target)
            done.append(f"script {name}")
    rules = dest / RULES_NAME
    if not rules.exists():
        if not dry_run:
            rules.write_text(default_rules_text(), encoding="utf-8")
        done.append(f"rules {RULES_NAME} (yours to edit from now on)")
    startup = rdir / "Scripts" / STARTUP_NAME
    try:
        old = _read(startup) if startup.exists() else ""
    except OSError:
        old = ""
    if refresh_only and STARTUP_BEGIN not in old:
        return done
    new = ensure_startup_block(old)
    if new != old:
        if not dry_run:
            if startup.exists():
                _write_atomic(startup, new)
            else:
                startup.write_text(new, encoding="utf-8")
        done.append("start with REAPER (Scripts/__startup.lua)")
    return done


def _kb_without_ours(text: str) -> str:
    keep = []
    for line in text.splitlines(keepends=True):
        if line.startswith("SCR ") and any(f"{SCRIPTS_SUBDIR}/{name}" in line for name in SCRIPT_FILES):
            continue
        keep.append(line)
    return "".join(keep)


def remove_autocolor(rdir: Path, *, running: bool | None = None) -> list[str]:
    """Remove our scripts and startup block. Track colours already set stay,
    and so do the studio defaults in reaper.ini. The rules file stays when
    you changed it."""
    done: list[str] = []
    dest = rdir / "Scripts" / SCRIPTS_SUBDIR
    for name in SCRIPT_FILES:
        target = dest / name
        if target.exists():
            target.unlink()
            done.append(f"removed {name}")
    rules = dest / RULES_NAME
    if rules.exists():
        try:
            unchanged = _read(rules) == default_rules_text()
        except OSError:
            unchanged = False
        if unchanged:
            rules.unlink()
            done.append(f"removed {RULES_NAME}")
        else:
            done.append(f"kept your edited {rules}")
    try:
        dest.rmdir()
    except OSError:
        pass
    startup = rdir / "Scripts" / STARTUP_NAME
    if startup.exists():
        old = _read(startup)
        new = remove_startup_block(old)
        if new != old:
            if new.strip():
                _write_atomic(startup, new)
            else:
                startup.unlink()
            done.append("removed the start block from __startup.lua")
    if running is None:
        running = reaper_running()
    kb = rdir / "reaper-kb.ini"
    if kb.exists():
        old = _read(kb)
        new = _kb_without_ours(old)
        if new != old:
            if running:
                done.append("action list entries stay until reaper-suite runs with REAPER closed")
            else:
                _write_atomic(kb, new)
                done.append("removed the two actions from the action list")
    return done


# --------------------------------------------------------------------------
# Plan, apply, status
# --------------------------------------------------------------------------

@dataclass
class DirPlan:
    path: Path
    applied: int | None
    settings: list = field(default_factory=list)   # (Setting, old, new)
    sws: bool = False                               # turn SWS track auto colour off
    scripts: list = field(default_factory=list)     # what install_autocolor would do

    @property
    def due(self) -> bool:
        return (self.applied or 0) < DEFAULTS_VERSION

    def describe(self) -> list[str]:
        lines = [f"{s.label}  ({s.key}: {old if old is not None else 'unset'} -> {new})"
                 for s, old, new in self.settings]
        if self.sws:
            lines.append(f"{SWS_LABEL}  ({SWS_AUTOCOLOR_FILE}: AutoColorEnable -> 0)")
        lines += [f"NIRUX Auto Color: {x}" for x in self.scripts]
        return lines


def plan_dir(rdir: Path, state: dict | None = None) -> DirPlan:
    state = load_state() if state is None else state
    applied = applied_version(state, rdir)
    plan = DirPlan(path=rdir, applied=applied)
    if plan.due:
        try:
            plan.settings = pending_settings(_read(rdir / "reaper.ini"), applied)
        except OSError:
            plan.settings = []
        sws = rdir / SWS_AUTOCOLOR_FILE
        if (applied or 0) < SWS_SINCE <= DEFAULTS_VERSION and sws.is_file():
            try:
                plan.sws = bool(sws_track_autocolor(_read(sws)))
            except OSError:
                plan.sws = False
    plan.scripts = install_autocolor(rdir, dry_run=True)
    return plan


@dataclass
class ApplyResult:
    code: int = 0
    done: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    backups: list = field(default_factory=list)


def apply_defaults(*, dirs: list[Path] | None = None, running: bool | None = None) -> ApplyResult:
    """Apply what is due, in every resource directory. Writes nothing at all
    while REAPER runs."""
    res = ApplyResult()
    dirs = resource_dirs() if dirs is None else dirs
    if not dirs:
        res.code = EXIT_NO_CONFIG
        return res
    if running is None:
        running = reaper_running()
    if running:
        res.code = EXIT_REAPER_RUNNING
        return res
    state = load_state()
    for rdir in dirs:
        try:
            plan = plan_dir(rdir, state)
            if plan.settings:
                ini = rdir / "reaper.ini"
                res.backups.append(str(_backup_once(ini, DEFAULTS_VERSION)))
                _write_atomic(ini, apply_settings(_read(ini), plan.settings))
                res.done += [f"{rdir}: {s.label}" for s, _, _ in plan.settings]
            if plan.sws:
                sws = rdir / SWS_AUTOCOLOR_FILE
                res.backups.append(str(_backup_once(sws, DEFAULTS_VERSION)))
                _write_atomic(sws, sws_disable_track_autocolor(_read(sws)))
                res.done.append(f"{rdir}: {SWS_LABEL}")
            res.done += [f"{rdir}: NIRUX Auto Color: {x}" for x in install_autocolor(rdir)]
            if plan.due:
                state.setdefault("format", 1)
                state.setdefault("dirs", {})[str(rdir)] = {
                    "defaults_version": DEFAULTS_VERSION,
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "changed": [s.key for s, _, _ in plan.settings] + (["sws:AutoColorEnable"] if plan.sws else []),
                }
                _save_state(state)
        except OSError as exc:
            res.failed.append(f"{rdir}: {exc}")
    if res.failed:
        res.code = 1
    return res


def status(version: str = "") -> dict:
    """The machine-readable status: for NIRUX and NIRUSETTINGS."""
    state = load_state()
    running = reaper_running()
    dirs = []
    for rdir in resource_dirs():
        plan = plan_dir(rdir, state)
        sws_on = None
        try:
            sws_file = rdir / SWS_AUTOCOLOR_FILE
            sws_on = sws_track_autocolor(_read(sws_file)) if sws_file.is_file() else None
        except OSError:
            pass
        dirs.append({
            "path": str(rdir),
            "applied": plan.applied,
            "due": plan.due,
            "pending": [s.key for s, _, _ in plan.settings] + (["sws:AutoColorEnable"] if plan.sws else []),
            "autocolor_installed": autocolor_installed(rdir),
            "autocolor_startup": startup_has_block(rdir),
            "autocolor_changes": plan.scripts,
            "sws_track_autocolor": sws_on,
        })
    applied = [d["applied"] for d in dirs]
    return {
        "format": 1,
        "version": version,
        "defaults_version": DEFAULTS_VERSION,
        "reaper_running": running,
        "dirs": dirs,
        "applied": (min(a or 0 for a in applied) or None) if dirs else None,
        "pending": any(d["due"] or d["autocolor_changes"] for d in dirs),
        "defaults_command": ["reaper-suite", "--defaults", "--yes"],
        "exit_codes": {"ok": 0, "failed": 1, "reaper_running": EXIT_REAPER_RUNNING,
                       "no_config": EXIT_NO_CONFIG},
    }
