"""Studio keys and the FCB1010 pedal layout, for reaper-suite.

Studio keys: a versioned set of keyboard shortcuts written into REAPER's
reaper-kb.ini, applied once per keys version like the studio defaults, only
while REAPER is closed (REAPER rewrites reaper-kb.ini when it exits).

* Merge, never clobber: our ACT, SCR and KEY lines are added; a line that is
  already there (same IDs) is not added twice; a key combination you bound to
  a different action keeps your binding and is reported as skipped.
* A timestamped backup of reaper-kb.ini is written next to it before every
  write, and the lines we added are remembered, so `--keys off` removes those
  and nothing else.

Pedal layout: a two-bank layout for a Behringer FCB1010 (any firmware, any
MIDI channel) whose switches and expression pedals are learned one by one
from the board itself (ALSA sequencer, see reaperalsa.py). The learned
mapping is stored in the REAPER resource directory (reaper-suite-pedal.json,
part of reaper-suite's shared profiles) and written into reaper-kb.ini as
REAPER's own MIDI shortcuts, so REAPER runs the actions natively and no
script has to watch the MIDI input.

Every command ID and every reaper-kb.ini encoding here was checked against
REAPER 7.82 itself (action list dumped with kbd_enumerateActions, shortcuts
read back with GetActionShortcutDesc, MIDI bindings driven through
StuffMIDIMessage's control path); see the README.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import reaperlib as core
from reaperstudio import IniError

KEYS_VERSION = 2   # 2: the KORG nanoKONTROL2 layout (reapernanok2.py)
STATE_FILE = "studio-keys.json"
PEDAL_FILE = "reaper-suite-pedal.json"
KB_NAME = "reaper-kb.ini"
EXIT_REAPER_RUNNING = 75
EXIT_NO_CONFIG = 76
MAIN = 0   # the Main section of the action list

SCRIPTS_SUBDIR = "NIRUX"


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Action:
    """Something a key or a pedal runs.

    command: a REAPER command ID ("40364") or a named one ("_4fbf...").
    act: (custom action ID, name, command list) when it is a custom action.
    script: the installed script name (in Scripts/NIRUX) when it is a
      ReaScript; scr_id is the command ID we register it under, unless
      REAPER already lists the script under another one."""
    key: str
    label: str
    command: str = ""
    reaper_name: str = ""
    act: tuple[str, str, str] | None = None
    script: str | None = None
    scr_id: str | None = None


def _custom_id(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


# The owner's own custom actions (IDs kept exactly, so a configuration that
# has them gets no duplicate) and ours.
RETAKE_ID = "4fbf38c97317e54060e57b70707b278a"
STOP_SAVE_ID = "18d2208583d720ce9c5fa55c7a010d56"
SAVE_RETAKE_ID = _custom_id("reaper-suite studio keys: REC: SAVE & REC AGAIN")

ACTIONS: dict[str, Action] = {a.key: a for a in (
    Action("retake", "Delete the take and record again",
           act=(RETAKE_ID, "Custom: REC: DEL & REC AGAIN", "40668 1013"),
           reaper_name="Transport: Stop (DELETE all recorded media), then Transport: Record"),
    Action("stop_save", "Stop and save the take",
           act=(STOP_SAVE_ID, "Custom: REC: STOP & SAVE", "40667"),
           reaper_name="Transport: Stop (save all recorded media)"),
    Action("save_retake", "Save the take and record again at once",
           act=(SAVE_RETAKE_ID, "Custom: REC: SAVE & REC AGAIN", "40667 1013"),
           reaper_name="Transport: Stop (save all recorded media), then Transport: Record"),
    Action("metronome", "Metronome on/off", "40364", "Options: Toggle metronome"),
    Action("countin", "Count-in before recording on/off",
           script="NIRUX - Toggle count-in.lua", scr_id="NIRUX_TOGGLE_COUNTIN",
           reaper_name="Metronome setting 'Count-in before recording' (projmetroen bit 16)"),
    Action("preroll", "Pre-roll before recording on/off", "41819", "Pre-roll: Toggle pre-roll on record"),
    Action("arm", "Arm/disarm the selected tracks", "9", "Track: Toggle record arm for selected tracks"),
    Action("monitor", "Input monitoring on/off for the selected tracks",
           script="NIRUX - Toggle input monitoring.lua", scr_id="NIRUX_TOGGLE_INPUT_MONITORING",
           reaper_name="Track record monitor on/off (I_RECMON)"),
    Action("new_track", "New track with an Auto Color prefix (V, G, D, B, K ...)",
           script="NIRUX - New track (named).lua", scr_id="NIRUX_NEW_TRACK",
           reaper_name="Insert a named track below the selection"),
    Action("masterlab", "NIRUX Send to MASTERLAB",
           script="NIRUX - Send to MASTERLAB.lua", scr_id="NIRUX_SEND_TO_MASTERLAB",
           reaper_name="NIRUX - Send to MASTERLAB"),
    Action("panic", "Panic: all notes off", "40345",
           "Send all-notes-off and all-sounds-off to all MIDI outputs/plug-ins"),
    Action("play_stop", "Play/stop", "40044", "Transport: Play/stop"),
    Action("undo", "Undo", "40029", "Edit: Undo"),
    Action("go_start", "Previous marker, then the project start", "40172",
           "Markers: Go to previous marker/project start"),
    Action("repeat", "Loop (repeat) on/off", "1068", "Transport: Toggle repeat"),
    Action("marker", "Marker at the play position", "40157", "Markers: Insert marker at current position"),
    Action("prev_track", "Select the previous track", "40286", "Track: Go to previous track"),
    Action("next_track", "Select the next track", "40285", "Track: Go to next track"),
    Action("mute", "Mute the selected tracks", "6", "Track: Toggle mute for selected tracks"),
    Action("solo", "Solo the selected tracks", "7", "Track: Toggle solo for selected tracks"),
    Action("prev_take", "Previous take", "40126", "Take: Switch items to previous take"),
    Action("next_take", "Next take", "40125", "Take: Switch items to next take"),
    Action("master_volume", "Master volume (smoothed)",
           script="NIRUX - Pedal master volume.lua", scr_id="NIRUX_PEDAL_MASTER_VOLUME",
           reaper_name="Master track volume, -60 dB to 0 dB, glides 30 dB/s"),
    Action("metronome_volume", "Metronome volume (smoothed)",
           script="NIRUX - Pedal metronome volume.lua", scr_id="NIRUX_PEDAL_METRONOME_VOLUME",
           reaper_name="Metronome volume, -40 dB to 0 dB, glides 30 dB/s"),
)}

# Installed script name -> source file in scripts/lua. The studio keys and
# the pedal actions need these; reaperstudio installs the same files.
KEY_SCRIPT_FILES = {
    "nirux_studiokeys.lua": "nirux_studiokeys.lua",
    "NIRUX - Toggle count-in.lua": "nirux_key_countin.lua",
    "NIRUX - Toggle input monitoring.lua": "nirux_key_monitor.lua",
    "NIRUX - New track (named).lua": "nirux_key_newtrack.lua",
    "NIRUX - Pedal master volume.lua": "nirux_pedal_master.lua",
    "NIRUX - Pedal metronome volume.lua": "nirux_pedal_metronome.lua",
}
# Send to MASTERLAB's script needs its worker next to it.
SCRIPT_NEEDS = {
    "NIRUX - Send to MASTERLAB.lua": {"nirux_send_to_masterlab.lua": "nirux_send_to_masterlab.lua",
                                      "NIRUX - Send to MASTERLAB.lua": "nirux_send_to_masterlab_run.lua"},
}
LUA_DIR = Path(__file__).resolve().parent / "lua"


# --------------------------------------------------------------------------
# The keys
# --------------------------------------------------------------------------

# reaper-kb.ini KEY lines: "KEY <modifiers> <key> <command> <section>".
# Modifiers 1 = a plain key, 5 = Shift, 17 = Alt, 9 = Ctrl, 25 = Ctrl+Alt
# (each with the virtual-key flag 1); keys are Windows virtual-key codes (E 69, F3 114).
@dataclass(frozen=True)
class Key:
    combo: str
    mods: int
    code: int
    action: str
    since: int = 1
    overrides: str | None = None   # REAPER's default for this key (7.82), if any

    def line(self, command: str) -> str:
        return f"KEY {self.mods} {self.code} {command} {MAIN}"


KEYS: tuple[Key, ...] = (
    Key("E", 1, 69, "retake", overrides="Item: Open item inline editors"),
    Key("Alt+E", 17, 69, "stop_save"),
    Key("Shift+E", 5, 69, "save_retake", overrides="Item: Show FX chain for item take"),
    Key("C", 1, 67, "metronome"),
    Key("Shift+C", 5, 67, "countin",
        overrides="Tempo envelope: Insert tempo/time signature change marker at edit cursor..."),
    Key("Ctrl+Alt+C", 25, 67, "preroll"),
    Key("R", 1, 82, "arm", overrides="Transport: Toggle repeat"),
    Key("I", 1, 73, "monitor"),
    Key("N", 1, 78, "new_track", overrides="Item edit: Toggle nudge/Set dialog"),
    Key("Alt+M", 17, 77, "masterlab",
        overrides="Item properties: Toggle items/tracks mute (depending on focus)"),
    Key("F3", 1, 114, "panic"),   # REAPER's own default for the same action
)


# --------------------------------------------------------------------------
# The pedal layout (Behringer FCB1010: two banks of ten switches, two
# expression pedals)
# --------------------------------------------------------------------------

BANKS: dict[int, tuple[str, tuple[str, ...]]] = {
    0: ("Record", ("retake", "stop_save", "save_retake", "play_stop", "undo",
                   "metronome", "countin", "go_start", "repeat", "marker")),
    1: ("Tracks", ("prev_track", "next_track", "arm", "monitor", "mute",
                   "solo", "prev_take", "next_take", "masterlab", "panic")),
}
PEDALS: dict[str, str] = {"A": "master_volume", "B": "metronome_volume"}
# Which key on the computer keyboard does the same (for the cheat sheet).
KEY_FOR = {k.action: k.combo for k in KEYS}


def slot_name(slot: str) -> str:
    """"0:1" -> "bank 0, switch 1"; "A" -> "expression pedal A"."""
    if slot in PEDALS:
        return f"expression pedal {slot}"
    bank, switch = slot.split(":")
    return f"bank {bank} switch {switch}"


def slot_action(slot: str) -> str:
    if slot in PEDALS:
        return PEDALS[slot]
    bank, switch = slot.split(":")
    return BANKS[int(bank)][1][int(switch) - 1]


def all_slots() -> list[str]:
    return [f"{b}:{i + 1}" for b in sorted(BANKS) for i in range(10)] + list(PEDALS)


# MIDI messages as reaper-kb.ini stores them (checked in REAPER 7.82):
#   Program Change: modifiers 192 + channel-1, key 8192 + program
#   Note On:        modifiers 144 + channel-1, key 16256 + note
#   CC:             modifiers 176 + channel-1, key cc + 256 * mode, where
#                   mode 0 is absolute (every value runs the action, value
#                   passed to scripts) and mode 1 is relative (value 0 does
#                   not run it). A switch that sends CC 127 on press and 0 on
#                   release therefore gets mode 1: one press, one action.
# REAPER treats a MIDI shortcut as the status byte plus the first data byte
# (the low 7 bits of the key); the higher bits are flags.
def midi_key(kind: str, channel: int, number: int, *, expression: bool = False) -> tuple[int, int]:
    ch = max(1, min(16, int(channel))) - 1
    number = int(number) & 127
    if kind == "pc":
        return 192 + ch, 8192 + number
    if kind == "note":
        return 144 + ch, 16256 + number
    if kind == "cc":
        return 176 + ch, number if expression else number + 256
    raise ValueError(kind)


def describe_midi(mods: int, code: int) -> str:
    status, ch = mods & 0xF0, (mods & 0x0F) + 1
    n = code & 127
    what = {0xC0: f"PC {n}", 0x90: f"Note {n}", 0xB0: f"CC {n}"}.get(status, f"MIDI {mods}/{code}")
    return f"MIDI Chan {ch} {what}"


# --------------------------------------------------------------------------
# reaper-kb.ini parsing
# --------------------------------------------------------------------------

def tokens(line: str) -> list[str]:
    """Split a reaper-kb.ini line. REAPER quotes a field with ", ' or `
    (whichever the text does not contain) and puts a comment after a tab and
    '#' on KEY lines."""
    out: list[str] = []
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c in " \t":
            i += 1
            continue
        if c == "#" and out and out[0] == "KEY":
            break
        if c in "\"'`":
            j = i + 1
            while j < n and not (line[j] == c and (j + 1 == n or line[j + 1] in " \t\r\n")):
                j += 1
            out.append(line[i + 1:j])
            i = j + 1
            continue
        j = i
        while j < n and line[j] not in " \t":
            j += 1
        out.append(line[i:j])
        i = j
    return out


def norm(line: str) -> str:
    """A line without REAPER's comment and with single spaces, for comparing
    what we wrote with what REAPER wrote back."""
    t = tokens(line.rstrip("\r\n"))
    if not t:
        return ""
    if t[0] == "KEY":
        return " ".join(t[:5])
    return line.split("\t #")[0].strip()


@dataclass
class Kb:
    text: str
    lines: list[str]
    acts: dict[str, str] = field(default_factory=dict)          # custom ID -> name
    scr_by_path: dict[str, str] = field(default_factory=dict)   # (section 0) path -> ID
    keys: dict[tuple[int, int, int], str] = field(default_factory=dict)  # identity -> command
    key_lines: dict[tuple[int, int, int], int] = field(default_factory=dict)

    @staticmethod
    def identity(mods: int, code: int, section: int) -> tuple[int, int, int]:
        if mods >= 128:   # MIDI: status byte and first data byte
            return mods, code & 127, section
        return mods, code, section


def parse_kb(text: str) -> Kb:
    kb = Kb(text=text, lines=text.splitlines(keepends=True))
    for i, raw in enumerate(kb.lines):
        t = tokens(raw.rstrip("\r\n"))
        if not t:
            continue
        try:
            if t[0] == "ACT" and len(t) >= 5:
                kb.acts[t[3]] = t[4]
            elif t[0] == "SCR" and len(t) >= 6 and int(t[2]) == MAIN:
                kb.scr_by_path[t[5]] = t[3]
            elif t[0] == "KEY" and len(t) >= 5:
                ident = Kb.identity(int(t[1]), int(t[2]), int(t[4]))
                kb.keys[ident] = t[3]
                kb.key_lines[ident] = i
        except ValueError:
            continue
    return kb


def script_path(script: str) -> str:
    return f"{SCRIPTS_SUBDIR}/{script}"


def resolve(action: Action, kb: Kb) -> tuple[str, list[str]]:
    """The command for an action in this reaper-kb.ini and the ACT/SCR lines
    it still needs."""
    need: list[str] = []
    if action.act:
        aid, name, cmds = action.act
        if aid not in kb.acts:
            need.append(f'ACT 0 {MAIN} "{aid}" "{name}" {cmds}')
        return "_" + aid, need
    if action.script:
        existing = kb.scr_by_path.get(script_path(action.script))
        if existing:
            return "_" + existing, need
        need.append(f'SCR 4 {MAIN} {action.scr_id} "Custom: {action.script}" "{script_path(action.script)}"')
        return "_" + action.scr_id, need
    return action.command, need


def reaper_text(action: Action) -> str:
    """The action's name as REAPER shows it in the action list."""
    if action.act:
        return action.act[1]
    if action.script:
        return "Script: " + action.script
    return action.reaper_name


def command_label(command: str, kb: Kb) -> str:
    if command == "0":
        return "nothing (a REAPER default you turned off)"
    if command.startswith("_") and command[1:] in kb.acts:
        return kb.acts[command[1:]]
    for a in ACTIONS.values():
        if a.command == command:
            return a.reaper_name
    return command


# --------------------------------------------------------------------------
# Planning and writing
# --------------------------------------------------------------------------

@dataclass
class Binding:
    """One shortcut we want: a key or a learned pedal message."""
    what: str            # "Shift+E" or "bank 0 switch 1 (Program Change 0 ...)"
    mods: int
    code: int
    action: str
    replace: str | None = None   # a line of yours we may replace (pedal learn, after asking)
    label: str = ""              # the key as REAPER names it in its comment ("Shift+E")
    overrides: bool = False      # REAPER has a default for this key


@dataclass
class Plan:
    add_meta: list[str] = field(default_factory=list)    # ACT/SCR lines
    add_keys: list[str] = field(default_factory=list)    # KEY lines
    remove: list[str] = field(default_factory=list)      # your lines replaced (pedal learn)
    present: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    scripts: set = field(default_factory=set)

    @property
    def changes(self) -> bool:
        return bool(self.add_meta or self.add_keys or self.remove)


def plan_bindings(kb: Kb, bindings: list[Binding]) -> Plan:
    plan = Plan()
    planned: dict[tuple[int, int, int], str] = {}
    for b in bindings:
        action = ACTIONS[b.action]
        command, need = resolve(action, kb)
        ident = Kb.identity(b.mods, b.code, MAIN)
        have = kb.keys.get(ident)
        if ident in planned:
            if planned[ident] != command:
                plan.skipped.append(f"{b.what}: used twice in this layout")
            continue
        if have == command:
            plan.present.append(f"{b.what}: {action.label}")
            planned[ident] = command
            continue
        if have is not None:
            theirs = kb.lines[kb.key_lines[ident]]
            if b.replace is None or norm(theirs) != norm(b.replace):
                plan.skipped.append(f"{b.what}: kept yours ({command_label(have, kb)})")
                continue
            plan.remove.append(norm(theirs))
        planned[ident] = command
        for line in need:
            if line not in plan.add_meta:
                plan.add_meta.append(line)
        # The comment REAPER itself writes after a KEY line (it rewrites it
        # anyway when it saves the file).
        parts = ["Main", b.label or b.what]
        if b.overrides:
            parts.append("OVERRIDE DEFAULT")
        parts.append(reaper_text(action))
        plan.add_keys.append(f"KEY {b.mods} {b.code} {command} {MAIN}\t\t # " + " : ".join(parts))
        if action.script:
            plan.scripts.add(action.script)
    return plan


def apply_plan(text: str, plan: Plan) -> str:
    """The new reaper-kb.ini text: ACT/SCR lines after the last ACT/SCR line
    (or first), KEY lines at the end, replaced lines out. Every other line
    stays byte for byte."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += nl
    drop = set(plan.remove)
    kept = [ln for ln in lines if not (drop and norm(ln) in drop)]
    pos = 0
    for i, ln in enumerate(kept):
        if ln.startswith(("ACT ", "SCR ")):
            pos = i + 1
    meta = [m + nl for m in plan.add_meta]
    keys = [k + nl for k in plan.add_keys]
    new = kept[:pos] + meta + kept[pos:] + keys
    out = "".join(new)
    check_edit(text, out, plan)
    return out


class KbError(Exception):
    pass


def check_edit(old: str, new: str, plan: Plan) -> None:
    """Refuse an edit that loses a line of yours (other than the ones the
    plan replaces) or adds anything but the planned lines."""
    old_lines = [norm(x) for x in old.splitlines() if x.strip()]
    new_lines = [norm(x) for x in new.splitlines() if x.strip()]
    removed = set(plan.remove)
    expect = [x for x in old_lines if x not in removed]
    added = set(norm(x) for x in plan.add_meta + plan.add_keys)
    rest = [x for x in new_lines if x not in added or x in expect]
    if rest != expect:
        raise KbError("reaper-kb.ini edit refused: it would change lines it should keep")
    extra = [x for x in new_lines if x not in expect and x not in added]
    if extra:
        raise KbError(f"reaper-kb.ini edit refused: unexpected line {extra[0]!r}")


def remove_lines(text: str, lines: list[str], restore: list[str] | None = None) -> tuple[str, list[str]]:
    """Take out the given lines (compared without REAPER's comments). ACT and
    SCR lines among them stay while any remaining KEY line still uses them.
    `restore` lines (yours, replaced earlier) go back in at the end."""
    want = {norm(x) for x in lines}
    keep: list[str] = []
    removed: list[str] = []
    for ln in text.splitlines(keepends=True):
        n = norm(ln)
        if n in want and n.startswith("KEY "):
            removed.append(n)
            continue
        keep.append(ln)
    used = set()
    for ln in keep:
        t = tokens(ln.rstrip("\r\n"))
        if t and t[0] == "KEY" and len(t) >= 4:
            used.add(t[3])
    final: list[str] = []
    for ln in keep:
        n = norm(ln)
        if n in want and n.startswith(("ACT ", "SCR ")):
            t = tokens(ln.rstrip("\r\n"))
            if len(t) >= 4 and "_" + t[3] not in used:
                removed.append(n)
                continue
        final.append(ln)
    out = "".join(final)
    if restore:
        nl = "\r\n" if "\r\n" in text else "\n"
        if out and not out.endswith(("\n", "\r")):
            out += nl
        have = {norm(x) for x in out.splitlines()}
        for r in restore:
            if norm(r) not in have:
                out += norm(r) + nl
    return out, removed


# --------------------------------------------------------------------------
# Files: state, backups, scripts
# --------------------------------------------------------------------------

def reaper_running() -> bool:
    return core.reaper_running()


def resource_dirs() -> list[Path]:
    import reaperstudio
    return reaperstudio.resource_dirs()


def _nk():
    """The nanoKONTROL2 module; None after a half-done self-update from a
    version that did not have it yet (the next update brings it)."""
    try:
        import reapernanok2
    except ImportError:
        return None
    return reapernanok2


def _state_path() -> Path:
    return core.STATE_DIR / STATE_FILE


def load_state() -> dict:
    try:
        data = json.loads(_state_path().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(path)


def dir_state(state: dict, rdir: Path) -> dict:
    return state.setdefault("dirs", {}).setdefault(str(rdir), {})


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="surrogateescape")


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".reaper-suite.tmp")
    tmp.write_text(text, encoding="utf-8", errors="surrogateescape", newline="")
    try:
        os.chmod(tmp, path.stat().st_mode & 0o7777)
    except OSError:
        pass
    tmp.replace(path)


def backup(path: Path, what: str = "keys") -> Path | None:
    """A timestamped copy next to the file (never overwrites one)."""
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.name}.reaper-suite-{what}-{stamp}.bak")
    n = 1
    while dest.exists():
        n += 1
        dest = path.with_name(f"{path.name}.reaper-suite-{what}-{stamp}-{n}.bak")
    dest.write_bytes(path.read_bytes())
    return dest


def install_scripts(rdir: Path, scripts: set) -> list[str]:
    """Put the scripts these bindings run into <resource>/Scripts/NIRUX (and
    the module they load). Existing identical files are left alone."""
    files: dict[str, str] = {}
    for s in scripts:
        if s in SCRIPT_NEEDS:
            files.update(SCRIPT_NEEDS[s])
        elif s in KEY_SCRIPT_FILES:
            files[s] = KEY_SCRIPT_FILES[s]
            files["nirux_studiokeys.lua"] = "nirux_studiokeys.lua"
    done = []
    dest = rdir / "Scripts" / SCRIPTS_SUBDIR
    for name, src in sorted(files.items()):
        source = LUA_DIR / src
        if not source.is_file():
            continue
        content = _read(source)
        target = dest / name
        try:
            same = target.is_file() and _read(target) == content
        except OSError:
            same = False
        if not same:
            dest.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(content, encoding="utf-8")
            tmp.replace(target)
            done.append(f"script {name}")
    return done


def refresh_scripts(rdir: Path) -> list[str]:
    """Bring the installed studio-key scripts up to date (only those there)."""
    dest = rdir / "Scripts" / SCRIPTS_SUBDIR
    have = {n for n in KEY_SCRIPT_FILES if (dest / n).is_file()}
    done = install_scripts(rdir, have - {"nirux_studiokeys.lua"}) if have else []
    nk = _nk()
    return done + (nk.refresh_files(rdir) if nk else [])


def key_bindings(since_after: int = 0) -> list[Binding]:
    return [Binding(k.combo, k.mods, k.code, k.action, label=k.combo, overrides=bool(k.overrides)) for k in KEYS
            if since_after < k.since <= KEYS_VERSION]


# --------------------------------------------------------------------------
# Studio keys: apply, off, status
# --------------------------------------------------------------------------

@dataclass
class Result:
    code: int = 0
    done: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    backups: list = field(default_factory=list)
    deferred: list = field(default_factory=list)


def _write_plan(rdir: Path, plan: Plan, res: Result, what: str) -> list[str]:
    kb_path = rdir / KB_NAME
    old = _read(kb_path) if kb_path.exists() else ""
    new = apply_plan(old, plan)
    res.done += install_scripts(rdir, plan.scripts)
    b = backup(kb_path, what)
    if b:
        res.backups.append(str(b))
    if kb_path.exists():
        write_atomic(kb_path, new)
    else:
        kb_path.write_text(new, encoding="utf-8")
    return [norm(x) for x in plan.add_meta + plan.add_keys]


def apply_keys(*, dirs: list[Path] | None = None, running: bool | None = None,
               force: bool = False) -> Result:
    """Apply what is due (once per keys version, per resource directory), and
    any pedal mapping that waits for REAPER to close. Writes nothing while
    REAPER runs (code 75)."""
    res = Result()
    dirs = resource_dirs() if dirs is None else dirs
    if not dirs:
        res.code = EXIT_NO_CONFIG
        return res
    running = reaper_running() if running is None else running
    state = load_state()
    if running:
        for rdir in dirs:
            st = state.get("dirs", {}).get(str(rdir), {})
            if ((not st.get("off") and (st.get("keys_version") or 0) < KEYS_VERSION) or pedal_pending(rdir)
                    or (_nk() is not None and _nk().due(rdir, st))):
                res.deferred.append(str(rdir))
        res.code = EXIT_REAPER_RUNNING
        return res
    for rdir in dirs:
        st = dir_state(state, rdir)
        try:
            if st.get("off") and not force:
                pass
            elif force or (st.get("keys_version") or 0) < KEYS_VERSION:
                kb_path = rdir / KB_NAME
                kb = parse_kb(_read(kb_path) if kb_path.exists() else "")
                since = 0 if force else (st.get("keys_version") or 0)
                plan = plan_bindings(kb, key_bindings(since))
                if plan.changes:
                    added = _write_plan(rdir, plan, res, "keys")
                    st["added"] = sorted(set(st.get("added", [])) | set(added))
                    res.done += [f"{rdir}: {x}" for x in plan.add_keys]
                res.skipped += [f"{rdir}: {x}" for x in plan.skipped]
                st.update({"keys_version": KEYS_VERSION, "off": False,
                           "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "skipped": plan.skipped})
                state.setdefault("format", 1)
                save_state(state)
            pedal_res = apply_pedal(rdir)
            res.done += pedal_res.done
            res.skipped += pedal_res.skipped
            res.backups += pedal_res.backups
            # The nanoKONTROL2 (keys version 2): its layout once, its scripts
            # kept current, and its MIDI input enabled once REAPER has seen it.
            nk = _nk()
            if nk is not None:
                nk_res = nk.apply(rdir, st, force=force)
                res.done += nk_res.done
                res.skipped += nk_res.skipped
                res.backups += nk_res.backups
            state.setdefault("format", 1)
            save_state(state)
        except (OSError, KbError, IniError) as exc:
            res.failed.append(f"{rdir}: {exc}")
    if res.failed:
        res.code = 1
    return res


def keys_off(*, dirs: list[Path] | None = None, running: bool | None = None) -> Result:
    """Remove exactly the lines the studio keys added, and stop applying
    them (until `--keys on`)."""
    res = Result()
    dirs = resource_dirs() if dirs is None else dirs
    if not dirs:
        res.code = EXIT_NO_CONFIG
        return res
    running = reaper_running() if running is None else running
    if running:
        res.code = EXIT_REAPER_RUNNING
        return res
    state = load_state()
    for rdir in dirs:
        st = dir_state(state, rdir)
        kb_path = rdir / KB_NAME
        try:
            added = st.get("added", [])
            if added and kb_path.exists():
                old = _read(kb_path)
                # Keep ACT/SCR lines a learned pedal still uses.
                new, removed = remove_lines(old, added)
                if new != old:
                    b = backup(kb_path, "keys")
                    if b:
                        res.backups.append(str(b))
                    write_atomic(kb_path, new)
                res.done += [f"{rdir}: removed {x}" for x in removed]
                st["added"] = [x for x in added if norm(x) not in set(removed)]
            nk = _nk()
            if nk is not None:
                nk_res = nk.off(rdir, st, by="keys")
                res.done += nk_res.done
                res.backups += nk_res.backups
            st["off"] = True
            st["keys_version"] = None
            state.setdefault("format", 1)
            save_state(state)
        except (OSError, IniError) as exc:
            res.failed.append(f"{rdir}: {exc}")
    if res.failed:
        res.code = 1
    return res


def keys_on(**kw) -> Result:
    state = load_state()
    for d in state.get("dirs", {}).values():
        if isinstance(d, dict):
            d["off"] = False
            nk_st = d.get("nanok2")
            if isinstance(nk_st, dict) and nk_st.get("off_by") == "keys":
                nk_st["off"] = False   # back with the keys; an own --nanok2 off stays
    if state:
        save_state(state)
    return apply_keys(force=True, **kw)


def key_status(rdir: Path, state: dict | None = None) -> dict:
    state = load_state() if state is None else state
    st = state.get("dirs", {}).get(str(rdir), {})
    kb_path = rdir / KB_NAME
    kb = parse_kb(_read(kb_path) if kb_path.exists() else "")
    rows = []
    for k in KEYS:
        action = ACTIONS[k.action]
        command, _ = resolve(action, kb)
        have = kb.keys.get(Kb.identity(k.mods, k.code, MAIN))
        if have == command:
            status = "set"
        elif have is not None:
            status = "skipped: yours (" + command_label(have, kb) + ")"
        else:
            status = "not set"
        rows.append({"key": k.combo, "action": action.label, "command": command,
                     "status": status, "overrides": k.overrides})
    return {"path": str(rdir), "applied": st.get("keys_version"), "off": bool(st.get("off")),
            "due": not st.get("off") and (st.get("keys_version") or 0) < KEYS_VERSION,
            "keys": rows, "pedal": pedal_summary(rdir, kb), "nanok2": _nk_summary(rdir, st)}


def _nk_summary(rdir: Path, st: dict) -> dict:
    nk = _nk()
    if nk is None:
        return {"off": False, "applied": None, "due": False, "bindings_set": 0, "bindings_total": 0,
                "scripts": False, "startup": False, "input": "unavailable",
                "input_hint": "reaper-suite is half updated: run reaper-suite --self-update again"}
    d = nk.dir_status(rdir, st)
    return {k: d[k] for k in ("off", "applied", "due", "bindings_set", "bindings_total", "scripts", "startup")} | {
        "input": d["input"]["status"], "input_hint": d["input"]["hint"]}


def key_rows_text(rows: list[dict], indent: int = 6) -> list[str]:
    """The key table of `--keys status`: columns as wide as their longest
    entry, so a long combination (Ctrl+Alt+C) does not push its row out."""
    kw = max((len(r["key"]) for r in rows), default=0)
    aw = max((len(r["action"]) for r in rows), default=0)
    return [f"{' ' * indent}{r['key']:<{kw}}  {r['action']:<{aw}}  {r['status']}".rstrip()
            for r in rows]


def status(version: str = "") -> dict:
    state = load_state()
    dirs = [key_status(d, state) for d in resource_dirs()]
    return {"format": 1, "version": version, "keys_version": KEYS_VERSION,
            "reaper_running": reaper_running(), "dirs": dirs,
            "pending": any(d["due"] or d["pedal"]["pending"] or d["nanok2"]["due"] for d in dirs),
            "keys_command": ["reaper-suite", "--keys", "apply", "--yes"],
            "exit_codes": {"ok": 0, "failed": 1, "reaper_running": EXIT_REAPER_RUNNING,
                           "no_config": EXIT_NO_CONFIG}}


# --------------------------------------------------------------------------
# Pedal mapping: storage and kb lines
# --------------------------------------------------------------------------

PEDAL_FORMAT = 1


def pedal_path(rdir: Path) -> Path:
    return rdir / PEDAL_FILE


def load_pedal(rdir: Path) -> dict:
    try:
        data = json.loads(pedal_path(rdir).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("format") != PEDAL_FORMAT:
        return {}
    data.setdefault("slots", {})
    return data


def save_pedal(rdir: Path, data: dict) -> None:
    data["format"] = PEDAL_FORMAT
    path = pedal_path(rdir)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def valid_message(m: object) -> bool:
    return (isinstance(m, dict) and m.get("kind") in ("pc", "cc", "note")
            and isinstance(m.get("channel"), int) and 1 <= m["channel"] <= 16
            and isinstance(m.get("number"), int) and 0 <= m["number"] <= 127)


def pedal_bindings(data: dict) -> list[Binding]:
    out = []
    for slot, entry in sorted(data.get("slots", {}).items()):
        if slot not in all_slots() or not isinstance(entry, dict) or not valid_message(entry.get("msg")):
            continue
        m = entry["msg"]
        mods, code = midi_key(m["kind"], m["channel"], m["number"], expression=slot in PEDALS)
        out.append(Binding(f"{slot_name(slot)} ({describe_midi(mods, code)})", mods, code,
                           slot_action(slot), replace=entry.get("replace"),
                           label=describe_midi(mods, code)))
    return out


def pedal_pending(rdir: Path) -> bool:
    return bool(load_pedal(rdir).get("pending"))


def apply_pedal(rdir: Path) -> Result:
    """Write a learned mapping that waits for REAPER to close (pending), and
    remember which lines we wrote. The caller checks that REAPER is closed."""
    res = Result()
    data = load_pedal(rdir)
    if not data.get("pending"):
        return res
    kb_path = rdir / KB_NAME
    text = _read(kb_path) if kb_path.exists() else ""
    # What an earlier learn wrote comes out first, and the lines of yours it
    # replaced come back; then the whole mapping is planned afresh (a slot
    # whose stored "replace" line is yours replaces it again).
    if data.get("written") or data.get("replaced"):
        new, removed = remove_lines(text, data.get("written", []), data.get("replaced", []))
        if new != text:
            b = backup(kb_path, "pedal")
            if b:
                res.backups.append(str(b))
            write_atomic(kb_path, new)
            text = new
    plan = plan_bindings(parse_kb(text), pedal_bindings(data))
    written = _write_plan(rdir, plan, res, "pedal") if plan.changes else []
    res.done += [f"{rdir}: pedal {x}" for x in plan.add_keys]
    data["written"] = [norm(x) for x in written]
    data["replaced"] = list(plan.remove)
    data["skipped"] = plan.skipped
    data["pending"] = False
    save_pedal(rdir, data)
    res.skipped += [f"{rdir}: {x}" for x in plan.skipped]
    return res


def pedal_reset(rdir: Path) -> Result:
    """Remove the learned pedal lines, put back the lines of yours they
    replaced, and forget the mapping (a backup of it stays)."""
    res = Result()
    data = load_pedal(rdir)
    kb_path = rdir / KB_NAME
    if data and kb_path.exists():
        old = _read(kb_path)
        new, removed = remove_lines(old, data.get("written", []), data.get("replaced", []))
        if new != old:
            b = backup(kb_path, "pedal")
            if b:
                res.backups.append(str(b))
            write_atomic(kb_path, new)
        res.done += [f"{rdir}: removed {x}" for x in removed]
        res.done += [f"{rdir}: restored {x}" for x in data.get("replaced", [])]
    if pedal_path(rdir).exists():
        b = backup(pedal_path(rdir), "pedal")
        if b:
            res.backups.append(str(b))
        pedal_path(rdir).unlink()
        res.done.append(f"{rdir}: forgot the pedal mapping")
    return res


def pedal_summary(rdir: Path, kb: Kb | None = None) -> dict:
    data = load_pedal(rdir)
    if kb is None:
        kb_path = rdir / KB_NAME
        kb = parse_kb(_read(kb_path) if kb_path.exists() else "")
    rows = []
    for slot in all_slots():
        action = ACTIONS[slot_action(slot)]
        entry = data.get("slots", {}).get(slot)
        msg = entry.get("msg") if isinstance(entry, dict) else None
        if not valid_message(msg):
            rows.append({"slot": slot, "action": action.label, "midi": None, "status": "not learned"})
            continue
        mods, code = midi_key(msg["kind"], msg["channel"], msg["number"], expression=slot in PEDALS)
        command, _ = resolve(action, kb)
        have = kb.keys.get(Kb.identity(mods, code, MAIN))
        if data.get("pending"):
            st = "waits for REAPER to close"
        elif have == command:
            st = "set"
        elif have is not None:
            st = "skipped: yours (" + command_label(have, kb) + ")"
        else:
            st = "missing from reaper-kb.ini"
        rows.append({"slot": slot, "action": action.label, "midi": describe_midi(mods, code), "status": st})
    return {"learned": bool(data.get("slots")), "pending": bool(data.get("pending")),
            "board": data.get("board", ""), "rows": rows}


def control_inputs(rdir: Path) -> bool | None:
    """Whether any MIDI input has "Enable input for control messages" on
    (reaper.ini midiins_cs*); None when unknown."""
    try:
        import reaperstudio
        text = _read(rdir / "reaper.ini")
        vals = [reaperstudio.ini_get(text, "REAPER", k) for k in
                ("midiins_cs", "midiins_cs_h", "midiins_cs_x", "midiins_cs_x_h")]
    except Exception:  # noqa: BLE001 - only a hint
        return None
    nums = [int(v) for v in vals if v not in (None, "") and v.lstrip("-").isdigit()]
    if not nums:
        return False
    return any(n != 0 for n in nums)


def store_learned(rdir: Path, learned: dict, board: str) -> None:
    """Merge newly learned slots into the stored mapping and mark it pending.
    `learned`: slot -> {"msg": {...}, "replace": line or None}."""
    data = load_pedal(rdir) or {"slots": {}}
    data.setdefault("slots", {})
    for slot, entry in learned.items():
        data["slots"][slot] = entry
    data["layout"] = "fcb1010"
    if board:
        data["board"] = board
    data["pending"] = True
    data["learned_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save_pedal(rdir, data)


# --------------------------------------------------------------------------
# Learning the board
# --------------------------------------------------------------------------

LEARN_SETTLE = 0.35      # seconds of MIDI ignored after a switch (release, doubled messages)
PEDAL_MIN_EVENTS = 4     # CC messages of one controller ...
PEDAL_MIN_VALUES = 3     # ... with this many different values make a pedal
PEDAL_TIMEOUT = 20.0


def message_dict(msg) -> dict:
    return {"kind": msg.kind, "channel": msg.channel, "number": msg.number}


def same_message(a: dict, b: dict) -> bool:
    return (a.get("kind"), a.get("channel"), a.get("number")) == (b.get("kind"), b.get("channel"), b.get("number"))


def learn_slots(which: str) -> list[str]:
    """`which`: "0", "1", "exp" (the expression pedals) or "all"."""
    which = (which or "all").lower()
    if which in ("all", ""):
        return all_slots()
    if which in ("exp", "expression", "pedals", "a", "b"):
        return [p for p in PEDALS if which not in ("a", "b") or p.lower() == which]
    if which.isdigit() and int(which) in BANKS:
        return [f"{which}:{i + 1}" for i in range(10)]
    raise ValueError(f"unknown bank {which!r}: use 0, 1, exp or all")


class Keyboard:
    """Enter skips a slot, q (then Enter) stops. Without a terminal nothing
    is read (the tests drive only the MIDI side)."""

    def __init__(self, stream=None):
        import sys
        self.stream = stream if stream is not None else sys.stdin
        try:
            self.live = self.stream.isatty()
        except (AttributeError, ValueError):
            self.live = False

    def poll(self) -> str | None:
        if not self.live:
            return None
        import select
        r, _, _ = select.select([self.stream], [], [], 0)
        if not r:
            return None
        line = self.stream.readline()
        if line == "":
            self.live = False
            return None
        return line.strip().lower()

    def ask(self, question: str, default: bool) -> bool:
        if not self.live:
            return False   # nobody to ask: keep what is there
        print(question + (" [Y/n] " if default else " [y/N] "), end="", flush=True)
        ans = self.stream.readline().strip().lower()
        if not ans:
            return default
        return ans.startswith("y")


def _wait_switch(seq, keyboard, used: list, out) -> tuple[str, object | None]:
    """("msg", message) | ("skip", None) | ("quit", None)."""
    while True:
        key = keyboard.poll()
        if key is not None:
            return ("quit", None) if key in ("q", "quit") else ("skip", None)
        msg = seq.read()
        if msg is None:
            time.sleep(0.005)
            continue
        if msg.kind == "cc" and msg.value == 0:
            continue   # a release
        d = message_dict(msg)
        if any(same_message(d, u) for u in used):
            out(f"    ({msg.describe()} is already used in this layout; press another switch)")
            seq.drain(LEARN_SETTLE)
            continue
        return "msg", msg


def _wait_pedal(seq, keyboard, used: list, out, timeout: float = PEDAL_TIMEOUT) -> tuple[str, object | None]:
    seen: dict[tuple[int, int], set] = {}
    counts: dict[tuple[int, int], int] = {}
    first = {}
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        key = keyboard.poll()
        if key is not None:
            return ("quit", None) if key in ("q", "quit") else ("skip", None)
        msg = seq.read()
        if msg is None:
            time.sleep(0.005)
            continue
        if msg.kind != "cc":
            continue
        d = message_dict(msg)
        if any(same_message(d, u) for u in used):
            continue
        k = (msg.channel, msg.number)
        seen.setdefault(k, set()).add(msg.value)
        counts[k] = counts.get(k, 0) + 1
        first.setdefault(k, msg)
        if counts[k] >= PEDAL_MIN_EVENTS and len(seen[k]) >= PEDAL_MIN_VALUES:
            return "msg", first[k]
    return "timeout", None


def learn(which: str = "all", *, seq, dirs: list[Path], keyboard: Keyboard | None = None,
          out=print, board: str = "") -> dict:
    """Walk the layout slot by slot and learn what the board sends. Returns
    {"learned": {slot: entry}, "stopped": bool}; stores the result in every
    resource directory (pending until REAPER is closed)."""
    keyboard = keyboard or Keyboard()
    slots = learn_slots(which)
    # Messages already used by slots we are not learning now stay reserved.
    existing = load_pedal(dirs[0]) if dirs else {}
    used = [e["msg"] for s, e in existing.get("slots", {}).items()
            if s not in slots and isinstance(e, dict) and valid_message(e.get("msg"))]
    kbs = []
    for rdir in dirs:
        kb_path = rdir / KB_NAME
        kbs.append(parse_kb(_read(kb_path) if kb_path.exists() else ""))
    ours = set()
    for rdir in dirs:
        ours |= {norm(x) for x in load_pedal(rdir).get("written", [])}
    learned: dict[str, dict] = {}
    stopped = False
    bank_shown = None
    for slot in slots:
        action = ACTIONS[slot_action(slot)]
        if slot in PEDALS:
            out(f"  Expression pedal {slot}: {action.label}. Rock it from heel to toe and back"
                f" (Enter skips, q stops).")
            kind, msg = _wait_pedal(seq, keyboard, used, out)
        else:
            bank, switch = slot.split(":")
            if bank != bank_shown:
                bank_shown = bank
                out(f"Bank {bank} \"{BANKS[int(bank)][0]}\": select bank {bank} on the board.")
            hint = f" (keyboard: {KEY_FOR[action.key]})" if action.key in KEY_FOR else ""
            out(f"  Switch {switch}: {action.label}{hint}. Press it (Enter skips, q stops).")
            kind, msg = _wait_switch(seq, keyboard, used, out)
        if kind == "quit":
            stopped = True
            break
        if kind in ("skip", "timeout"):
            out("    skipped" + (" (no pedal movement seen)" if kind == "timeout" else ""))
            continue
        d = message_dict(msg)
        mods, code = midi_key(d["kind"], d["channel"], d["number"], expression=slot in PEDALS)
        out(f"    {msg.describe()}  ({describe_midi(mods, code)})")
        entry = {"msg": d, "replace": None}
        command, _ = resolve(action, kbs[0]) if kbs else (None, None)
        for kb in kbs:
            ident = Kb.identity(mods, code, MAIN)
            have = kb.keys.get(ident)
            if have is None or have == command:
                continue
            line = norm(kb.lines[kb.key_lines[ident]])
            if line in ours:
                continue   # our own line from an earlier learn: it is replaced anyway
            if keyboard.ask(f"    That message runs \"{command_label(have, kb)}\" in REAPER now. "
                            f"Use it for \"{action.label}\" instead?", True):
                entry["replace"] = line
            else:
                out("    kept yours: REAPER keeps running your action for it (--pedal show lists it as skipped)")
            break
        learned[slot] = entry
        used.append(d)
        seq.drain(LEARN_SETTLE)
    for rdir in dirs:
        if learned:
            store_learned(rdir, learned, board)
    return {"learned": learned, "stopped": stopped}
