"""REAPER studio defaults and NIRUX Auto Color, for reaper-suite.

Two things live here:

* The studio defaults: a few REAPER preferences written into reaper.ini once
  per defaults version, only while REAPER is closed (REAPER rewrites
  reaper.ini when it exits). Only the named keys and bits change; everything
  else in the file stays byte for byte. A version that was applied is never
  applied again, so a setting you change afterwards stays yours.
* NIRUX Auto Color: a ReaScript that colours tracks by name prefix, installed
  into <resource>/Scripts/NIRUX/ and started from Scripts/__startup.lua, with
  the NIRUX status lamp (a tiny file that tells NIRUX when REAPER records or
  has a track armed, for the keyboard lamp) started from the same block, and
  the action "NIRUX - Send to MASTERLAB" (renders premasters for
  NIRUMASTERLAB). Auto Color registers the actions in REAPER's action list
  when REAPER starts (AddRemoveReaScript: REAPER writes reaper-kb.ini
  itself); reaper-suite never writes reaper-kb.ini, it only takes our lines
  out on removal.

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

DEFAULTS_VERSION = 3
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
    "nirux_status.lua": "nirux_status.lua",
    "nirux_send_to_masterlab.lua": "nirux_send_to_masterlab.lua",
    "NIRUX - Send to MASTERLAB.lua": "nirux_send_to_masterlab_run.lua",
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
-- The NIRUX status lamp: tells NIRUX when REAPER records or has a track
-- armed (a red keyboard lamp on a Keychron). It only writes a tiny file.
do
  local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_status.lua"
  if reaper.file_exists(path) then
    local ok, err = pcall(function() dofile(path).startup() end)
    if not ok then reaper.ShowConsoleMsg("NIRUX status lamp: " .. tostring(err) .. "\\n") end
  end
end
-- NIRUX studio keys: the glide for the FCB1010 expression pedals (master
-- and metronome volume). Idle until a pedal moves.
do
  local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/nirux_studiokeys.lua"
  if reaper.file_exists(path) then
    local ok, err = pcall(function() dofile(path).startup() end)
    if not ok then reaper.ShowConsoleMsg("NIRUX studio keys: " .. tostring(err) .. "\\n") end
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
#
# REAPER reads its ini files through SWELL's GetPrivateProfileString, which
# matches section and key names without regard to case. The portable Linux
# tarball writes the main section as [reaper], packages as [REAPER]; both are
# the same section. reaper-suite 1.2.0 matched "[REAPER]" exactly, missed a
# lowercase [reaper] and appended a second main section, and REAPER then
# saved a reaper.ini without the user's settings. So: names match without
# case, a section is never created, and every write goes through
# verify_ini_edit() first.

_SECTION_RE = re.compile(r"^\s*\[([^\]]*)\]\s*$")

MAIN_SECTION = "REAPER"


class IniError(Exception):
    """An ini file we will not edit (or an edit we refuse to write)."""


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _same(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def _section_spans(lines: list[str], section: str) -> list[tuple[int, int]]:
    """Every (header index, index after the last line) of `section`, any case."""
    spans: list[tuple[int, int]] = []
    start = None
    for i, line in enumerate(lines):
        m = _SECTION_RE.match(line)
        if not m:
            continue
        if start is not None:
            spans.append((start, i))
            start = None
        if _same(m.group(1), section):
            start = i
    if start is not None:
        spans.append((start, len(lines)))
    return spans


def _section_span(lines: list[str], section: str) -> tuple[int, int] | None:
    """The one span of `section`. None when it is missing; IniError when the
    file has it more than once (REAPER would use only one of them)."""
    spans = _section_spans(lines, section)
    if len(spans) > 1:
        raise IniError(f"the section [{section}] is in the file {len(spans)} times")
    return spans[0] if spans else None


def has_section(text: str, section: str) -> bool:
    return _section_span(_lines(text), section) is not None


def ini_get(text: str, section: str, key: str) -> str | None:
    lines = _lines(text)
    span = _section_span(lines, section)
    if not span:
        return None
    for line in lines[span[0] + 1:span[1]]:
        k, sep, v = line.partition("=")
        if sep and _same(k, key):
            return v.rstrip("\r\n")
    return None


def ini_set(text: str, section: str, key: str, value: str) -> str:
    """Set one key in an existing section. A missing key goes after the last
    non-blank line of its section. A missing section is an IniError: we never
    create one."""
    nl = _newline(text)
    lines = _lines(text)
    span = _section_span(lines, section)
    if span is None:
        raise IniError(f"no [{section}] section")
    start, end = span
    for i in range(start + 1, end):
        k, sep, _ = lines[i].partition("=")
        if sep and _same(k, key):
            ending = lines[i][len(lines[i].rstrip("\r\n")):] or nl
            lines[i] = f"{k}={value}{ending}"
            return "".join(lines)
    pos = end
    while pos > start + 1 and not lines[pos - 1].strip():
        pos -= 1
    if pos > 0 and not lines[pos - 1].endswith(("\n", "\r")):
        lines[pos - 1] += nl
    lines.insert(pos, f"{key}={value}{nl}")
    return "".join(lines)


def parse_ini(text: str) -> list[tuple[str | None, list[str]]]:
    """[(section name or None for lines before the first header, its
    non-blank lines)], in file order."""
    out: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in _lines(text):
        m = _SECTION_RE.match(line)
        if m:
            out.append((m.group(1), []))
        elif line.strip():
            out[-1][1].append(line.rstrip("\r\n"))
    return out


def verify_ini_edit(old: str, new: str, allowed: dict[str, set[str]]) -> list[str]:
    """What is wrong with replacing `old` by `new`; empty means safe.

    `allowed` maps a section to the keys we mean to change or add in it
    (names without case). The rules:
      * the same sections, in the same number (no section added or lost);
      * no section twice, no key twice within a section;
      * every non-blank line of the old file still in its section, except
        lines of the allowed keys;
      * nothing new except the allowed keys."""
    problems: list[str] = []
    allow = {sec.lower(): {k.lower() for k in keys} for sec, keys in allowed.items()}
    o, n = parse_ini(old), parse_ini(new)
    if len(o) != len(n):
        problems.append(f"{len(o) - 1} sections before, {len(n) - 1} after")
    seen: set[str] = set()
    for name, body in n:
        label = "(top)" if name is None else name.lower()
        if label in seen:
            problems.append(f"section [{name}] twice")
        seen.add(label)
        keys = [line.partition("=")[0].strip().lower() for line in body if "=" in line]
        dups = sorted({k for k in keys if keys.count(k) > 1})
        if dups:
            problems.append(f"[{name}]: key twice: {', '.join(dups)}")
    new_by = {("(top)" if name is None else name.lower()): body for name, body in n}
    old_names = {("(top)" if name is None else name.lower()) for name, _ in o}
    for name, body in o:
        label = "(top)" if name is None else name.lower()
        if label not in new_by:
            problems.append(f"section [{name}] lost")
            continue
        mine = allow.get(label, set())
        have = set(new_by[label])
        lost = [line for line in body
                if line not in have and line.partition("=")[0].strip().lower() not in mine]
        if lost:
            problems.append(f"[{name}]: {len(lost)} line(s) lost or changed, first: {lost[0]!r}")
        old_lines = set(body)
        added = [line for line in new_by[label]
                 if line not in old_lines and line.partition("=")[0].strip().lower() not in mine]
        if added:
            problems.append(f"[{name}]: unexpected line(s), first: {added[0]!r}")
    for label in new_by:
        if label not in old_names:
            problems.append(f"new section [{label}]")
    return problems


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


PROJECTS_DIR = "~/Music/Reaper-projects"
PROJECT_SUBDIRS = ("_Peaks", "_Unsaved")


def expand(value: str) -> str:
    """~ at the start of a value means the home directory of whoever runs
    reaper-suite, expanded when the defaults are applied (REAPER itself does
    not expand ~ in reaper.ini)."""
    if value == "~" or value.startswith("~/"):
        return str(Path.home()) + value[1:]
    return value


def projects_root() -> Path:
    return Path(expand(PROJECTS_DIR))


@dataclass(frozen=True)
class Setting:
    key: str
    since: int
    label: str
    set_bits: int = 0
    clear_bits: int = 0
    value: str | None = None
    # REAPER's value when the key is absent (REAPER leaves out many keys that
    # have their default value). Measured in REAPER 7.86.
    absent: int | str | None = None
    kind: str = "bits"  # bits | value | number | reccfg

    def target(self) -> str | None:
        return None if self.value is None else expand(self.value)

    def wanted(self, current: str | None) -> str | None:
        """The new value, or None when the key already says what we want.

        The rules, per kind:
          * value: the owner's approved value. It is written when the
            current value differs, whatever the user had before (this runs
            once per defaults version, so a later change of the user's
            stays). An absent key counts as `absent`, REAPER's own default;
            when that already equals the wanted value, nothing is written.
          * bits: only set_bits and clear_bits change, every other bit
            stays. An absent key counts as `absent`; `absent=None` is only
            allowed for a key whose absence means 0 and that we only clear.
          * reccfg: any WAV 24-bit format stays as it is (its options too);
            anything else becomes plain WAV 24-bit. Absent is WAV 24-bit."""
        if self.kind == "reccfg":
            if current is None or reccfg_is_wav24(current):
                return None
            return WAV24_RECCFG
        if self.kind == "number":
            # A number REAPER writes as a float ("2.00000000000000"): equal
            # values are left alone.
            want = float(self.value)
            have = current if current is not None else self.absent
            try:
                if have is not None and float(str(have).strip()) == want:
                    return None
            except ValueError:
                pass
            return self.value
        if self.kind == "value":
            want = self.target()
            have = current if current is not None else self.absent
            have = None if have is None else str(have)
            return None if have == want else want
        cur = _int(current)
        if cur is None:
            if self.absent is None:
                if self.set_bits:
                    raise ValueError(f"{self.key}: a bit setting that sets bits needs absent")
                return None   # absent means 0: nothing to clear
            cur = int(self.absent)
        new = (cur | self.set_bits) & ~self.clear_bits
        return None if new == cur else str(new)

    def keys(self) -> set[str]:
        """The reaper.ini keys this setting may write."""
        return {self.key, "reccfg_sz"} if self.kind == "reccfg" else {self.key}


# Defaults version 2 (reaper-suite 1.3.0). Version 1 (1.2.0) could break
# reaper.ini (see the ini editor above), so every setting is `since=2`: each
# configuration gets the full set once, including those that had version 1.
#
# Measured in an isolated REAPER 7.86 (portable, fresh reaper.ini, fake HOME)
# by changing each preference in its own dialog and diffing reaper.ini, then
# checked by behaviour (see the README):
#   loopnewitems: 2 MIDI items, 4 imported items, 8 recorded items, 16 the
#     auto-punch loopable section, 32 glued items NOT looped; absent = 14.
#   saveopts: 1 keep a .rpp-bak, 16 timestamped (with 1), 4096 timestamped
#     backups into the Backups project subdirectory, 4 auto-save to a
#     timestamped file in the project directory, 8192 that into AutoSaves/
#     (REAPER creates an empty AutoSaves/ while 8192 is set), 8 auto-save to
#     the additional directory `autosavedir`, 2 auto-save to the project file,
#     16384 auto-save unsaved projects; absent = 12977 (1|16|4096|...).
#   autosavedir: a relative path is relative to the project directory, so
#     "Backups" puts auto-saves next to the .rpp-bak files.
#   saveundostatesproj: 512 "all versions in one large .rpp-bak" (the other
#     choice of the same radio group as the timestamped backups).
#   autosaveint: the auto-save interval in minutes; absent = 15.
#   projdefrecpath: the media path of new projects; absent = "Media".
#   copyimpmedia: 1 copy imported media into the project media directory,
#     16 also when pasting; absent = 1.
#   saveFlags: the Save As dialog's checkboxes, 1 "Create subdirectory for
#     project"; absent = 0.
#   defsavepath, defrenderpath, defrecpath: Preferences > Paths. A relative
#     defrenderpath is relative to the project directory.
#   altpeaks: 1 store all peak caches in altpeakspath; absent = 4.
#   reccfg: the recording format of new projects; absent = WAV 24-bit.
#
# Defaults version 3 (reaper-suite 1.6.0), measured in REAPER 7.82 the same
# way (Metronome/pre-roll settings window, get_config_var_string, reaper.ini
# diff):
#   preroll: 1 pre-roll before playback, 2 pre-roll before recording;
#     absent = 0. "Pre-roll: Toggle pre-roll on record" (41819) flips bit 2.
#   prerollmeas: the pre-roll length in measures (REAPER writes a float);
#     absent = 2.
SETTINGS: tuple[Setting, ...] = (
    Setting("loopnewitems", 2, "Loop source off for new MIDI items and imported items",
            clear_bits=2 | 4, absent=14),
    Setting("saveopts", 2, "Timestamped .rpp-bak backups and auto-saves, both in the project's Backups folder",
            set_bits=1 | 16 | 4096 | 8, clear_bits=4 | 8192, absent=12977),
    Setting("autosavedir", 2, "Auto-save folder: Backups, inside the project folder",
            kind="value", value="Backups", absent=""),
    Setting("saveundostatesproj", 2, "No single large .rpp-bak with all versions",
            clear_bits=512),
    Setting("autosaveint", 2, "Auto-save every 5 minutes", kind="value", value="5", absent="15"),
    Setting("defsavepath", 2, f"New projects are saved in {PROJECTS_DIR}",
            kind="value", value=PROJECTS_DIR, absent=""),
    Setting("saveFlags", 2, "Save As creates a folder for the project",
            set_bits=1, absent=0),
    Setting("projdefrecpath", 2, "Recordings and imported files into the project's Audio folder",
            kind="value", value="Audio", absent="Media"),
    Setting("copyimpmedia", 2, "Imported media is copied into the project",
            set_bits=1, absent=1),
    Setting("defrenderpath", 2, "Renders into the project's Renders folder",
            kind="value", value="Renders", absent=""),
    Setting("altpeaks", 2, f"Peak files (waveform cache) in {PROJECTS_DIR}/_Peaks",
            set_bits=1, absent=4),
    Setting("altpeakspath", 2, f"Peak file folder {PROJECTS_DIR}/_Peaks",
            kind="value", value=PROJECTS_DIR + "/_Peaks", absent=""),
    Setting("defrecpath", 2, f"Recordings of unsaved projects into {PROJECTS_DIR}/_Unsaved",
            kind="value", value=PROJECTS_DIR + "/_Unsaved", absent=""),
    Setting("reccfg", 2, "Recording format WAV 24-bit only", kind="reccfg"),
    Setting("preroll", 3, "Pre-roll before recording on (playback without pre-roll)",
            set_bits=2, clear_bits=1, absent=0),
    Setting("prerollmeas", 3, "Pre-roll length 2 measures", kind="number", value="2", absent="2"),
)
SWS_SINCE = 2
SWS_LABEL = "SWS auto colour for tracks off (markers and regions stay)"


def pending_settings(ini_text: str, applied: int | None) -> list[tuple[Setting, str | None, str]]:
    """The settings newer than `applied` that would change: (setting, old, new).
    IniError when reaper.ini has no main section (or has it twice)."""
    if not has_section(ini_text, MAIN_SECTION):
        raise IniError(f"reaper.ini has no [{MAIN_SECTION}] section (any case): nothing written")
    out = []
    base = applied or 0
    for s in SETTINGS:
        if not (base < s.since <= DEFAULTS_VERSION):
            continue
        current = ini_get(ini_text, MAIN_SECTION, s.key)
        new = s.wanted(current)
        if new is not None:
            out.append((s, current, new))
    return out


def apply_settings(ini_text: str, changes: list[tuple[Setting, str | None, str]]) -> str:
    """The new reaper.ini text. IniError when the result fails the guard."""
    new_text = ini_text
    allowed: set[str] = set()
    for s, _old, new in changes:
        new_text = ini_set(new_text, MAIN_SECTION, s.key, new)
        if s.kind == "reccfg":
            new_text = ini_set(new_text, MAIN_SECTION, "reccfg_sz", str(len(new) // 2 - 1))
        allowed |= s.keys()
    problems = verify_ini_edit(ini_text, new_text, {MAIN_SECTION: allowed})
    if problems:
        raise IniError("reaper.ini edit refused: " + "; ".join(problems))
    return new_text


def sws_track_autocolor(text: str) -> bool | None:
    v = _int(ini_get(text, "SWS", "AutoColorEnable"))
    return None if v is None else v != 0


def sws_disable_track_autocolor(text: str) -> str:
    """AutoColorEnable=0; the marker and region switches and the rules stay.
    IniError when the result fails the guard."""
    new = ini_set(text, "SWS", "AutoColorEnable", "0")
    problems = verify_ini_edit(text, new, {"SWS": {"AutoColorEnable"}})
    if problems:
        raise IniError(f"{SWS_AUTOCOLOR_FILE} edit refused: " + "; ".join(problems))
    return new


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


def ensure_block(text: str, begin_mark: str, end_mark: str, block: str) -> str:
    """A marked block in a Lua file (__startup.lua), exactly once, the rest
    untouched: replaced where it is, else added at the end (before a final
    top-level `return`)."""
    begin, end = text.find(begin_mark), text.find(end_mark)
    if begin != -1 and end != -1 and end > begin:
        stop = end + len(end_mark)
        if text[stop:stop + 1] == "\n":
            stop += 1
        return text[:begin] + block + text[stop:]
    if not text:
        return block
    # Code after a top-level `return` would not run (or even parse), so the
    # block goes before a final top-level return.
    lines = text.splitlines(keepends=True)
    for i in range(len(lines) - 1, -1, -1):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("--"):
            continue
        if re.match(r"^return\b", lines[i]):
            return "".join(lines[:i]) + block + "\n" + "".join(lines[i:])
        break
    sep = "" if text.endswith("\n") else "\n"
    return text + sep + "\n" + block


def remove_block(text: str, begin_mark: str, end_mark: str) -> str:
    begin, end = text.find(begin_mark), text.find(end_mark)
    if begin == -1 or end == -1 or end < begin:
        return text
    stop = end + len(end_mark)
    if text[stop:stop + 1] == "\n":
        stop += 1
    head = text[:begin]
    # Drop the blank line we added in front of the block.
    if head.endswith("\n\n"):
        head = head[:-1]
    return head + text[stop:]


def ensure_startup_block(text: str) -> str:
    """Our block in __startup.lua, exactly once, the rest untouched."""
    return ensure_block(text, STARTUP_BEGIN, STARTUP_END, STARTUP_BLOCK)


def remove_startup_block(text: str) -> str:
    return remove_block(text, STARTUP_BEGIN, STARTUP_END)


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
        import reaperkeys
        return [] if dry_run else reaperkeys.refresh_scripts(rdir)
    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
    import reaperkeys
    files = list(SCRIPT_FILES.items())
    # The studio keys' scripts are refreshed where they are installed (the
    # keys install them; Auto Color does not need them).
    files += [(n, s) for n, s in reaperkeys.KEY_SCRIPT_FILES.items() if (dest / n).is_file()]
    for name, src in files:
        if not (LUA_DIR / src).is_file():
            continue  # a half-done self-update from an older version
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
                done.append("removed the NIRUX actions from the action list")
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
    error: str | None = None                        # why this configuration is left alone

    @property
    def due(self) -> bool:
        return (self.applied or 0) < DEFAULTS_VERSION

    def describe(self) -> list[str]:
        if self.error:
            return [f"left alone: {self.error}"]
        lines = [f"{s.label}  ({s.key}: {old if old is not None else 'unset'} -> {new})"
                 for s, old, new in self.settings]
        if self.sws:
            lines.append(f"{SWS_LABEL}  ({SWS_AUTOCOLOR_FILE}: AutoColorEnable -> 0)")
        if self.due:
            missing = [str(projects_root() / d) for d in PROJECT_SUBDIRS if not (projects_root() / d).is_dir()]
            if missing:
                lines.append("Create " + ", ".join(missing))
        lines += [f"NIRUX Auto Color: {x}" for x in self.scripts]
        return lines


def plan_dir(rdir: Path, state: dict | None = None) -> DirPlan:
    state = load_state() if state is None else state
    applied = applied_version(state, rdir)
    plan = DirPlan(path=rdir, applied=applied)
    if plan.due:
        try:
            plan.settings = pending_settings(_read(rdir / "reaper.ini"), applied)
        except OSError as exc:
            plan.error = f"cannot read reaper.ini: {exc}"
        except IniError as exc:
            plan.error = str(exc)
        sws = rdir / SWS_AUTOCOLOR_FILE
        if not plan.error and (applied or 0) < SWS_SINCE <= DEFAULTS_VERSION and sws.is_file():
            try:
                plan.sws = bool(sws_track_autocolor(_read(sws)))
            except OSError:
                plan.sws = False
            except IniError as exc:
                plan.error = f"{SWS_AUTOCOLOR_FILE}: {exc}"
    plan.scripts = install_autocolor(rdir, dry_run=True)
    return plan


@dataclass
class ApplyResult:
    code: int = 0
    done: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    backups: list = field(default_factory=list)


def ensure_project_dirs() -> list[str]:
    """Create ~/Music/Reaper-projects/_Peaks and _Unsaved when missing."""
    made = []
    for name in PROJECT_SUBDIRS:
        d = projects_root() / name
        if not d.is_dir():
            d.mkdir(parents=True, exist_ok=True)
            made.append(str(d))
    return made


def apply_defaults(*, dirs: list[Path] | None = None, running: bool | None = None) -> ApplyResult:
    """Apply what is due, in every resource directory. Writes nothing at all
    while REAPER runs. A configuration whose reaper.ini or
    sws-autocoloricon.ini we will not edit (no main section, a section twice,
    an edit that fails the guard) is left completely alone, is not marked as
    applied, and makes the exit code 1."""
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
            if plan.error:
                res.failed.append(f"{rdir}: {plan.error}")
                continue
            # Compute and check both edits before writing either.
            ini = rdir / "reaper.ini"
            sws = rdir / SWS_AUTOCOLOR_FILE
            new_ini = apply_settings(_read(ini), plan.settings) if plan.settings else None
            new_sws = sws_disable_track_autocolor(_read(sws)) if plan.sws else None
            if plan.due:
                res.done += [f"created {d}" for d in ensure_project_dirs()]
            if new_ini is not None:
                res.backups.append(str(_backup_once(ini, DEFAULTS_VERSION)))
                _write_atomic(ini, new_ini)
                res.done += [f"{rdir}: {s.label}" for s, _, _ in plan.settings]
            if new_sws is not None:
                res.backups.append(str(_backup_once(sws, DEFAULTS_VERSION)))
                _write_atomic(sws, new_sws)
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
        except IniError as exc:
            res.failed.append(f"{rdir}: {exc}")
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
        except (OSError, IniError):
            pass
        dirs.append({
            "path": str(rdir),
            "applied": plan.applied,
            "due": plan.due,
            "error": plan.error,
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
        "errors": [f"{d['path']}: {d['error']}" for d in dirs if d["error"]],
        "projects_dir": str(projects_root()),
        "defaults_command": ["reaper-suite", "--defaults", "--yes"],
        "exit_codes": {"ok": 0, "failed": 1, "reaper_running": EXIT_REAPER_RUNNING,
                       "no_config": EXIT_NO_CONFIG},
    }
