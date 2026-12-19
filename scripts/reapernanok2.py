"""NIRUNANOK2: a KORG nanoKONTROL2 in REAPER, for reaper-suite.

The NIRUX service nirunanok2d owns the box and, while REAPER has the focus,
forwards it through an ALSA sequencer client named "NIRUX nanoKONTROL2":
everything on MIDI channel 16, the factory CC numbers, every button press as
CC 127 followed by CC 0. With REAPER on JACK (PipeWire), the client shows up
as the MIDI input "Midi-Bridge:NIRUX nanoKONTROL2 (capture)".

reaper-suite's part, applied with the studio keys (keys version 2, only
while REAPER is closed) and on its own with `--nanok2 apply|off|status`:

* The layout as REAPER's own MIDI shortcuts in reaper-kb.ini, merged like the
  studio keys: faders and knobs on REAPER's "Set volume/pan for track 0N
  (MIDI CC/OSC only)" actions, every button on a one-line script that runs
  REAPER's own action (REAPER runs a native action for the release too, and
  runs one script at most once per moment, hence a script per button).
* NIRUX nanoKONTROL2 feedback: Scripts/NIRUX/nirux_nanok2.lua, started from
  Scripts/__startup.lua (its own marked block), writes the transport and
  track state to $XDG_RUNTIME_DIR/nirunanok2/reaper-state for the LEDs.
* "Enable input" and "Enable input for control messages" for that MIDI
  input in reaper.ini (midiins / midiins_cs), once REAPER has seen the
  device: only its two bits, with a backup; `off` clears exactly what was set.

Every command ID, the volume and pan curves and the midiins bit layout were
checked in REAPER 7.82 itself (see the README).
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import reaperkeys as keys
import reaperstudio as studio

NANOK2_VERSION = 1        # of the layout below, inside keys version 2
KEYS_SINCE = 2            # the studio keys version that brought it
DEVICE = "NIRUX nanoKONTROL2"
CHANNEL = 16
MODULE = "nirux_nanok2.lua"
WRAPPER_PREFIX = "NIRUX - nanoKONTROL2 "
STATE_REL = ("nirunanok2", "reaper-state")

STARTUP_BEGIN = "-- >>> NIRUX nanoKONTROL2 (reaper-suite) >>>"
STARTUP_END = "-- <<< NIRUX nanoKONTROL2 (reaper-suite) <<<"
STARTUP_BLOCK = f"""{STARTUP_BEGIN}
-- NIRUX nanoKONTROL2 feedback: writes REAPER's transport and track state for
-- the nanoKONTROL2's lights, only when it changes and only while the NIRUX
-- service runs. 'reaper-suite --nanok2 off' takes this block out.
do
  local path = reaper.GetResourcePath() .. "/Scripts/NIRUX/{MODULE}"
  if reaper.file_exists(path) then
    local ok, err = pcall(function() dofile(path).startup() end)
    if not ok then reaper.ShowConsoleMsg("NIRUX nanoKONTROL2: " .. tostring(err) .. "\\n") end
  end
end
{STARTUP_END}
"""


# --------------------------------------------------------------------------
# The layout
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Control:
    cc: int
    name: str          # as printed on the box: "S1", "PLAY", "fader 1"
    label: str         # what it does
    command: int       # REAPER command ID (Main section)
    reaper_name: str   # the action's name in REAPER 7.82
    kind: str          # "button", "fader" or "knob"

    @property
    def slug(self) -> str:
        """"S1", "TRACK_PREV", "MARKER_SET", "FADER_1"."""
        name = self.name.replace("<", " prev").replace(">", " next")
        return re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")

    @property
    def key(self) -> str:
        return "nk2_" + self.slug.lower()

    @property
    def script(self) -> str | None:
        if self.kind != "button":
            return None
        return f"{WRAPPER_PREFIX}{self.name} - {self.label}.lua"

    @property
    def scr_id(self) -> str:
        return "NIRUX_NANOK2_" + self.slug

    def midi(self) -> tuple[int, int]:
        """(modifiers, key) of the reaper-kb.ini KEY line. Faders and knobs
        absolute (key = cc), buttons relative (key = cc + 256): REAPER does
        not run a script for a relative value of 0, so the release that
        follows every press does nothing."""
        mods = 176 + CHANNEL - 1
        return mods, self.cc + (256 if self.kind == "button" else 0)


def _controls() -> tuple[Control, ...]:
    out: list[Control] = []
    for n in range(1, 9):
        base = 8 * (n - 1)
        out.append(Control(n - 1, f"fader {n}", f"Volume track {n}", 20 + base,
                           f"Track: Set volume for track {n:02d} (MIDI CC/OSC only)", "fader"))
    for n in range(1, 9):
        base = 8 * (n - 1)
        out.append(Control(15 + n, f"knob {n}", f"Pan track {n}", 21 + base,
                           f"Track: Set pan for track {n:02d} (MIDI CC/OSC only)", "knob"))
    for prefix, first, what, offset, verb in (("S", 32, "solo", 23, "Solo"), ("M", 48, "mute", 22, "Mute"),
                                              ("R", 64, "record arm", 25, "Record arm")):
        for n in range(1, 9):
            out.append(Control(first + n - 1, f"{prefix}{n}", f"{verb} track {n}", offset + 8 * (n - 1),
                               f"Track: Toggle {what} for track {n:02d}", "button"))
    out += [
        Control(41, "PLAY", "Play", 1007, "Transport: Play", "button"),
        Control(42, "STOP", "Stop", 1016, "Transport: Stop", "button"),
        Control(43, "REW", "Rewind", 40084, "Transport: Rewind a little bit", "button"),
        Control(44, "FF", "Fast forward", 40085, "Transport: Fast forward a little bit", "button"),
        Control(45, "REC", "Record", 1013, "Transport: Record", "button"),
        Control(46, "CYCLE", "Repeat on-off", 1068, "Transport: Toggle repeat", "button"),
        Control(58, "TRACK <", "Previous track", 40286, "Track: Go to previous track", "button"),
        Control(59, "TRACK >", "Next track", 40285, "Track: Go to next track", "button"),
        Control(60, "MARKER SET", "Marker at play position", 40157,
                "Markers: Insert marker at current position", "button"),
        Control(61, "MARKER <", "Previous marker", 40172, "Markers: Go to previous marker/project start", "button"),
        Control(62, "MARKER >", "Next marker", 40173, "Markers: Go to next marker/project end", "button"),
    ]
    return tuple(out)


CONTROLS: tuple[Control, ...] = _controls()

# Register the layout's actions with the studio keys' merge machinery.
for _c in CONTROLS:
    keys.ACTIONS[_c.key] = keys.Action(
        _c.key, f"nanoKONTROL2 {_c.name}: {_c.label}",
        command="" if _c.script else str(_c.command), reaper_name=_c.reaper_name,
        script=_c.script, scr_id=_c.scr_id if _c.script else None)
del _c


def bindings() -> list[keys.Binding]:
    out = []
    for c in CONTROLS:
        mods, code = c.midi()
        out.append(keys.Binding(f"nanoKONTROL2 {c.name} ({keys.describe_midi(mods, code)})", mods, code,
                                c.key, label=keys.describe_midi(mods, code)))
    return out


def wrapper_text(c: Control) -> str:
    return (f"-- {c.script[:-4]}: the nanoKONTROL2's {c.name} button (MIDI channel {CHANNEL}, CC {c.cc})\n"
            f"-- does what \"{c.reaper_name}\" ({c.command}) does.\n"
            f"-- Installed by reaper-suite; the work is done in {MODULE}. One script per\n"
            "-- button, because REAPER runs a script at most once per moment.\n"
            f"local path = reaper.GetResourcePath() .. \"/Scripts/NIRUX/{MODULE}\"\n"
            "local ok, M = pcall(dofile, path)\n"
            "if not ok or type(M) ~= \"table\" then\n"
            "  reaper.ShowConsoleMsg(\"NIRUX nanoKONTROL2: could not load \" .. path .. \"\\n\")\n"
            "  return\n"
            "end\n"
            f"M.press({c.cc})\n")


def files() -> dict[str, str]:
    """Installed name -> contents, for Scripts/NIRUX."""
    try:
        out = {MODULE: keys._read(keys.LUA_DIR / MODULE)}
    except OSError:
        return {}   # a half-done self-update: the next one brings the module
    for c in CONTROLS:
        if c.script:
            out[c.script] = wrapper_text(c)
    return out


# --------------------------------------------------------------------------
# Scripts and the startup block
# --------------------------------------------------------------------------

def scripts_dir(rdir: Path) -> Path:
    return rdir / "Scripts" / keys.SCRIPTS_SUBDIR


def installed(rdir: Path) -> bool:
    return (scripts_dir(rdir) / MODULE).is_file()


def install_files(rdir: Path) -> list[str]:
    """The module and the button scripts; identical files are left alone."""
    dest = scripts_dir(rdir)
    done = []
    for name, content in files().items():
        target = dest / name
        try:
            same = target.is_file() and keys._read(target) == content
        except OSError:
            same = False
        if not same:
            dest.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(content, encoding="utf-8")
            tmp.replace(target)
            done.append(f"script {name}")
    return done


def refresh_files(rdir: Path) -> list[str]:
    """Bring an existing install up to date (after a reaper-suite update)."""
    return install_files(rdir) if installed(rdir) else []


def remove_files(rdir: Path) -> list[str]:
    dest = scripts_dir(rdir)
    done = []
    for name in files():
        target = dest / name
        if target.exists():
            target.unlink()
            done.append(f"removed {name}")
    # Button scripts of an older layout (renamed controls).
    if dest.is_dir():
        for p in dest.glob(f"{WRAPPER_PREFIX}*.lua"):
            p.unlink()
            done.append(f"removed {p.name}")
    return done


def startup_path(rdir: Path) -> Path:
    return rdir / "Scripts" / studio.STARTUP_NAME


def startup_has_block(rdir: Path) -> bool:
    try:
        return STARTUP_BEGIN in keys._read(startup_path(rdir))
    except OSError:
        return False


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
    return ["start the feedback with REAPER (Scripts/__startup.lua)"]


def remove_startup(rdir: Path) -> list[str]:
    path = startup_path(rdir)
    if not path.exists():
        return []
    old = keys._read(path)
    new = studio.remove_block(old, STARTUP_BEGIN, STARTUP_END)
    if new == old:
        return []
    if new.strip():
        keys.write_atomic(path, new)
    else:
        path.unlink()
    return ["removed the start block from __startup.lua"]


# --------------------------------------------------------------------------
# The MIDI input: REAPER's device cache and the midiins bit masks
# --------------------------------------------------------------------------
#
# Checked in REAPER 7.82 on JACK (PipeWire), by placing a test client at
# chosen cache indexes and watching which bits make REAPER open it:
#
# * The device list REAPER uses is the [mididevcache] of
#   reaper-midihw-linux.ini on JACK (linux_audio_mode=0) and of
#   reaper-midihw-alsa.ini on ALSA (linux_audio_mode=1); inN= are inputs.
#   Indexes 62 and 63 are never devices (62 is the Virtual MIDI Keyboard);
#   new devices go to 64 and up.
# * reaper.ini keeps one bit per input in four 32-bit words, KEY, KEY_h,
#   KEY_x and KEY_x_h (bits 0-31, 32-63, 64-95, 96-127), written as signed
#   numbers. The bit of input N is N for N < 62 and N - 2 for N >= 64.
#   midiins is "Enable input", midiins_cs "Enable input for control
#   messages" (actions); midiins_cs alone makes a control-only input.
# * REAPER reads KEY_h only when KEY itself is in the file, so a missing
#   base key is added as 0 next to a bit we set.

MIDIHW = {"0": "reaper-midihw-linux.ini", "1": "reaper-midihw-alsa.ini"}
AUDIO_NAMES = {"0": "JACK", "1": "ALSA", "2": "Dummy Audio", "3": "PulseAudio"}
FAMILIES = ("midiins", "midiins_cs")
WORDS = ("", "_h", "_x", "_x_h")
_IN_RE = re.compile(r"^\s*in(\d+)\s*=(.*)$", re.I)


def bit_position(index: int) -> int | None:
    """The midiins bit of REAPER MIDI input `index` (None for 62/63)."""
    if index < 0 or index in (62, 63) or index > 129:
        return None
    return index if index < 62 else index - 2


def bit_key(family: str, index: int) -> tuple[str, int] | None:
    """("midiins_x", 1 << 0) for input 66, say."""
    pos = bit_position(index)
    if pos is None:
        return None
    return family + WORDS[pos // 32], 1 << (pos % 32)


def _u32(value: str | None) -> int:
    try:
        return int((value or "0").strip()) & 0xFFFFFFFF
    except ValueError:
        return 0


def _s32(value: int) -> str:
    value &= 0xFFFFFFFF
    return str(value - (1 << 32) if value >= 1 << 31 else value)


def cache_inputs(text: str) -> list[tuple[int, str]]:
    """The inputs of a REAPER MIDI device cache: [(index, name)]."""
    out = []
    in_cache = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            in_cache = s.lower() == "[mididevcache]"
            continue
        m = _IN_RE.match(line) if in_cache else None
        if m:
            out.append((int(m.group(1)), m.group(2).strip()))
    return out


def find_device(text: str) -> tuple[int, str] | None:
    """Our input in a device cache. A name REAPER saw while two clients had
    the same name carries a "-NNNN" suffix; the plain one is preferred."""
    found = [(i, n) for i, n in cache_inputs(text)
             if DEVICE.lower() in n.lower() and "(playback)" not in n.lower() and bit_position(i) is not None]
    if not found:
        return None
    plain = [x for x in found if x[1].rstrip().lower().endswith("(capture)") or "(" not in x[1]]
    return sorted(plain or found)[0]


def audio_mode(ini_text: str) -> str | None:
    v = studio.ini_get(ini_text, studio.MAIN_SECTION, "linux_audio_mode")
    return v.strip() if v is not None else None


def bits_on(ini_text: str, index: int) -> dict[str, bool]:
    out = {}
    for fam in FAMILIES:
        k, bit = bit_key(fam, index)
        out[fam] = bool(_u32(studio.ini_get(ini_text, studio.MAIN_SECTION, k)) & bit)
    return out


def enable_bits(ini_text: str, index: int) -> tuple[str, dict[str, int], list[str]]:
    """Turn on input and control for REAPER MIDI input `index`. Returns the
    new text, {key: bit we set} (bits that were already on are not ours) and
    the keys we added (missing base keys, as 0)."""
    text = ini_text
    set_bits: dict[str, int] = {}
    added: list[str] = []
    for fam in FAMILIES:
        k, bit = bit_key(fam, index)
        if k != fam and studio.ini_get(text, studio.MAIN_SECTION, fam) is None:
            text = studio.ini_set(text, studio.MAIN_SECTION, fam, "0")
            added.append(fam)
        if studio.ini_get(text, studio.MAIN_SECTION, k) is None:
            added.append(k)
        cur = _u32(studio.ini_get(text, studio.MAIN_SECTION, k))
        if not cur & bit:
            text = studio.ini_set(text, studio.MAIN_SECTION, k, _s32(cur | bit))
            set_bits[k] = bit
    return text, set_bits, added


def clear_bits(ini_text: str, set_bits: dict[str, int], added: list[str]) -> str:
    """Undo enable_bits: clear the bits we set (if still on) and drop the
    keys we added when they are 0 again."""
    text = ini_text
    for k, bit in set_bits.items():
        v = studio.ini_get(text, studio.MAIN_SECTION, k)
        if v is not None and _u32(v) & bit:
            text = studio.ini_set(text, studio.MAIN_SECTION, k, _s32(_u32(v) & ~bit))
    for k in added:
        v = studio.ini_get(text, studio.MAIN_SECTION, k)
        if v is not None and _u32(v) == 0:
            text = _ini_del(text, studio.MAIN_SECTION, k)
    return text


def _ini_del(text: str, section: str, key: str) -> str:
    lines = text.splitlines(keepends=True)
    span = studio._section_span(lines, section)
    if not span:
        return text
    for i in range(span[0] + 1, span[1]):
        k, sep, _ = lines[i].partition("=")
        if sep and studio._same(k, key):
            del lines[i]
            return "".join(lines)
    return text


def input_state(rdir: Path, st: dict | None = None) -> dict:
    """Where REAPER stands with the MIDI input, for status and apply.
    status: enabled | ready (seen, waits to be enabled) | disabled (it was
    enabled, then turned off in REAPER: left alone) | not_seen | not_jack |
    no_config."""
    st = st or {}
    ini_path = rdir / "reaper.ini"
    out = {"status": "no_config", "device": None, "index": None, "cache": None,
           "audio": None, "input": False, "control": False}
    try:
        ini = keys._read(ini_path)
    except OSError:
        return out
    mode = audio_mode(ini)
    out["audio"] = AUDIO_NAMES.get(mode or "", mode)
    cache_name = MIDIHW.get(mode or "")
    if not cache_name:
        out["status"] = "not_jack"
        return out
    out["cache"] = cache_name
    try:
        cache = keys._read(rdir / cache_name)
    except OSError:
        cache = ""
    dev = find_device(cache)
    if not dev:
        out["status"] = "not_seen"
        return out
    index, name = dev
    out.update(device=name, index=index)
    on = bits_on(ini, index)
    out["input"], out["control"] = on["midiins"], on["midiins_cs"]
    if on["midiins"] and on["midiins_cs"]:
        out["status"] = "enabled"
    elif any(r.get("index") == index and r.get("cache") == cache_name for r in st.get("inputs", [])):
        out["status"] = "disabled"
    else:
        out["status"] = "ready"
    return out


HINT_NOT_SEEN = ("not seen yet: start REAPER once with the service running, then the next nirux update "
                 "enables it (or in REAPER: Preferences > Audio > MIDI Inputs, right-click "
                 f"\"{DEVICE}\", Enable input, and Enable input for control messages)")
HINT_NOT_JACK = ("REAPER is not on JACK: the NIRUX nanoKONTROL2 port shows up in REAPER through "
                 "PipeWire's JACK (Preferences > Audio > Device: JACK)")
HINT_DISABLED = ("turned off in REAPER after reaper-suite enabled it: left alone "
                 "(reaper-suite --nanok2 apply turns it on again)")


def hint(status: str) -> str:
    return {"not_seen": HINT_NOT_SEEN, "not_jack": HINT_NOT_JACK, "disabled": HINT_DISABLED,
            "ready": "seen by REAPER: enabled by the next run with REAPER closed",
            "enabled": "enabled (input and control messages)",
            "no_config": "no reaper.ini"}.get(status, "")


def enable_input(rdir: Path, st: dict, res: keys.Result, *, force: bool = False) -> None:
    """Turn the input on once REAPER has seen it. A device enabled once and
    then turned off in REAPER stays off unless forced."""
    state = input_state(rdir, st)
    if state["status"] == "enabled":
        return
    if state["status"] == "disabled" and not force:
        return
    if state["status"] not in ("ready", "disabled"):
        return
    ini_path = rdir / "reaper.ini"
    old = keys._read(ini_path)
    new, set_bits, added = enable_bits(old, state["index"])
    if new == old:
        return
    problems = studio.verify_ini_edit(old, new, {studio.MAIN_SECTION: set(set_bits) | set(added)})
    if problems:
        raise studio.IniError("reaper.ini edit refused: " + "; ".join(problems))
    b = keys.backup(ini_path, "nanok2")
    if b:
        res.backups.append(str(b))
    keys.write_atomic(ini_path, new)
    st.setdefault("inputs", []).append({
        "cache": state["cache"], "index": state["index"], "name": state["device"],
        "bits": set_bits, "added": added, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    res.done.append(f"{rdir}: MIDI input \"{state['device']}\" (#{state['index']}): "
                    "Enable input + Enable input for control messages")


def disable_input(rdir: Path, st: dict, res: keys.Result) -> None:
    records = st.get("inputs", [])
    if not records:
        return
    ini_path = rdir / "reaper.ini"
    try:
        old = keys._read(ini_path)
    except OSError:
        return
    new = old
    for r in records:
        new = clear_bits(new, {k: int(v) for k, v in r.get("bits", {}).items()}, r.get("added", []))
    if new != old:
        allowed = set()
        for r in records:
            allowed |= set(r.get("bits", {})) | set(r.get("added", []))
        problems = studio.verify_ini_edit(old, new, {studio.MAIN_SECTION: allowed})
        if problems:
            raise studio.IniError("reaper.ini edit refused: " + "; ".join(problems))
        b = keys.backup(ini_path, "nanok2")
        if b:
            res.backups.append(str(b))
        keys.write_atomic(ini_path, new)
        res.done.append(f"{rdir}: MIDI input \"{DEVICE}\": the bits reaper-suite set are off again")
    st["inputs"] = []


# --------------------------------------------------------------------------
# Apply, off, status (per resource directory; the caller checks that
# REAPER is closed and saves the state)
# --------------------------------------------------------------------------

def nk_state(dir_st: dict) -> dict:
    return dir_st.setdefault("nanok2", {})


def due(rdir: Path, dir_st: dict) -> bool:
    """Something to write once REAPER is closed."""
    st = dir_st.get("nanok2", {})
    if st.get("off"):
        return False
    if (st.get("version") or 0) < NANOK2_VERSION or not installed(rdir) or not startup_has_block(rdir):
        return True
    return input_state(rdir, st)["status"] == "ready"


def apply(rdir: Path, dir_st: dict, *, force: bool = False, turn_on: bool = False) -> keys.Result:
    """Install and keep current; the layout once per layout version (or
    again with force); the MIDI input once seen. Nothing while it is off,
    unless turn_on (--nanok2 apply)."""
    res = keys.Result()
    st = nk_state(dir_st)
    if st.get("off") and not turn_on:
        return res
    res.done += [f"{rdir}: {x}" for x in install_files(rdir)]
    res.done += [f"{rdir}: {x}" for x in ensure_startup(rdir)]
    if force or (st.get("version") or 0) < NANOK2_VERSION:
        kb_path = rdir / keys.KB_NAME
        kb = keys.parse_kb(keys._read(kb_path) if kb_path.exists() else "")
        plan = keys.plan_bindings(kb, bindings())
        if plan.changes:
            added = keys._write_plan(rdir, plan, res, "nanok2")
            st["added"] = sorted(set(st.get("added", [])) | set(added))
            res.done.append(f"{rdir}: nanoKONTROL2 layout: {len(plan.add_keys)} MIDI shortcuts")
        res.skipped += [f"{rdir}: {x}" for x in plan.skipped]
        st.update({"version": NANOK2_VERSION, "skipped": plan.skipped,
                   "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    st["off"] = False
    st.pop("off_by", None)
    enable_input(rdir, st, res, force=turn_on)
    return res


def off(rdir: Path, dir_st: dict, *, by: str = "nanok2") -> keys.Result:
    """Remove everything the layout added. `by`: "nanok2" (--nanok2 off) or
    "keys" (--keys off; --keys on brings it back, an own off stays)."""
    res = keys.Result()
    st = nk_state(dir_st)
    if not st.get("off"):
        st["off_by"] = by
    kb_path = rdir / keys.KB_NAME
    added = st.get("added", [])
    if added and kb_path.exists():
        old = keys._read(kb_path)
        new, removed = keys.remove_lines(old, added)
        if new != old:
            b = keys.backup(kb_path, "nanok2")
            if b:
                res.backups.append(str(b))
            keys.write_atomic(kb_path, new)
        res.done += [f"{rdir}: removed {x}" for x in removed]
        st["added"] = [x for x in added if keys.norm(x) not in set(removed)]
    res.done += [f"{rdir}: {x}" for x in remove_startup(rdir)]
    res.done += [f"{rdir}: {x}" for x in remove_files(rdir)]
    disable_input(rdir, st, res)
    st.update({"off": True, "version": None})
    return res


def binding_rows(rdir: Path, kb: keys.Kb | None = None) -> list[dict]:
    if kb is None:
        kb_path = rdir / keys.KB_NAME
        kb = keys.parse_kb(keys._read(kb_path) if kb_path.exists() else "")
    rows = []
    for c in CONTROLS:
        action = keys.ACTIONS[c.key]
        command, _ = keys.resolve(action, kb)
        mods, code = c.midi()
        have = kb.keys.get(keys.Kb.identity(mods, code, keys.MAIN))
        if have == command:
            status = "set"
        elif have is not None:
            status = "skipped: yours (" + keys.command_label(have, kb) + ")"
        else:
            status = "not set"
        rows.append({"control": c.name, "cc": c.cc, "action": c.label, "command": c.command,
                     "reaper_action": c.reaper_name, "midi": keys.describe_midi(mods, code), "status": status})
    return rows


def dir_status(rdir: Path, dir_st: dict | None = None) -> dict:
    dir_st = dir_st or {}
    st = dir_st.get("nanok2", {})
    inp = input_state(rdir, st)
    inp["hint"] = hint(inp["status"])
    rows = binding_rows(rdir)
    return {"path": str(rdir), "off": bool(st.get("off")), "applied": st.get("version"),
            "due": due(rdir, dir_st),
            "bindings_set": sum(r["status"] == "set" for r in rows), "bindings_total": len(rows),
            "bindings": rows, "scripts": installed(rdir), "startup": startup_has_block(rdir),
            "input": inp}


def state_file() -> str | None:
    run = os.environ.get("XDG_RUNTIME_DIR")
    return str(Path(run, *STATE_REL)) if run else None


def status(version: str = "") -> dict:
    state = keys.load_state()
    dirs = [dir_status(d, state.get("dirs", {}).get(str(d), {})) for d in keys.resource_dirs()]
    sf = state_file()
    return {"format": 1, "version": version, "layout_version": NANOK2_VERSION,
            "keys_version": keys.KEYS_VERSION, "device": DEVICE, "channel": CHANNEL,
            "reaper_running": keys.reaper_running(), "state_file": sf,
            "state_file_present": bool(sf and Path(sf).is_file()),
            "dirs": dirs, "pending": any(d["due"] for d in dirs),
            "command": ["reaper-suite", "--nanok2", "apply", "--yes"],
            "exit_codes": {"ok": 0, "failed": 1, "reaper_running": keys.EXIT_REAPER_RUNNING,
                           "no_config": keys.EXIT_NO_CONFIG}}


# --------------------------------------------------------------------------
# The --nanok2 subcommands
# --------------------------------------------------------------------------

def run(cmd: str, *, dirs: list[Path] | None = None, running: bool | None = None) -> keys.Result:
    """`apply` (clears an earlier off, writes everything) or `off`."""
    res = keys.Result()
    dirs = keys.resource_dirs() if dirs is None else dirs
    if not dirs:
        res.code = keys.EXIT_NO_CONFIG
        return res
    running = keys.reaper_running() if running is None else running
    if running:
        res.code = keys.EXIT_REAPER_RUNNING
        res.deferred = [str(d) for d in dirs]
        return res
    state = keys.load_state()
    for rdir in dirs:
        dir_st = keys.dir_state(state, rdir)
        try:
            r = off(rdir, dir_st) if cmd == "off" else apply(rdir, dir_st, force=True, turn_on=True)
        except (OSError, keys.KbError, studio.IniError) as exc:
            res.failed.append(f"{rdir}: {exc}")
            continue
        finally:
            state.setdefault("format", 1)
            keys.save_state(state)
        res.done += r.done
        res.skipped += r.skipped
        res.backups += r.backups
    if res.failed:
        res.code = 1
    return res
