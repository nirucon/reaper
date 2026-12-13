"""Portable REAPER UI profiles and host-bound audio profiles.

Profiles are explicit, additive imports. They never move project media or copy
an entire reaper.ini from a different computer.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

import reaperlib as core

FORMAT = "reaper-suite-profile-1"
MAX_FILE = 16 * 1024 * 1024
MAX_PROFILE = 30 * 1024 * 1024
SHARED_KEYS = frozenset({
    "autoxfade", "deffadelen", "defsplitxfadelen", "deffadeshape",
    "defxfadeshape", "splitautoxfade", "saveflags", "saveflags2",
    "autosaveint", "autosavemode", "projdefrecpath", "altpeaks",
    "mixwnd_dock", "mixwnd_h", "mixwnd_vis", "mixeruiflag",
    "transport_dock", "transport_dock_pos", "transport_vis",
})
SHARED_PATH_KEYS = frozenset({"defsavepath", "defrecpath", "altpeakspath"})
# reaper-suite-pedal.json: the learned FCB1010 pedal layout (reaperkeys.py).
SHARED_FILES = frozenset({"reaper-kb.ini", "reaper-menu.ini", "reaper-mouse.ini", "reaper-suite-pedal.json"})
MACHINE_FILES = frozenset({"reaper-midihw-linux.ini", "reaper-midihw-alsa.ini", "reaper-midihw.ini"})
MACHINE_PREFIXES = ("alsa_", "jack_", "linux_audio_", "linux_auto_", "linux_mlock", "audioclose",
                    "csurf_", "midiinflag", "midiins", "midiouts", "midilat")
MACHINE_KEYS = frozenset({"audioprshift", "audioasync", "linux_disable_pm", "csurfrate", "midioutthread"})


def _alias_sections(text: str) -> dict[str, str]:
    headers = list(re.finditer(r"(?m)^\[([^\]\r\n]+)\][^\r\n]*\r?\n", text))
    result = {}
    for i, match in enumerate(headers):
        name = match.group(1)
        if not re.fullmatch(r"alias_(in|out)_[A-Za-z0-9 _.-]{1,120}", name, re.I):
            continue
        if name.lower() in (n.lower() for n in result):
            raise ValueError("Duplicate audio alias section")
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        result[name] = text[match.end():end]
    return result


def _kind_key(kind: str, key: str) -> bool:
    key = key.lower()
    if kind == "shared":
        return key in SHARED_KEYS or key in SHARED_PATH_KEYS or key == "lastthemefn5"
    return key in MACHINE_KEYS or key.startswith(MACHINE_PREFIXES)


def _ini_parts(text: str):
    sections = list(re.finditer(r"(?m)^\[([^\]\r\n]+)\][^\r\n]*\r?\n", text))
    matches = [m for m in sections if m.group(1).lower() == "reaper"]
    if len(matches) != 1:
        raise ValueError("Expected exactly one [REAPER] section")
    m = matches[0]
    end = next((x.start() for x in sections if x.start() > m.start()), len(text))
    return m.end(), end, text[m.end():end]


def _read_ini(root: Path) -> tuple[str, dict[str, str]]:
    path = root / "reaper.ini"
    if path.is_symlink() or not path.is_file():
        raise ValueError("REAPER configuration is missing or is a symlink")
    text = path.read_text(encoding="utf-8")
    _, _, body = _ini_parts(text)
    result = {}
    for line in body.splitlines():
        m = re.match(r"^([^=\s;#]+)=(.*)$", line)
        if m:
            key = m.group(1).lower()
            if key in result:
                raise ValueError(f"Duplicate REAPER setting: {key}")
            result[key] = m.group(2)
    return text, result


def _portable_path(value: str) -> str:
    home = str(Path.home())
    if value == home:
        return "~"
    if value.startswith(home + "/"):
        return "~" + value[len(home):]
    if value and not value.startswith("/") and not re.match(r"^[A-Za-z]:", value):
        return value
    raise ValueError("Shared paths must be within the user's home or relative")


def _payload(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
        raise ValueError(f"Unsupported profile file: {path}")
    data = path.read_bytes()
    return {"sha256": hashlib.sha256(data).hexdigest(),
            "base64": base64.b64encode(data).decode("ascii")}


def save_profile(kind: str, destination: Path, *, root: Path | None = None) -> Path:
    if kind not in ("shared", "machine"):
        raise ValueError("Unknown profile kind")
    if core.reaper_running():
        raise RuntimeError("Close REAPER before saving a profile")
    root = root or core.config_root()
    ini_text, settings = _read_ini(root)
    chosen = {}
    for key, value in settings.items():
        if not _kind_key(kind, key):
            continue
        if kind == "shared" and key in SHARED_PATH_KEYS:
            try:
                value = _portable_path(value)
            except ValueError:
                continue
        if key == "lastthemefn5":
            # Only portable themes in REAPER's own resource directory.
            theme = Path(value)
            if not theme.is_file() or theme.parent.resolve() != (root / "ColorThemes").resolve():
                continue
            value = theme.name
        chosen[key] = value
    files = {}
    for name in sorted(SHARED_FILES if kind == "shared" else MACHINE_FILES):
        path = root / name
        if path.exists():
            files[name] = _payload(path)
    if kind == "shared" and "lastthemefn5" in chosen:
        name = "ColorThemes/" + chosen["lastthemefn5"]
        files[name] = _payload(root / name)
    if not chosen and not files:
        raise ValueError("No settings were found for this profile")
    profile = {"format": FORMAT, "kind": kind, "host": core.host_label(),
               "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "settings": chosen, "files": files,
               "sections": _alias_sections(ini_text) if kind == "machine" else {}}
    data = (json.dumps(profile, ensure_ascii=False, indent=2) + "\n").encode()
    if len(data) > MAX_PROFILE:
        raise ValueError("Profile is too large")
    destination = destination.expanduser()
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return destination


def read_profile(path: Path) -> tuple[dict, dict[str, bytes]]:
    path = path.expanduser()
    if not path.is_file() or path.stat().st_size > MAX_PROFILE:
        raise ValueError("Profile is missing or too large")
    def no_duplicates(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate profile key")
            result[key] = value
        return result
    profile = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=no_duplicates)
    if not isinstance(profile, dict) or profile.get("format") != FORMAT or profile.get("kind") not in ("shared", "machine"):
        raise ValueError("Not a supported REAPER profile")
    kind = profile["kind"]
    if not isinstance(profile.get("host"), str) or not re.fullmatch(r"[A-Za-z0-9_-]+", profile["host"]):
        raise ValueError("Invalid profile host")
    settings = profile.get("settings")
    if not isinstance(settings, dict):
        raise ValueError("Invalid profile settings")
    for key, value in settings.items():
        if not isinstance(key, str) or key != key.lower() or not _kind_key(kind, key) or not isinstance(value, str) or any(c in value for c in "\r\n\x00"):
            raise ValueError("Unsupported profile setting")
        if kind == "shared" and key in SHARED_PATH_KEYS:
            if value.startswith("~/"):
                if ".." in Path(value[2:]).parts:
                    raise ValueError("Invalid shared path")
            elif value != "~" and (Path(value).is_absolute() or ".." in Path(value).parts or re.match(r"^[A-Za-z]:", value)):
                raise ValueError("Invalid shared path")
        if kind == "shared" and key == "projdefrecpath" and value:
            if Path(value).is_absolute() or ".." in Path(value).parts or re.match(r"^[A-Za-z]:", value):
                raise ValueError("Invalid project recording path")
        if key == "lastthemefn5" and (not value or Path(value).name != value or value in (".", "..")):
            raise ValueError("Invalid theme name")
    sections = profile.get("sections", {})
    if not isinstance(sections, dict) or (kind == "shared" and sections):
        raise ValueError("Invalid profile sections")
    for name, value in sections.items():
        if (not isinstance(name, str) or not re.fullmatch(r"alias_(in|out)_[A-Za-z0-9 _.-]{1,120}", name, re.I)
                or not isinstance(value, str) or len(value) > 65536 or "\x00" in value
                or re.search(r"(?m)^\[", value)):
            raise ValueError("Unsupported profile section")
    payload = profile.get("files")
    if not isinstance(payload, dict):
        raise ValueError("Invalid profile files")
    result = {}
    for name, item in payload.items():
        allowed = name in (SHARED_FILES if kind == "shared" else MACHINE_FILES)
        if kind == "shared" and settings.get("lastthemefn5"):
            allowed = allowed or name == "ColorThemes/" + settings["lastthemefn5"]
        if not allowed or not isinstance(item, dict) or set(item) != {"sha256", "base64"}:
            raise ValueError("Unsupported profile file")
        try:
            data = base64.b64decode(item["base64"], validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("Invalid profile file encoding") from exc
        if len(data) > MAX_FILE or hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError("Profile file checksum mismatch")
        result[name] = data
    if "lastthemefn5" in settings and "ColorThemes/" + settings["lastthemefn5"] not in result:
        raise ValueError("Selected theme is missing from profile")
    return profile, result


def preview_profile(path: Path, *, root: Path | None = None) -> dict:
    profile, files = read_profile(path)
    root = root or core.config_root()
    current_text, current = _read_ini(root)
    desired = dict(profile["settings"])
    for key in SHARED_PATH_KEYS & desired.keys():
        if desired[key] == "~" or desired[key].startswith("~/"):
            desired[key] = str(Path(desired[key]).expanduser())
    if "lastthemefn5" in desired:
        desired["lastthemefn5"] = str(root / "ColorThemes" / desired["lastthemefn5"])
    changed = {k: {"before": current.get(k), "after": v} for k, v in desired.items() if current.get(k) != v}
    changed_files = []
    for name, data in files.items():
        target = root / name
        if target.is_symlink() or (target.parent.exists() and target.parent.is_symlink()):
            raise ValueError(f"Refusing symlink destination: {name}")
        if not target.exists() or target.read_bytes() != data:
            changed_files.append(name)
    current_sections = _alias_sections(current_text)
    changed_sections = [name for name, data in profile.get("sections", {}).items()
                        if current_sections.get(name) != data]
    return {"kind": profile["kind"], "host": profile["host"], "current_host": core.host_label(),
            "settings": changed, "files": changed_files, "sections": changed_sections}


def apply_profile(path: Path, *, root: Path | None = None) -> tuple[dict, Path | None]:
    if core.reaper_running():
        raise RuntimeError("Close REAPER before applying a profile")
    root = root or core.config_root()
    profile, payload = read_profile(path)
    if profile["kind"] == "machine" and profile["host"] != core.host_label():
        raise ValueError("Machine profile belongs to another computer")
    plan = preview_profile(path, root=root)
    if not plan["settings"] and not plan["files"] and not plan["sections"]:
        return plan, None
    text, _ = _read_ini(root)
    start, end, body = _ini_parts(text)
    for key, change in plan["settings"].items():
        line = f"{key}={change['after']}"
        pattern = r"(?im)^(" + re.escape(key) + r")=.*$"
        if re.search(pattern, body):
            body = re.sub(pattern, lambda m: f"{m.group(1)}={change['after']}", body, count=1)
        else:
            body = body.rstrip("\n") + "\n" + line + "\n"
    new_text = text[:start] + body + text[end:]
    for name in plan["sections"]:
        pattern = r"(?ims)^\[" + re.escape(name) + r"\][^\r\n]*\r?\n.*?(?=^\[|\Z)"
        section = "[" + name + "]\n" + profile["sections"][name].rstrip("\n") + "\n\n"
        if re.search(pattern, new_text):
            new_text = re.sub(pattern, lambda _: section, new_text, count=1)
        else:
            new_text = new_text.rstrip("\n") + "\n\n" + section
    new_ini = new_text.encode()
    # Create an unpruned, private rollback directory before any changes.
    backup_base = core.STATE_DIR / "profile-rollbacks"
    backup_base.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = Path(tempfile.mkdtemp(prefix=core.host_label() + "-", dir=backup_base))
    names = ["reaper.ini"] + plan["files"]
    originals = {}
    for name in names:
        target = root / name
        if target.is_symlink() or (target.parent.exists() and target.parent.is_symlink()):
            raise ValueError(f"Refusing symlink destination: {name}")
        originals[name] = target.read_bytes() if target.exists() else None
        if originals[name] is not None:
            dest = backup / name
            dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            dest.write_bytes(originals[name]); dest.chmod(0o600)
    (backup / "manifest.json").write_text(json.dumps({"profile": str(path), "files": names,
                                                       "previously_absent": [n for n, v in originals.items() if v is None]}, indent=2))
    os.chmod(backup / "manifest.json", 0o600)
    def write_atomic(target: Path, data: bytes):
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
        fd, tmp = tempfile.mkstemp(prefix=".reaper-profile-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data); f.flush(); os.fsync(f.fileno())
            os.chmod(tmp, mode); os.replace(tmp, target)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    try:
        for name in plan["files"]:
            write_atomic(root / name, payload[name])
        write_atomic(root / "reaper.ini", new_ini)
    except Exception:
        for name, data in originals.items():
            if data is None:
                (root / name).unlink(missing_ok=True)
            else:
                write_atomic(root / name, data)
        raise
    return plan, backup
