"""REAPER's audio device, for reaper-suite: ALSA to JACK when the device is gone.

REAPER on ALSA (`linux_audio_mode=1` in reaper.ini) opens the card named in
`alsa_indev` and `alsa_outdev` itself. When that card is gone (an interface
moved to another computer, unplugged, renamed), REAPER starts without sound
and says little about it. This module notices it before REAPER starts and
switches REAPER to JACK (`linux_audio_mode=0`), which PipeWire serves with
whatever interface is connected. It sets `linux_audio_nch_in` and
`linux_audio_nch_out` to the connected interface's channel counts when they
are known (from /proc/asound/cardN/stream0), keeps a timestamped backup of
reaper.ini next to it and says so in one line.

Rules:

* Only ALSA mode, and only when every named device is really missing: a
  card number or card id that /proc/asound does not have, or a device
  number the card does not have. Names that are not a hardware card (`default`,
  `pipewire`, `pulse`, an empty name) and names this module cannot read are
  left alone.
* Never while REAPER runs: REAPER writes reaper.ini when it exits.
* `reaper-suite --audio-device off` (or REAPER_SUITE_NO_JACK_FALLBACK=1)
  turns it off; `on` turns it on again.
* The ALSA device keys stay, so REAPER's Preferences can switch back.

At launch: `reaper-suite --audio-device launch` runs from the REAPER
launcher (a marked block in ~/.local/bin/reaper-daw, the launcher NIRUX
hosts use, and in reaper-suite's own ~/.local/bin/reaper launcher). It
always exits 0, so REAPER starts whatever happens here.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import reaperlib as core
import reaperstudio as studio

STATE_FILE = "audio-device.json"
OPT_OUT_ENV = "REAPER_SUITE_NO_JACK_FALLBACK"
MODE_KEY = "linux_audio_mode"
NCH_IN = "linux_audio_nch_in"
NCH_OUT = "linux_audio_nch_out"
DEV_KEYS = ("alsa_indev", "alsa_outdev")
ALSA_MODE = "1"
JACK_MODE = "0"

# The block, as reaper-suite's own launcher (reaperlib.ensure_path_shim)
# carries it too.
HOOK_BEGIN = core.AUDIO_DEVICE_HOOK_BEGIN
HOOK_END = core.AUDIO_DEVICE_HOOK_END
HOOK_BLOCK = core.AUDIO_DEVICE_HOOK_BLOCK
# The launchers that get the block: NIRUX hosts start REAPER through
# reaper-daw (yabridge's Wine, pw-jack); reaper-suite's own is `reaper`
# (only when it is reaper-suite's: SHIM_MARK).
LAUNCHERS = ("reaper-daw", "reaper")


def proc_asound() -> Path:
    return Path(os.environ.get("REAPER_SUITE_PROC_ASOUND") or "/proc/asound")


def bin_dir() -> Path:
    return Path.home() / ".local" / "bin"


# --------------------------------------------------------------------------
# ALSA names and cards
# --------------------------------------------------------------------------

_VIRTUAL = {"", "default", "sysdefault", "pipewire", "pulse", "jack", "null", "dmix", "dsnoop"}


def parse_alsa_name(name: str | None) -> tuple[str, str | None] | None:
    """(card, device or None) of a hardware ALSA name: hw:1, hw:1,0,
    plughw:UMC1820, hw:CARD=USB,DEV=0, front:CARD=USB,DEV=0. None for a
    name that is not one card (default, pipewire, an empty name) or that
    cannot be read."""
    if name is None:
        return None
    name = name.strip().strip('"')
    if name.lower() in _VIRTUAL:
        return None
    prefix, sep, rest = name.partition(":")
    if not sep or not rest or not re.fullmatch(r"[a-z_]+", prefix.lower()):
        return None
    card: str | None = None
    dev: str | None = None
    parts = [p.strip() for p in rest.split(",") if p.strip()]
    if any("=" in p for p in parts):
        for p in parts:
            k, _, v = p.partition("=")
            k = k.strip().upper()
            v = v.strip().strip('"')
            if k == "CARD":
                card = v
            elif k == "DEV":
                dev = v
    else:
        card = parts[0] if parts else None
        dev = parts[1] if len(parts) > 1 else None
    if not card or not re.fullmatch(r"[A-Za-z0-9_\-]+", card):
        return None
    if dev is not None and not dev.isdigit():
        return None
    return card, dev


def card_dir(card: str, proc: Path) -> Path | None:
    """The /proc/asound/cardN directory of a card number or id, None when
    the card is not there."""
    if card.isdigit():
        d = proc / f"card{int(card)}"
        return d if d.is_dir() else None
    d = proc / card
    if d.is_dir():
        return d
    # ALSA ids are matched exactly; an id in other case is still the card
    # the owner meant (REAPER keeps the name it was given).
    try:
        for entry in proc.iterdir():
            if entry.name.lower() == card.lower() and not entry.name.startswith("card") and entry.is_dir():
                return entry
    except OSError:
        pass
    return None


def device_present(name: str | None, proc: Path) -> bool | None:
    """True when the named hardware device is there, False when it is gone,
    None when the name is not a hardware card (or /proc/asound cannot be
    read), so nothing is decided on it."""
    parsed = parse_alsa_name(name)
    if parsed is None or not proc.is_dir():
        return None
    card, dev = parsed
    d = card_dir(card, proc)
    if d is None:
        return False
    if dev is None:
        return True
    return (d / f"pcm{int(dev)}p").exists() or (d / f"pcm{int(dev)}c").exists()


def _stream_channels(text: str) -> tuple[int, int]:
    """(capture, playback) channels, the largest of each direction, from a
    USB card's stream0."""
    best = {"Playback": 0, "Capture": 0}
    side = None
    for line in text.splitlines():
        s = line.strip()
        if s in ("Playback:", "Capture:"):
            side = s[:-1]
            continue
        m = re.match(r"Channels:\s*(\d+)", s)
        if m and side:
            best[side] = max(best[side], int(m.group(1)))
    return best["Capture"], best["Playback"]


@dataclass(frozen=True)
class Interface:
    card: str      # the card id (USB, UMC1820)
    name: str      # its long name from /proc/asound/cards, when known
    nch_in: int
    nch_out: int


def connected_interface(proc: Path) -> Interface | None:
    """The USB audio interface that is connected: the card with both
    capture and playback and the most channels (a webcam has only capture,
    a MIDI keyboard none). None without one, or when two tie."""
    found: list[Interface] = []
    names: dict[str, str] = {}
    try:
        for line in (proc / "cards").read_text(errors="replace").splitlines():
            m = re.match(r"\s*(\d+)\s+\[(\S+)\s*\]:\s*(.*)", line)
            if m:
                names[m.group(2)] = m.group(3).split(" - ", 1)[-1].strip()
    except OSError:
        pass
    try:
        cards = sorted(p for p in proc.iterdir() if re.fullmatch(r"card\d+", p.name))
    except OSError:
        return None
    for d in cards:
        try:
            text = (d / "stream0").read_text(errors="replace")
        except OSError:
            continue
        nin, nout = _stream_channels(text)
        if nin and nout:
            try:
                cid = (d / "id").read_text().strip()
            except OSError:
                cid = d.name
            found.append(Interface(cid, names.get(cid, cid), nin, nout))
    if not found:
        return None
    found.sort(key=lambda i: i.nch_in + i.nch_out, reverse=True)
    if len(found) > 1 and found[0].nch_in + found[0].nch_out == found[1].nch_in + found[1].nch_out:
        return None
    return found[0]


# --------------------------------------------------------------------------
# The plan for one reaper.ini
# --------------------------------------------------------------------------

@dataclass
class Plan:
    mode: str | None                      # linux_audio_mode as written
    devices: dict[str, str] = field(default_factory=dict)   # key -> name
    missing: list[str] = field(default_factory=list)        # names that are gone
    state: str = "alsa-ok"    # jack, alsa-ok, unknown, gone, other
    changes: dict[str, str] = field(default_factory=dict)
    interface: Interface | None = None

    @property
    def needed(self) -> bool:
        return self.state == "gone"


def plan(ini_text: str, proc: Path | None = None) -> Plan:
    proc = proc or proc_asound()
    section = studio.MAIN_SECTION
    mode = studio.ini_get(ini_text, section, MODE_KEY)
    p = Plan(mode=mode.strip() if mode is not None else None)
    if p.mode != ALSA_MODE:
        p.state = "jack" if p.mode in (JACK_MODE, None) else "other"
        return p
    verdicts = []
    for key in DEV_KEYS:
        name = studio.ini_get(ini_text, section, key)
        if name is None or not name.strip():
            continue
        p.devices[key] = name.strip()
        there = device_present(name, proc)
        verdicts.append(there)
        if there is False and name.strip() not in p.missing:
            p.missing.append(name.strip())
    if not verdicts or any(v is None for v in verdicts):
        # A name that is not one card (default, pipewire), or none at all.
        p.state = "unknown"
        return p
    if any(verdicts):
        # At least one named device is there: REAPER's own choice stays.
        p.state = "alsa-ok"
        return p
    p.state = "gone"
    p.changes[MODE_KEY] = JACK_MODE
    p.interface = connected_interface(proc)
    if p.interface:
        p.changes[NCH_IN] = str(p.interface.nch_in)
        p.changes[NCH_OUT] = str(p.interface.nch_out)
    return p


def switched_text(ini_text: str, p: Plan) -> str:
    """reaper.ini with the plan's changes, checked: only those keys change."""
    new = ini_text
    for k, v in p.changes.items():
        new = studio.ini_set(new, studio.MAIN_SECTION, k, v)
    problems = studio.verify_ini_edit(ini_text, new, {studio.MAIN_SECTION: set(p.changes)})
    if problems:
        raise studio.IniError("; ".join(problems))
    return new


def notice(p: Plan, backup: Path | None) -> str:
    gone = " and ".join(p.missing)
    chans = ""
    if p.interface:
        chans = f" with {p.interface.nch_in} in / {p.interface.nch_out} out ({p.interface.name})"
    where = f"; backup {backup.name}" if backup else ""
    return f"REAPER: the ALSA device {gone} is gone, switched REAPER to JACK (PipeWire){chans}{where}"


# --------------------------------------------------------------------------
# Opt-out state
# --------------------------------------------------------------------------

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


def is_off() -> bool:
    if os.environ.get(OPT_OUT_ENV, "").strip() not in ("", "0"):
        return True
    return bool(load_state().get("off"))


# --------------------------------------------------------------------------
# Switching
# --------------------------------------------------------------------------

@dataclass
class Result:
    code: int = 0
    notices: list[str] = field(default_factory=list)   # one line per switch
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def _backup(path: Path, stamp: str) -> Path:
    dest = path.with_name(f"{path.name}.before-jack-{stamp}")
    n = 1
    while dest.exists():
        n += 1
        dest = path.with_name(f"{path.name}.before-jack-{stamp}-{n}")
    shutil.copy2(path, dest)
    return dest


def switch(dirs: list[Path] | None = None, *, running: bool | None = None,
           proc: Path | None = None, stamp: str | None = None) -> Result:
    """Switch every reaper.ini whose ALSA device is gone to JACK. Nothing
    while REAPER runs or when turned off."""
    res = Result()
    dirs = studio.resource_dirs() if dirs is None else dirs
    if is_off():
        res.skipped.append("turned off (reaper-suite --audio-device on turns it on)")
        return res
    proc = proc or proc_asound()
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    for rdir in dirs:
        ini = rdir / "reaper.ini"
        try:
            text = studio._read(ini)
            p = plan(text, proc)
        except (OSError, studio.IniError) as exc:
            res.failed.append(f"{ini}: {exc}")
            res.code = 1
            continue
        if not p.needed:
            continue
        if running is None:
            running = studio.reaper_running()
        if running:
            res.skipped.append(f"{ini}: the ALSA device {' and '.join(p.missing)} is gone, "
                               "but REAPER is running: switch after it quits (reaper-suite --audio-device apply)")
            continue
        try:
            new = switched_text(text, p)
            backup = _backup(ini, stamp)
            studio._write_atomic(ini, new)
        except (OSError, studio.IniError) as exc:
            res.failed.append(f"{ini}: {exc}")
            res.code = 1
            continue
        res.notices.append(notice(p, backup))
    return res


# --------------------------------------------------------------------------
# The launcher block
# --------------------------------------------------------------------------

def launcher_paths() -> list[Path]:
    """Launchers that exist as real files (a symlink, such as othala's
    reaper -> reaper-daw, is the file it points to); `reaper` only when it
    is reaper-suite's own."""
    out = []
    for name in LAUNCHERS:
        p = bin_dir() / name
        if not p.is_file() or p.is_symlink():
            continue
        if name == "reaper":
            try:
                if core.SHIM_MARK not in p.read_text(errors="replace"):
                    continue
            except OSError:
                continue
        out.append(p)
    return out


def hook_state(path: Path) -> str:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return "missing"
    if _block_span(text) is not None:
        return "on" if HOOK_BLOCK in text else "outdated"
    if not _exec_line(text):
        return "unsupported"
    return "off"


def _exec_line(text: str) -> int | None:
    """The index of the launcher's final `exec` line (a shell script that
    ends by replacing itself with REAPER)."""
    if not text.startswith("#!") or "sh" not in text.splitlines()[0]:
        return None
    lines = text.splitlines(keepends=True)
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].lstrip().startswith("exec "):
            return i
    return None


def _block_span(text: str) -> tuple[int, int] | None:
    """Start and end (after its newline) of our block, None without one."""
    begin, end = text.find(HOOK_BEGIN), text.find(HOOK_END)
    if begin == -1 or end == -1 or end < begin:
        return None
    stop = end + len(HOOK_END)
    if text[stop:stop + 1] == "\n":
        stop += 1
    return begin, stop


def without_hook(text: str) -> str:
    span = _block_span(text)
    return text if span is None else text[:span[0]] + text[span[1]:]


def with_hook(text: str) -> str | None:
    """The launcher with the block before its exec line (replaced where it
    is when one is there); None when the launcher has no exec line."""
    span = _block_span(text)
    if span is not None:
        return text[:span[0]] + HOOK_BLOCK + text[span[1]:]
    i = _exec_line(text)
    if i is None:
        return None
    lines = text.splitlines(keepends=True)
    lines.insert(i, HOOK_BLOCK)
    return "".join(lines)


def install_hooks() -> list[str]:
    done = []
    for path in launcher_paths():
        text = path.read_text(errors="replace")
        new = with_hook(text)
        if new is None or new == text:
            continue
        backup = path.with_name(path.name + ".before-reaper-suite")
        if not backup.exists():
            shutil.copy2(path, backup)
        studio._write_atomic(path, new)
        done.append(f"{path}: checks REAPER's audio device before it starts (backup {backup.name})")
    return done


def remove_hooks() -> list[str]:
    done = []
    for path in launcher_paths():
        text = path.read_text(errors="replace")
        if HOOK_BEGIN not in text:
            continue
        studio._write_atomic(path, without_hook(text))
        done.append(f"{path}: the audio device check is out")
    return done


# --------------------------------------------------------------------------
# Status
# --------------------------------------------------------------------------

def status(dirs: list[Path] | None = None, proc: Path | None = None) -> dict:
    dirs = studio.resource_dirs() if dirs is None else dirs
    proc = proc or proc_asound()
    out: dict = {"off": is_off(), "launchers": {}, "dirs": []}
    for name in LAUNCHERS:
        out["launchers"][name] = hook_state(bin_dir() / name)
    iface = connected_interface(proc)
    out["interface"] = None if iface is None else {
        "card": iface.card, "name": iface.name, "nch_in": iface.nch_in, "nch_out": iface.nch_out}
    for rdir in dirs:
        ini = rdir / "reaper.ini"
        try:
            p = plan(studio._read(ini), proc)
        except (OSError, studio.IniError) as exc:
            out["dirs"].append({"path": str(rdir), "error": str(exc)})
            continue
        out["dirs"].append({"path": str(rdir), "mode": p.mode, "state": p.state,
                            "devices": p.devices, "missing": p.missing, "changes": p.changes})
    return out


def notify(line: str) -> None:
    """One desktop notification, when there is a desktop and notify-send."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return
    exe = shutil.which("notify-send")
    if not exe:
        return
    try:
        subprocess.run([exe, "-a", "REAPER", "REAPER uses JACK now", line],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=3, check=False)
    except (OSError, subprocess.SubprocessError):
        pass
