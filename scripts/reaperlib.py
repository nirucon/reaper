"""Core library for reaper-suite.

Dependency-free: Python 3.10+ standard library only. Everything that touches
the network, the package manager or the filesystem lives here so the CLI layer
stays presentational.

The job: keep REAPER, the SWS extension and ReaPack at their latest versions on
Arch/Omarchy (pacman), Debian/Ubuntu (apt) and Void Linux (xbps), falling back
to the official upstream tarballs where a distro does not package them.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

USER_AGENT = "reaper-suite/1.0 (+https://github.com/nirucon/reaper-suite)"

# Upstream download endpoints
REAPER_BASE = "https://www.reaper.fm"
REAPER_DL_PAGE = f"{REAPER_BASE}/download.php"
REAPER_FILE_TMPL = REAPER_BASE + "/files/{major}.x/reaper{ver}_linux_{arch}.tar.xz"

SWS_SITE = "https://www.sws-extension.org"
SWS_INDEX = f"{SWS_SITE}/index.php"
SWS_FILE_TMPL = SWS_SITE + "/download/featured/sws-{ver}-Linux-{swsarch}.tar.xz"
SWS_GITHUB = "reaper-oss/sws"

REAPACK_GITHUB = "cfillion/reapack"
REAPACK_CODEBERG = "cfillion/reapack"
REAPACK_ASSET_TMPL = "reaper_reapack-{arch}.so"

GITHUB_API = "https://api.github.com"
CODEBERG_API = "https://codeberg.org/api/v1"

# Where a user-scope tarball install lives (no root required, works everywhere).
DEFAULT_PREFIX = Path.home() / ".local" / "opt" / "reaper"
DESKTOP_DIR = Path.home() / ".local" / "share" / "applications"
ICON_DIR = Path.home() / ".local" / "share" / "icons" / "hicolor"

# State and configuration live here.
STATE_DIR = Path(os.environ.get("REAPER_SUITE_STATE") or (Path.home() / ".local" / "state" / "reaper-suite"))
CONFIG_DIR = Path.home() / ".config" / "reaper-suite"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "reaper-suite"

# Where a downloaded licence can be dropped here on a machine without Nextcloud.
LICENSE_FILENAME = "reaper-license.txt"

# Backup destination. Nextcloud first, so backups travel between machines, with
# a local state directory as the fallback when there is no sync folder. Inside,
# each machine gets its own folder so a restore always finds the right one.
BACKUP_SUBDIR = "Backup"
BACKUP_LOCAL_DIR = STATE_DIR / "backups"
BACKUP_KEEP = 10  # keep the newest N of each kind, prune the rest

# What a settings backup covers, grouped in named sections.
BACKUP_SECTIONS: dict[str, dict] = {
    "settings": {
        "label": "Settings",
        "files": [
            "reaper.ini", "reaper-kb.ini", "reaper-fxtags.ini", "reaper-jsfx.ini",
            "reaper-mouse.ini", "reaper-midihw-linux.ini", "reaper-vstplugins64.ini",
            "reaper-vstshells64.ini", "reaper-clap-linux-x86_64.ini",
            "reaper-reginfo2.ini", "reaper-wndpos.ini", "S&M.ini", "reapack.ini",
        ],
        "dirs": [
            "KeyMaps", "presets", "FXChains", "OSC", "ChanMaps", "MIDINoteNames",
            "MouseMaps", "ProjectTemplates", "TrackTemplates", "MenuSets",
            "LangPack",
        ],
    },
    "scripts": {
        "label": "Scripts (ReaScript etc.)",
        "files": [],
        "dirs": ["Scripts"],
    },
    "custom": {
        "label": "Personal assets (icons, JSFX presets)",
        "files": [],
        "dirs": ["Data/track_icons", "Data/ix_keymaps", "Data/ix_sequences",
                 "Data/ix_scales", "Data/amp_models", "Data/joystick_midi",
                 "Data/seqbaby_data"],
    },
}

# Default selection for the settings archive: everything personal.
BACKUP_DEFAULT_SECTIONS = ("settings", "scripts", "custom")

# Never back these up: they are reinstalled (SWS/ReaPack) or are large caches.
BACKUP_EXCLUDE_ALWAYS = ("UserPlugins", "ReaPack", "Data/toolbar_icons",
                         "MetadataCaches", "PreviousConfigFiles")

# Remote cache lifetime (seconds) for version lookups.
CACHE_TTL = 6 * 3600

# Sentinel and cache for the resolved GitHub token.
_UNSET = object()
_GITHUB_TOKEN_CACHE: object = _UNSET

# Map the running machine's CPU to the architecture tokens each project uses.
ARCH_ALIASES = {
    "x86_64": {"reaper": "x86_64", "sws": "x86_64", "reapack": "x86_64"},
    "amd64": {"reaper": "x86_64", "sws": "x86_64", "reapack": "x86_64"},
    "aarch64": {"reaper": "aarch64", "sws": "aarch64", "reapack": "aarch64"},
    "arm64": {"reaper": "aarch64", "sws": "aarch64", "reapack": "aarch64"},
    "armv7l": {"reaper": "armv7l", "sws": "armv7l", "reapack": "armv7l"},
    "armv6l": {"reaper": "armv7l", "sws": "armv7l", "reapack": "armv7l"},
    "i686": {"reaper": "i686", "sws": "i686", "reapack": "i686"},
    "i386": {"reaper": "i686", "sws": "i686", "reapack": "i686"},
}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def eprint(*args) -> None:
    print(*args, file=sys.stderr)


def cpu_arch() -> str:
    import platform
    machine = platform.machine().lower()
    return ARCH_ALIASES.get(machine, {}).get("reaper", "x86_64")


def arch_for(tool: str) -> str:
    import platform
    machine = platform.machine().lower()
    return ARCH_ALIASES.get(machine, {}).get(tool, "x86_64")


def have(program: str) -> str | None:
    return shutil.which(program)


def find_program(*names: str) -> str | None:
    """Locate a program on PATH or in the usual sbin/bin directories.

    Needed because a non-login environment (a timer, a desktop launcher) often
    has no /usr/sbin on PATH, where update-grub and grub-mkconfig live.
    """
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    for name in names:
        for base in ("/usr/sbin", "/sbin", "/usr/local/sbin", "/usr/bin", "/bin"):
            candidate = Path(base) / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def run(cmd: list[str], *, check: bool = False, capture: bool = True,
        env: dict | None = None, input_: str | None = None,
        timeout: int | None = None) -> subprocess.CompletedProcess:
    """Run a command, returning the CompletedProcess. Never raises on non-zero
    unless check=True."""
    return subprocess.run(
        cmd,
        check=check,
        capture_output=capture,
        text=True,
        env=env,
        input=input_,
        timeout=timeout,
    )


def sudo_prefix(*, noninteractive: bool = False) -> list[str]:
    """Return the privilege-escalation prefix, or [] when already root.

    Behaviour by situation:
      * root                     -> [] (nothing to escalate)
      * SUDO_ASKPASS is set      -> sudo -A (asks the helper, works headless)
      * noninteractive requested -> sudo -n (never hangs on a prompt)
      * otherwise                -> sudo (may prompt on the terminal)

    doas is used when sudo is absent. doas always reads its own rules, so no
    extra flags are added for it.
    """
    if os.geteuid() == 0:
        return []
    if have("sudo"):
        if os.environ.get("SUDO_ASKPASS"):
            return ["sudo", "-A"]
        if noninteractive:
            return ["sudo", "-n"]
        return ["sudo"]
    if have("doas"):
        return ["doas"]
    return []


def can_elevate() -> bool:
    if os.geteuid() == 0:
        return True
    return bool(have("sudo") or have("doas"))


# --------------------------------------------------------------------------
# Distro detection
# --------------------------------------------------------------------------

@dataclass
class Distro:
    id: str              # canonical: "arch", "debian", "void", "unknown"
    pretty: str          # human name
    is_omarchy: bool = False
    family_ids: tuple[str, ...] = ()

    @property
    def uses_pacman(self) -> bool:
        return self.id == "arch"

    @property
    def uses_apt(self) -> bool:
        return self.id == "debian"

    @property
    def uses_xbps(self) -> bool:
        return self.id == "void"


def detect_distro() -> Distro:
    osrel = Path("/etc/os-release")
    data: dict[str, str] = {}
    if osrel.exists():
        for line in osrel.read_text(errors="replace").splitlines():
            if "=" not in line:
                continue
            k, _, v = line.partition("=")
            data[k.strip()] = v.strip().strip('"')

    ident = (data.get("ID") or "").lower()
    like = (data.get("ID_LIKE") or "").lower().split()
    pretty = data.get("PRETTY_NAME") or data.get("NAME") or "Unknown"

    is_omarchy = ident == "omarchy" or "omarchy" in pretty.lower()

    if ident == "omarchy" or ident == "arch" or "arch" in like:
        return Distro("arch", pretty, is_omarchy=is_omarchy, family_ids=(ident, *like))
    if ident in {"debian", "ubuntu", "linuxmint", "pop", "kali", "raspbian", "devuan", "mx"} \
            or "debian" in like or "ubuntu" in like:
        return Distro("debian", pretty, family_ids=(ident, *like))
    if ident == "void" or "void" in like:
        return Distro("void", pretty, family_ids=(ident, *like))

    # Last-resort probing when /etc/os-release is unhelpful.
    if have("pacman") and Path("/var/lib/pacman").exists():
        return Distro("arch", pretty, family_ids=(ident,))
    if have("xbps-install") and Path("/etc/xbps.d").exists():
        return Distro("void", pretty, family_ids=(ident,))
    if have("apt-get") and Path("/etc/debian_version").exists():
        return Distro("debian", pretty, family_ids=(ident,))

    return Distro("unknown", pretty, family_ids=(ident,))


# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------

class NetworkError(RuntimeError):
    pass


def _request(url: str, *, timeout: int = 30, headers: dict | None = None) -> urllib.request.Request:
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    return urllib.request.Request(url, headers=hdrs)


def http_get(url: str, *, timeout: int = 30, headers: dict | None = None) -> bytes:
    """Fetch a URL and return the body bytes, following redirects."""
    req = _request(url, timeout=timeout, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise NetworkError(f"HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise NetworkError(f"Network error for {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise NetworkError(f"Timed out fetching {url}") from exc


def http_get_text(url: str, **kw) -> str:
    return http_get(url, **kw).decode("utf-8", errors="replace")


def http_get_json(url: str, **kw) -> dict | list:
    return json.loads(http_get_text(url, **kw))


def github_token() -> str | None:
    """Find a GitHub token, in order of preference.

    Environment first, so scripted runs can override. Then the `gh` CLI, whose
    stored credential lets a private self-update repo work without extra setup.
    The value is cached so we only shell out once per run.
    """
    global _GITHUB_TOKEN_CACHE
    if _GITHUB_TOKEN_CACHE is not _UNSET:
        return _GITHUB_TOKEN_CACHE

    token = (os.environ.get("GITHUB_TOKEN")
             or os.environ.get("REAPER_SUITE_GITHUB_TOKEN")
             or os.environ.get("GH_TOKEN"))
    if not token and have("gh"):
        try:
            proc = run(["gh", "auth", "token"], timeout=10)
            if proc.returncode == 0 and proc.stdout.strip():
                token = proc.stdout.strip()
        except Exception:  # noqa: BLE001 - a missing gh is not an error
            token = None
    _GITHUB_TOKEN_CACHE = token
    return token


def github_headers() -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def download(url: str, dest: Path, *, timeout: int = 120, progress=None) -> Path:
    """Stream a URL to dest, atomically. Emits progress(bytes_done, total)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = _request(url, timeout=timeout)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except urllib.error.HTTPError as exc:
        tmp.unlink(missing_ok=True)
        raise NetworkError(f"HTTP {exc.code} downloading {url}") from exc
    except urllib.error.URLError as exc:
        tmp.unlink(missing_ok=True)
        raise NetworkError(f"Network error downloading {url}: {exc.reason}") from exc
    tmp.replace(dest)
    return dest


# --------------------------------------------------------------------------
# Caching
# --------------------------------------------------------------------------

def _cache_path(key: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)
    return CACHE_DIR / f"{safe}.json"


def cache_get(key: str) -> object | None:
    path = _cache_path(key)
    try:
        payload = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if time.time() - payload.get("_ts", 0) > CACHE_TTL:
        return None
    return payload.get("value")


def cache_put(key: str, value: object) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _cache_path(key).write_text(json.dumps({"_ts": time.time(), "value": value}))
    except OSError:
        pass


def cache_clear() -> None:
    if CACHE_DIR.exists():
        for f in CACHE_DIR.glob("*.json"):
            f.unlink(missing_ok=True)


def cached(key: str, producer) -> object | None:
    """Return a cached value or run producer and cache its result. Network
    failures return None rather than raising, so a stale machine still works."""
    value = cache_get(key)
    if value is not None:
        return value
    try:
        value = producer()
    except NetworkError:
        return None
    if value is not None:
        cache_put(key, value)
    return value


# --------------------------------------------------------------------------
# Version detection
# --------------------------------------------------------------------------

@dataclass
class Release:
    name: str            # tool name: reaper / sws / reapack
    version: str         # upstream version, e.g. "7.82" or "2.14.0.7"
    url: str             # canonical download URL for this machine's arch
    arch: str            # the arch token used
    published: float = 0.0   # release date as a Unix timestamp, when known
    extra: dict = field(default_factory=dict)


def _version_key(v: str) -> tuple:
    """Sort key that treats '7.82' > '7.9' correctly and tolerates '#3' builds."""
    nums = re.findall(r"\d+", v)
    return tuple(int(n) for n in nums) if nums else (0,)


def reaper_version_key(v: str) -> tuple:
    return _version_key(v)


def latest_reaper() -> Release | None:
    """Scrape the official download page for the current REAPER for this arch."""
    arch = arch_for("reaper")

    def producer():
        html = http_get_text(REAPER_DL_PAGE)
        # The Linux tarball links look like files/7.x/reaper782_linux_x86_64.tar.xz
        pattern = re.compile(
            r"files/(\d+)\.x/reaper(\d+)_linux_" + re.escape(arch) + r"\.tar\.xz"
        )
        match = pattern.search(html)
        if not match:
            # Fall back to the headline "Version X.YZ" if the arch link is absent.
            ver_match = re.search(r"Version\s+(\d+\.\d+)", html)
            if not ver_match:
                return None
            ver = ver_match.group(1)
            major = ver.split(".")[0]
            return {
                "version": ver,
                "url": REAPER_FILE_TMPL.format(major=major, ver=ver.replace(".", ""), arch=arch),
            }
        major, ver_digits = match.group(1), match.group(2)
        # reaper782 -> 7.82 ; reaper700 -> 7.00 (digits after the major)
        ver = f"{ver_digits[0]}.{ver_digits[1:]}"
        url = REAPER_FILE_TMPL.format(major=major, ver=ver_digits, arch=arch)
        return {"version": ver, "url": url}

    data = cached("reaper_latest", producer)
    if not data:
        return None
    return Release("REAPER", data["version"], data["url"], arch)


def _iso_to_ts(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        import datetime
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return 0.0


def latest_sws() -> Release | None:
    """SWS via the GitHub releases API (exact tag + asset), site scrape fallback."""
    arch = arch_for("sws")

    def producer():
        try:
            data = http_get_json(f"{GITHUB_API}/repos/{SWS_GITHUB}/releases/latest",
                                 headers=github_headers())
            tag = data.get("tag_name") or ""
            ver = tag.lstrip("v")
            published = _iso_to_ts(data.get("published_at"))
            asset = None
            for a in data.get("assets", []):
                if a.get("name", "").endswith(f"-{arch}.so"):
                    asset = a.get("browser_download_url")
                    break
            if ver:
                if not asset:
                    asset = f"https://github.com/{SWS_GITHUB}/releases/download/{tag}/sws-{ver}-Linux-{arch}.tar.xz"
                return {"version": ver, "url": asset, "published": published}
        except (NetworkError, ValueError, KeyError):
            pass
        # Fallback: scrape the SWS page for "vX.Y.Z #N".
        html = http_get_text(SWS_INDEX)
        m = re.search(r"Latest stable version:\s*<br\s*/?>\s*v([\d.]+)\s*#(\d+)", html)
        if not m:
            m = re.search(r"v(\d+\.\d+\.\d+(?:\.\d+)?)\s*#\d+", html)
        if not m:
            return None
        ver = m.group(1)
        return {"version": ver, "url": SWS_FILE_TMPL.format(ver=ver, swsarch=arch), "published": 0.0}

    data = cached("sws_latest", producer)
    if not data:
        return None
    return Release("SWS", data["version"], data["url"], arch,
                   published=data.get("published", 0.0))


def latest_reapack() -> Release | None:
    """ReaPack via the Codeberg releases API (the canonical project home)."""
    arch = arch_for("reapack")

    def producer():
        try:
            releases = http_get_json(
                f"{CODEBERG_API}/repos/{REAPACK_CODEBERG}/releases?limit=5")
            for rel in releases:
                tag = rel.get("tag_name") or ""
                ver = tag.lstrip("v")
                if not ver:
                    continue
                published = _iso_to_ts(rel.get("published_at"))
                asset_name = REAPACK_ASSET_TMPL.format(arch=arch)
                for a in rel.get("assets", []):
                    if a.get("name") == asset_name:
                        return {"version": ver, "url": a.get("browser_download_url"),
                                "published": published}
                return {
                    "version": ver,
                    "url": f"https://github.com/{REAPACK_GITHUB}/releases/download/{tag}/{asset_name}",
                    "published": published,
                }
        except (NetworkError, ValueError, KeyError, TypeError):
            pass
        # Fallback: GitHub mirror.
        try:
            data = http_get_json(f"{GITHUB_API}/repos/{REAPACK_GITHUB}/releases/latest",
                                 headers=github_headers())
            tag = data.get("tag_name") or ""
            ver = tag.lstrip("v")
            asset_name = REAPACK_ASSET_TMPL.format(arch=arch)
            for a in data.get("assets", []):
                if a.get("name") == asset_name:
                    return {"version": ver, "url": a.get("browser_download_url")}
        except (NetworkError, ValueError, KeyError):
            pass
        return None

    data = cached("reapack_latest", producer)
    if not data:
        return None
    return Release("ReaPack", data["version"], data["url"], arch,
                   published=data.get("published", 0.0))


# --------------------------------------------------------------------------
# Installed version detection
# --------------------------------------------------------------------------

def _clean_version(value: str | None) -> str | None:
    """Strip NUL bytes and whitespace REAPER sometimes leaves in version files."""
    if value is None:
        return None
    cleaned = value.replace("\x00", "").strip()
    return cleaned or None


def _version_from_whatsnew(root: Path) -> str | None:
    """The tarball ships whatsnew.txt, whose first line names the version, like
    'REAPER 7.82: ...'. This is the most reliable read for an install we did not
    make ourselves (for example one done with Cockos' own install-reaper.sh)."""
    for name in ("whatsnew.txt", "whatsnew-<t>_linux.txt"):
        f = root / name
        if f.exists():
            try:
                first = f.read_text(errors="replace").splitlines()[:5]
            except OSError:
                continue
            for line in first:
                m = re.search(r"REAPER\s+(\d+\.\d+)", line)
                if m:
                    return m.group(1)
    # REAPER also drops the rev beside the config on first launch.
    return None


# Directories a REAPER tarball install commonly lives in, most specific first.
def reaper_install_candidates() -> list[Path]:
    home = Path.home()
    cands = [
        DEFAULT_PREFIX,                 # ~/.local/opt/reaper (ours)
        Path("/opt/REAPER"),            # Cockos install-reaper.sh, system-wide
        home / "opt" / "REAPER",        # Cockos install-reaper.sh, user
        Path("/usr/lib/REAPER"),        # Arch package layout
        home / ".local" / "REAPER",
    ]
    return [c for c in cands]


def find_reaper_install() -> Path | None:
    """Return the directory of an existing REAPER install, if any.

    Also follows a `reaper` symlink on PATH (as Cockos' installer creates) back
    to its real directory.
    """
    # A binary on PATH that is a symlink points at the real install.
    exe = have("reaper")
    if exe and Path(exe).is_symlink():
        try:
            real = Path(exe).resolve()
            if real.name == "reaper" and real.exists():
                return real.parent
        except OSError:
            pass

    for cand in reaper_install_candidates():
        if (cand / "reaper").exists():
            return cand
    return None


def resolve_prefix(explicit: Path | None, *, distro: "Distro | None" = None) -> tuple[Path, bool]:
    """Choose where a tarball install should live.

    Returns (prefix, needs_root). The rule:
      * an explicit --prefix always wins;
      * otherwise, if a REAPER already lives in a system location (/opt/REAPER),
        update it there (that needs root);
      * otherwise use the per-user prefix, which needs no root.
    """
    if explicit is not None:
        parent = explicit.parent
        return explicit, not (parent.exists() and os.access(parent, os.W_OK))

    existing = find_reaper_install()
    if existing is not None:
        # Never update a package-manager install from a tarball; that fights the
        # package. /usr/lib/REAPER belongs to pacman, /opt/REAPER to Cockos's
        # own installer (which we deliberately do update in place).
        if existing == Path("/usr/lib/REAPER"):
            return DEFAULT_PREFIX, False
        if existing == Path("/opt/REAPER"):
            parent = existing.parent
            return existing, not (parent.exists() and os.access(parent, os.W_OK))
        if existing == DEFAULT_PREFIX or existing.is_relative_to(Path.home()):
            return existing, False

    return DEFAULT_PREFIX, False


def _sudo_write_tree(src: Path, dest: Path, *, noninteractive: bool = False) -> None:
    """Replace dest with src, using sudo only when the destination's parent is
    not writable (a system install).

    Keeps a .bak of the previous tree so a failed update does not destroy a
    working install. Writability is judged on the parent directory, because the
    swap creates the target name fresh and it may not exist yet.
    """
    # The swap happens in the parent directory, so that is what must be writable.
    parent = dest.parent
    backup = parent / (dest.name + ".bak")

    user_owns_parent = parent.exists() and os.access(parent, os.W_OK)

    if user_owns_parent:
        # Plain, unprivileged swap.
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        if dest.exists():
            dest.rename(backup)
        src.rename(dest)
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return

    prefix = sudo_prefix()
    if not prefix:
        raise RuntimeError(f"{dest} is not writable and no sudo/doas is available")

    # Copy staging into place with root rights.
    run(prefix + ["rm", "-rf", str(backup)], capture=False)
    if dest.exists():
        run(prefix + ["mv", str(dest), str(backup)], capture=False)
    run(prefix + ["cp", "-a", str(src), str(dest)], capture=False)
    run(prefix + ["rm", "-rf", str(backup)], capture=False)
    # Clean up the unprivileged staging copy.
    if src.exists() and os.access(src.parent, os.W_OK):
        shutil.rmtree(src, ignore_errors=True)


def installed_reaper_tarball(prefix: Path | None = None) -> str | None:
    """Read the version of a tarball-installed REAPER.

    Checks, in order: our own marker, REAPER's install rev, and the shipped
    whatsnew.txt. If no prefix is given, any existing install is used so a
    REAPER that was installed by other means is still recognised.
    """
    roots: list[Path] = []
    if prefix is not None:
        roots.append(prefix)
    else:
        roots.append(DEFAULT_PREFIX)
        found = find_reaper_install()
        if found:
            roots.append(found)

    for root in roots:
        marker = root / ".reaper-suite-version"
        if marker.exists():
            val = _clean_version(marker.read_text(errors="replace"))
            if val:
                return val
        rev_file = root / "reaper-install-rev.txt"
        if rev_file.exists():
            val = _clean_version(rev_file.read_text(errors="replace"))
            if val:
                return val
        # REAPER keeps its rev with the config on first launch.
        cfg_rev = Path.home() / ".config" / "REAPER" / "reaper-install-rev.txt"
        if cfg_rev.exists():
            val = _clean_version(cfg_rev.read_text(errors="replace"))
            if val and (root / "reaper").exists():
                return val
        ver = _version_from_whatsnew(root)
        if ver:
            return ver
    return None


def installed_reaper_package(distro: Distro) -> str | None:
    """Ask the distro package manager for the installed REAPER version."""
    if distro.uses_pacman:
        res = run(["pacman", "-Q", "reaper"])
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.split()[-1]
    elif distro.uses_apt:
        res = run(["dpkg-query", "-W", "-f=${Version}", "reaper"])
        if res.returncode == 0 and res.stdout.strip():
            ver = res.stdout.strip()
            # Debian versions carry a revision suffix; keep the upstream part.
            return ver.split("-")[0].lstrip("v")
    elif distro.uses_xbps:
        res = run(["xbps-query", "-p", "reaper"])
        if res.returncode == 0 and res.stdout.strip():
            for line in res.stdout.splitlines():
                if "reaper-" in line:
                    m = re.search(r"reaper-([\d.]+)_", line)
                    if m:
                        return m.group(1)
    return None


def resource_dir(prefix: Path | None = None, *, portable: bool | None = None) -> Path:
    """The directory REAPER keeps its config and UserPlugins in.

    For a portable install (a reaper.ini sits beside the binary) that is the
    prefix itself. For a system install — or any install that is not portable —
    it is ~/.config/REAPER, which is where REAPER looks by default.

    `portable` lets a caller state the intent before the install exists, so
    extensions land in the right place on a fresh setup.
    """
    if portable is True and prefix is not None:
        return prefix
    if portable is False:
        return Path.home() / ".config" / "REAPER"
    # Infer when the caller did not say.
    if prefix is not None and (prefix / "reaper.ini").exists():
        return prefix
    if prefix is not None and prefix not in (Path("/opt/REAPER"), Path("/usr/lib/REAPER")):
        if (prefix / "reaper").exists() or (prefix / ".reaper-suite-version").exists():
            return prefix
    if (DEFAULT_PREFIX / "reaper.ini").exists():
        return DEFAULT_PREFIX
    return Path.home() / ".config" / "REAPER"


def installed_sws(distro: "Distro | None" = None, prefix: Path | None = None) -> str | None:
    """SWS does not record its version on disk. Prefer the package manager when
    it owns the file; otherwise use the sidecar note this tool writes, or simply
    report that a .so is present."""
    if distro is not None and distro.uses_pacman and package_installed(distro, "sws"):
        ver = package_version(distro, "sws")
        if ver:
            return ver
    res_dir = resource_dir(prefix)
    plugins = res_dir / "UserPlugins"
    so = plugins / f"reaper_sws-{arch_for('sws')}.so"
    if not so.exists() and plugins.exists():
        matches = list(plugins.glob("reaper_sws-*.so"))
        if matches:
            so = matches[0]
    marker = STATE_DIR / "sws-version.txt"
    if marker.exists() and so.exists():
        return _clean_version(marker.read_text(errors="replace"))
    if so.exists():
        return "installed"
    return None


def _newest_mtime(paths: list[Path]) -> float:
    """Newest mtime among the given files, or 0."""
    newest = 0.0
    for p in paths:
        try:
            newest = max(newest, p.stat().st_mtime)
        except OSError:
            pass
    return newest


def installed_sws_mtime(prefix: Path | None = None) -> float:
    plugins = resource_dir(prefix) / "UserPlugins"
    if not plugins.exists():
        return 0.0
    return _newest_mtime(list(plugins.glob("reaper_sws-*.so")))


def installed_reapack_mtime(prefix: Path | None = None) -> float:
    plugins = resource_dir(prefix) / "UserPlugins"
    if not plugins.exists():
        return 0.0
    return _newest_mtime(list(plugins.glob("reaper_reapack-*.so")))


def installed_reapack(distro: "Distro | None" = None, prefix: Path | None = None) -> str | None:
    if distro is not None and distro.uses_pacman and package_installed(distro, "reapack"):
        ver = package_version(distro, "reapack")
        if ver:
            return ver
    res_dir = resource_dir(prefix)
    plugins = res_dir / "UserPlugins"
    if plugins.exists() and list(plugins.glob("reaper_reapack-*.so")):
        marker = STATE_DIR / "reapack-version.txt"
        if marker.exists():
            return _clean_version(marker.read_text(errors="replace")) or "installed"
        return "installed"
    return None


# --------------------------------------------------------------------------
# Install: tarballs
# --------------------------------------------------------------------------

def _safe_extract(tar: tarfile.TarFile, dest: Path) -> None:
    """Extract a tarball, refusing entries that escape dest."""
    dest = dest.resolve()
    for member in tar.getmembers():
        target = (dest / member.name).resolve()
        if not str(target).startswith(str(dest) + os.sep) and target != dest:
            raise RuntimeError(f"Unsafe path in archive: {member.name}")
    tar.extractall(dest)


def _open_tar(path: Path) -> tarfile.TarFile:
    """Open .tar.xz or .tar.gz transparently."""
    name = str(path).lower()
    if name.endswith(".xz"):
        return tarfile.open(path, "r:xz")
    if name.endswith((".gz", ".tgz")):
        return tarfile.open(path, "r:gz")
    return tarfile.open(path, "r:*")


def install_reaper_tarball(release: Release, *, prefix: Path | None = None,
                           portable: bool | None = None) -> Path:
    """Install REAPER from the official tarball.

    The tarball ships a top directory `reaper_linux_<arch>/REAPER/`. We copy that
    REAPER/ tree into `prefix`. For a fresh per-user install we make it portable
    (config beside the binary). When updating a system install that already keeps
    its config in ~/.config/REAPER, we leave that arrangement alone.

    A root-owned prefix is swapped with sudo, keeping a .bak of the old tree.
    """
    prefix = prefix or DEFAULT_PREFIX
    # A system install keeps its config in ~/.config; a private one is portable.
    if portable is None:
        portable = prefix != Path("/opt/REAPER") and prefix != Path("/usr/lib/REAPER")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_root = CACHE_DIR / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(tmp_root)) as tmp:
        tarball = Path(tmp) / f"reaper-{release.version}.tar.xz"
        download(release.url, tarball)
        extract_root = Path(tmp) / "x"
        extract_root.mkdir()
        with _open_tar(tarball) as tar:
            _safe_extract(tar, extract_root)

        # Find the REAPER directory no matter the top-level folder name.
        candidates = list(extract_root.glob("*/REAPER")) + list(extract_root.glob("REAPER"))
        if not candidates:
            raise RuntimeError("Could not find a REAPER/ directory in the tarball")
        src = candidates[0]

        # Build the new tree in a staging dir. Use the target's parent when we
        # can write there (so the final swap is a cheap rename), otherwise stage
        # in the cache and copy in with sudo.
        if os.access(prefix.parent, os.W_OK):
            staging = prefix.parent / (prefix.name + ".new")
        else:
            staging = tmp_root / f"{prefix.name}.new.{os.getpid()}"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(src, staging, symlinks=True)

        # Carry the user's state forward from the existing install.
        preserve = {"reaper.ini", "reaper-install-rev.txt", "UserPlugins", "ColorThemes",
                    "Scripts", "KeyMaps", "Data", "Effects", "OSC", "LangPack",
                    "FXChains", "Cursors", "MouseMaps", "MIDINoteNames", "Projects"}
        if prefix.exists():
            for name in preserve:
                b = prefix / name
                if b.exists():
                    dest = staging / name
                    if dest.exists():
                        if b.is_dir():
                            shutil.rmtree(dest, ignore_errors=True)
                        else:
                            dest.unlink()
                    (shutil.copytree(b, dest, symlinks=True)
                     if b.is_dir() else shutil.copy2(b, dest))

        # Portable installs get config inside the prefix.
        if portable:
            (staging / "reaper.ini").touch()
        # Record our own version marker: the stock tarball does not ship one.
        try:
            (staging / ".reaper-suite-version").write_text(release.version)
        except OSError:
            pass

        # Swap staging into place (with sudo when the target is root-owned).
        _sudo_write_tree(staging, prefix)

    return prefix


def install_sws_tarball(release: Release, *, prefix: Path | None = None) -> Path:
    """Install the SWS extension into the REAPER resource UserPlugins dir.

    SWS arrives in one of two shapes:
      * the site bundle (sws-X-Linux-arch.tar.xz): UserPlugins/*.so + Data/ + Scripts/
      * the GitHub asset (reaper_sws-arch.so): a bare shared object.

    Both end up as UserPlugins/reaper_sws-<arch>.so; only the bundle carries the
    Data/ and Scripts/ folders, which we merge into the resource dir when present.
    """
    res_dir = resource_dir(prefix)
    plugins = res_dir / "UserPlugins"
    plugins.mkdir(parents=True, exist_ok=True)

    is_tarball = release.url.endswith((".tar.xz", ".tar.gz", ".tgz"))
    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / ("sws.tar.xz" if is_tarball else "reaper_sws.so")
        download(release.url, blob)

        if is_tarball:
            extract_root = Path(tmp) / "x"
            extract_root.mkdir()
            with _open_tar(blob) as tar:
                _safe_extract(tar, extract_root)
            so_files = list(extract_root.rglob("reaper_sws-*.so"))
            for so in so_files:
                shutil.copy2(so, plugins / so.name)
                os.chmod(plugins / so.name, 0o755)
            if not so_files:
                raise RuntimeError("No reaper_sws .so in the SWS tarball")
            # Merge Data/, Scripts/ and any other folders shipped at the top level.
            for sub in extract_root.iterdir():
                if sub.is_dir() and sub.name != "UserPlugins":
                    target = res_dir / sub.name
                    target.mkdir(parents=True, exist_ok=True)
                    _merge_tree(sub, target)
        else:
            name = f"reaper_sws-{release.arch}.so"
            shutil.copy2(blob, plugins / name)
            os.chmod(plugins / name, 0o755)

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "sws-version.txt").write_text(release.version)
    return plugins


def install_reapack_tarball(release: Release, *, prefix: Path | None = None) -> Path:
    """ReaPack ships as a bare .so; drop it straight into UserPlugins."""
    res_dir = resource_dir(prefix)
    plugins = res_dir / "UserPlugins"
    plugins.mkdir(parents=True, exist_ok=True)
    target = plugins / REAPACK_ASSET_TMPL.format(arch=release.arch)
    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / "reapack.so"
        download(release.url, blob)
        shutil.copy2(blob, target)
        os.chmod(target, 0o755)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "reapack-version.txt").write_text(release.version)
    return target


def _merge_tree(src: Path, dst: Path) -> None:
    for item in src.iterdir():
        out = dst / item.name
        if item.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            _merge_tree(item, out)
        else:
            shutil.copy2(item, out)


# --------------------------------------------------------------------------
# Install: package managers
# --------------------------------------------------------------------------

PACKAGE_NAMES = {
    "arch": {"reaper": "reaper", "sws": "sws", "reapack": "reapack"},
    "debian": {"reaper": "reaper", "sws": "sws", "reapack": "reapack"},
    "void": {"reaper": "reaper", "sws": "sws", "reapack": "reapack"},
}


def package_available(distro: Distro, package: str) -> bool:
    if distro.uses_pacman:
        res = run(["pacman", "-Si", package])
        return res.returncode == 0
    if distro.uses_apt:
        res = run(["apt-cache", "show", package])
        return res.returncode == 0
    if distro.uses_xbps:
        res = run(["xbps-query", "-R", "-s", f"^{package}-"])
        return res.returncode == 0 and package in res.stdout
    return False


def package_installed(distro: Distro, package: str) -> bool:
    if distro.uses_pacman:
        return run(["pacman", "-Q", package]).returncode == 0
    if distro.uses_apt:
        return run(["dpkg-query", "-W", "-f=${Status}", package]).stdout.strip().startswith("install ok")
    if distro.uses_xbps:
        return run(["xbps-query", "-p", package]).returncode == 0
    return False


def package_version(distro: Distro, package: str) -> str | None:
    if distro.uses_pacman:
        res = run(["pacman", "-Q", package])
        if res.returncode == 0:
            return res.stdout.split()[-1]
    if distro.uses_apt:
        res = run(["dpkg-query", "-W", "-f=${Version}", package])
        if res.returncode == 0:
            return res.stdout.strip()
    if distro.uses_xbps:
        res = run(["xbps-query", "-p", package])
        if res.returncode == 0:
            m = re.search(r"revision:\s*(\S+)", res.stdout)
            if m:
                return m.group(1)
    return None


def package_upgradable(distro: Distro, package: str) -> bool:
    """Report whether the package manager has a newer candidate than installed."""
    if distro.uses_pacman:
        res = run(["pacman", "-Qu", package])
        return res.returncode == 0 and res.stdout.strip() != ""
    if distro.uses_apt:
        res = run(["apt-get", "-s", "install", "--only-upgrade", package])
        return "0 upgraded" not in res.stdout
    if distro.uses_xbps:
        res = run(["xbps-install", "-un", package])
        return res.returncode == 0 and package in res.stdout
    return False


def install_packages(distro: Distro, packages: list[str], *, noninteractive: bool = False) -> bool:
    """Install/upgrade packages with the native tool. Returns True on success."""
    if not packages:
        return True
    if distro.uses_pacman:
        cmd = sudo_prefix() + ["pacman", "-S", "--needed", "--noconfirm", *packages]
    elif distro.uses_apt:
        env_prefix = ["env", "DEBIAN_FRONTEND=noninteractive"] if noninteractive else []
        cmd = sudo_prefix() + env_prefix + ["apt-get", "install", "-y", *packages]
    elif distro.uses_xbps:
        cmd = sudo_prefix() + ["xbps-install", "-y", *packages]
    else:
        return False
    res = run(cmd, capture=False)
    return res.returncode == 0


def refresh_package_db(distro: Distro, *, noninteractive: bool = False) -> None:
    if distro.uses_pacman:
        run(sudo_prefix() + ["pacman", "-Sy"], capture=False)
    elif distro.uses_apt:
        env_prefix = ["env", "DEBIAN_FRONTEND=noninteractive"] if noninteractive else []
        run(sudo_prefix() + env_prefix + ["apt-get", "update"], capture=False)
    elif distro.uses_xbps:
        run(sudo_prefix() + ["xbps-install", "-S"], capture=False)


def aur_helper() -> str | None:
    """The AUR helper to use on Arch, if one is installed."""
    for helper in ("yay", "paru"):
        if have(helper):
            return helper
    return None


def install_aur_packages(packages: list[str], *, noninteractive: bool = False) -> bool:
    """Install from the AUR with yay or paru. Never prompts for a helper choice."""
    helper = aur_helper()
    if not helper or not packages:
        return False
    cmd = [helper, "-S", "--needed", "--noconfirm", *packages]
    res = run(cmd, capture=False)
    return res.returncode == 0


def aur_available(package: str) -> bool:
    """Ask the AUR helper whether a package exists, without installing it."""
    helper = aur_helper()
    if not helper:
        return False
    return run([helper, "-Si", package]).returncode == 0


# --------------------------------------------------------------------------
# Licence handling
# --------------------------------------------------------------------------

def license_search_paths() -> list[Path]:
    """Candidate locations, most specific first.

    1. An explicit path from the environment (REAPER_LICENSE or REAPER_LICENSE_FILE).
    2. A drop-box next to this tool's config.
    3. The Nextcloud folder, for machines that sync it.
    """
    paths: list[Path] = []
    for var in ("REAPER_LICENSE", "REAPER_LICENSE_FILE"):
        val = os.environ.get(var)
        if val:
            paths.append(Path(val).expanduser())
    paths.append(CONFIG_DIR / LICENSE_FILENAME)
    paths.append(Path.home() / "Nextcloud" / "Licenser-koder" / "Reaper" / LICENSE_FILENAME)
    # Any user-synced Nextcloud variant.
    paths.extend(sorted((Path.home() / "Nextcloud").glob("*/Licenser-koder/Reaper/" + LICENSE_FILENAME))
                 if (Path.home() / "Nextcloud").exists() else [])
    return paths


def find_license() -> Path | None:
    for path in license_search_paths():
        try:
            if path.is_file() and path.stat().st_size > 0:
                return path
        except OSError:
            continue
    return None


def license_target(prefix: Path | None = None) -> Path:
    return resource_dir(prefix) / LICENSE_FILENAME


def license_installed(prefix: Path | None = None) -> bool:
    return license_target(prefix).is_file()


def install_license(source: Path, prefix: Path | None = None) -> Path:
    target = license_target(prefix)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    # REAPER is happy with 0600 here; it is not meant to be world-readable.
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def license_looks_valid(path: Path) -> bool:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return False
    return text.lstrip().startswith(":REAPER LICENSE") or "REAPER LICENSE" in text


# --------------------------------------------------------------------------
# Desktop entry, icon, PATH shims
# --------------------------------------------------------------------------

def binary_path(prefix: Path | None = None) -> Path:
    prefix = prefix or DEFAULT_PREFIX
    return prefix / "reaper"


def write_desktop_entry(distro: Distro, *, prefix: Path | None = None,
                        reaper_bin: Path | None = None) -> Path | None:
    """Install a .desktop launcher for a tarball install.

    When your distro's package manager provides REAPER it already ships a
    launcher in /usr/share/applications, and this writes nothing — we never want
    two menu entries fighting, or one pointing at a path that no longer exists.
    """
    # If the package owns REAPER, leave the launcher to the package.
    if package_installed(distro, "reaper"):
        # Remove a launcher we may have written during an earlier tarball install.
        stale = DESKTOP_DIR / "reaper.desktop"
        try:
            if stale.exists() and str(DEFAULT_PREFIX) in stale.read_text(errors="replace"):
                stale.unlink()
        except OSError:
            pass
        return None

    reaper_bin = reaper_bin or binary_path(prefix)
    if not reaper_bin.exists():
        return None

    DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
    target = DESKTOP_DIR / "reaper.desktop"
    icon = install_icon(distro, prefix=prefix)
    icon_line = f"Icon={icon}\n" if icon else "Icon=reaper\n"
    # Debian keeps PipeWire's JACK libraries separate from system libjack.
    # The per-application wrapper selects them without changing other apps.
    jack_wrapper = have("pw-jack")
    command = f"{jack_wrapper} {reaper_bin}" if jack_wrapper else str(reaper_bin)
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=REAPER\n"
        "GenericName=Digital Audio Workstation\n"
        "Comment=Audio production without limits\n"
        f"Exec={command} %f\n"
        f"{icon_line}"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;AudioVideoEditing;\n"
        "MimeType=application/x-reaper-project;\n"
        "Keywords=audio;music;daw;reaper;recording;\n"
        "StartupWMClass=REAPER\n"
    )
    target.write_text(content)
    os.chmod(target, 0o644)

    if have("update-desktop-database"):
        run(["update-desktop-database", str(DESKTOP_DIR)])
    return target


def install_icon(distro: Distro, *, prefix: Path | None = None) -> str | None:
    """Reuse the icon REAPER ships in its tarball, or the package's, if present."""
    prefix = prefix or DEFAULT_PREFIX
    candidates = [
        prefix / "Resources" / "reaper.png",
        prefix / "Resources" / "main.png",
        Path("/usr/lib/REAPER/Resources/reaper.png"),
        Path("/usr/share/pixmaps/reaper.png"),
    ]
    for src in candidates:
        if src.exists():
            ICON_DIR.mkdir(parents=True, exist_ok=True)
            for size in ("256x256", "128x128", "64x64"):
                d = ICON_DIR / size / "apps"
                d.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(src, d / "reaper.png")
                except OSError:
                    pass
            return "reaper"
    if Path("/usr/share/icons/hicolor/256x256/apps/reaper.png").exists():
        return "reaper"
    return None


def ensure_path_shim(prefix: Path | None = None) -> Path | None:
    """Make a per-user launcher, using PipeWire's JACK wrapper when available."""
    prefix = prefix or DEFAULT_PREFIX
    binary = prefix / "reaper"
    if not binary.exists():
        return None
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    link = bin_dir / "reaper"
    try:
        if link.is_symlink():
            if link.resolve() != binary.resolve():
                return None
            link.unlink()
        elif link.exists():
            if not link.is_file() or "# reaper-suite launcher" not in link.read_text(errors="replace"):
                return None
        wrapper = have("pw-jack")
        if wrapper:
            link.write_text("#!/bin/sh\n# reaper-suite launcher\nexec " + shlex.quote(wrapper) + " "
                            + shlex.quote(str(binary)) + ' "$@"\n')
            link.chmod(0o755)
        else:
            if link.exists():
                link.unlink()
            link.symlink_to(binary)
    except OSError:
        return None
    return link


def path_has(bin_dir: Path) -> bool:
    return str(bin_dir) in os.environ.get("PATH", "").split(os.pathsep)


# --------------------------------------------------------------------------
# Audio environment checks
# --------------------------------------------------------------------------

@dataclass
class AudioCheck:
    name: str
    ok: bool
    detail: str
    hint: str = ""


def audio_checks() -> list[AudioCheck]:
    checks: list[AudioCheck] = []

    # Real-time scheduling group membership (audio / realtime).
    groups = set()
    try:
        import grp
        groups = {grp.getgrgid(g).gr_name for g in os.getgroups()}
    except (ImportError, KeyError):
        pass
    rt_group = None
    for g in ("audio", "realtime", "jack"):
        if g in groups:
            rt_group = g
            break
    checks.append(AudioCheck(
        "Realtime group",
        rt_group is not None,
        f"member of '{rt_group}'" if rt_group else "not in audio/realtime/jack",
        "add yourself: sudo usermod -aG audio $USER  (log out and back in)",
    ))

    # rtprio / memlock limits.
    limits = read_limits()
    has_rtprio = bool(re.search(r"@?(audio|realtime)\s+-\s+rtprio", limits))
    checks.append(AudioCheck(
        "rtprio limit",
        has_rtprio,
        "configured" if has_rtprio else "no @audio rtprio rule found",
        "add to /etc/security/limits.d/99-reaper.conf:\n"
        "  @audio - rtprio 95\n  @audio - memlock unlimited",
    ))

    # JACK / PipeWire-JACK presence.
    jack = have("jackd") or have("pw-jack") or have("pipewire")
    which = "jackd" if have("jackd") else ("pw-jack" if have("pw-jack") else ("pipewire" if have("pipewire") else ""))
    checks.append(AudioCheck("JACK/PipeWire", bool(jack),
                             which or "none found",
                             "install jack2 or pipewire-jack for low-latency routing (optional)"))

    # ffmpeg for video rendering.
    checks.append(AudioCheck("ffmpeg", bool(have("ffmpeg")),
                             have("ffmpeg") or "missing",
                             "optional: needed for video rendering in REAPER"))

    # GTK / gdk-3 runtime library.
    gtk = any(Path(p).exists() for p in (
        "/usr/lib/libgtk-3.so.0", "/usr/lib/x86_64-linux-gnu/libgtk-3.so.0",
        "/usr/lib64/libgtk-3.so.0"))
    checks.append(AudioCheck("GTK3 (libSwell)", gtk or bool(have("pkg-config")),
                             "present" if gtk else "not detected",
                             "install gtk3 — the stock libSwell targets gdk-3"))

    return checks


# --------------------------------------------------------------------------
# Audio system diagnostics and optimisation
# --------------------------------------------------------------------------

LIMITS_FILE = Path("/etc/security/limits.d/99-reaper-suite.conf")
PIPEWIRE_USER_CONF = Path.home() / ".config" / "pipewire" / "pipewire.conf.d"
WIREPLUMBER_USER_CONF = Path.home() / ".config" / "wireplumber" / "wireplumber.conf.d"
GOVERNOR_SERVICE_SYSTEMD = Path("/etc/systemd/system/cpu-performance.service")
REAPER_GOVERNOR_UNIT = Path("/etc/systemd/system/reaper-performance.service")

# Persistent kernel-command-line targets, per bootloader.
GRUB_DEFAULT_FILE = Path("/etc/default/grub")
GRUB_CFG = Path("/boot/grub/grub.cfg")
SYSTEMD_BOOT_ENTRIES = Path("/boot/loader/entries")

# Governor services that are not necessarily ours but already keep the CPU at
# performance. If one of these exists we leave it alone instead of adding ours.
KNOWN_GOVERNOR_UNITS = ("cpu-performance.service", "reaper-performance.service",
                        "nirupi-performance.service")
KNOWN_GOVERNOR_RUNIT = ("reaper-governor", "cpu-performance")

# DAW-friendly PipeWire defaults. 48 kHz / 44.1 kHz are the common rates; the
# low quantum keeps round-trip latency down without starving the CPU.
PIPEWIRE_DAW_CONF = """# Written by reaper-suite: low-latency profile for REAPER.
context.properties = {
    default.clock.rate          = 48000
    default.clock.allowed-rates = [ 44100 48000 88200 96000 ]
    default.clock.quantum       = 256
    default.clock.min-quantum   = 32
    default.clock.max-quantum   = 2048
}
"""


def read_limits() -> str:
    """Everything in limits.conf and limits.d, concatenated."""
    text = ""
    try:
        text += Path("/etc/security/limits.conf").read_text(errors="replace")
    except OSError:
        pass
    limits_dir = Path("/etc/security/limits.d")
    if limits_dir.exists():
        for f in sorted(limits_dir.glob("*.conf")):
            try:
                text += f.read_text(errors="replace")
            except OSError:
                pass
    return text


def user_groups() -> set[str]:
    try:
        import grp
        return {grp.getgrgid(g).gr_name for g in os.getgroups()}
    except (ImportError, KeyError):
        return set()


def is_laptop() -> bool:
    """A machine with a battery is treated as a laptop."""
    ps = Path("/sys/class/power_supply")
    if ps.exists():
        for entry in ps.iterdir():
            if entry.name.upper().startswith("BAT"):
                return True
    chassis = Path("/sys/class/dmi/id/chassis_type")
    if chassis.exists():
        try:
            ctype = int(chassis.read_text().strip())
            # 8/9/10/14 are portable chassis types per the DMI spec.
            if ctype in (8, 9, 10, 11, 14, 30, 31, 32):
                return True
            if ctype in (3, 4, 5, 6, 7, 16, 17, 35, 36):
                return False
        except (OSError, ValueError):
            pass
    return False


def cpu_governor() -> str:
    try:
        return Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").read_text().strip()
    except OSError:
        return ""


def cpu_governors_available() -> list[str]:
    try:
        return Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors").read_text().split()
    except OSError:
        return []


def cpu_model() -> tuple[str, int]:
    model = ""
    try:
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.startswith("model name"):
                model = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    return model, os.cpu_count() or 1


def existing_daw_pipewire_conf() -> Path | None:
    """Any existing PipeWire profile that already sets a DAW-style quantum."""
    for d in (PIPEWIRE_USER_CONF, Path("/etc/pipewire/pipewire.conf.d")):
        if not d.exists():
            continue
        for f in d.glob("*.conf"):
            try:
                text = f.read_text(errors="replace")
            except OSError:
                continue
            if "default.clock.quantum" in text and re.search(r"quantum\s*=\s*\d{1,4}", text):
                return f
    return None


def pipewire_conf_present() -> bool:
    return (PIPEWIRE_USER_CONF / "99-reaper-daw.conf").exists() or bool(existing_daw_pipewire_conf())


def is_rtprio_configured() -> bool:
    """True when @audio has both rtprio and memlock set somewhere."""
    text = read_limits()
    has_rt = bool(re.search(r"@?(audio|realtime)\s+-\s+rtprio\s+\d+", text))
    has_mem = bool(re.search(r"@?(audio|realtime)\s+-\s+memlock\s+", text))
    return has_rt and has_mem


def read_kernel_cmdline() -> str:
    try:
        return Path("/proc/cmdline").read_text(errors="replace")
    except OSError:
        return ""


def cmdline_has(token: str) -> bool:
    """True when a bare flag or key=value is on the running kernel cmdline."""
    key = token.split("=", 1)[0]
    return any(f == token or f.split("=", 1)[0] == key
               for f in read_kernel_cmdline().split())


def kernel_has_threadirqs() -> bool:
    return cmdline_has("threadirqs")


def kernel_config_text() -> str:
    """The compiled config for the running kernel, when the distro ships it."""
    import platform
    release = platform.release()
    candidates = [Path(f"/boot/config-{release}")]
    if release:
        candidates.append(Path(f"/lib/modules/{release}/config"))
    for path in candidates:
        try:
            return path.read_text(errors="replace")
        except OSError:
            continue
    try:
        import gzip
        return gzip.decompress(Path("/proc/config.gz").read_bytes()).decode("utf-8", "replace")
    except (OSError, ValueError):
        return ""


def running_preempt_mode() -> str:
    """The preemption model in effect: full, voluntary, none or rt ("" unknown)."""
    for field in read_kernel_cmdline().split():
        if field.startswith("preempt="):
            return field.split("=", 1)[1].strip()
    try:
        value = Path("/sys/kernel/debug/sched/preempt").read_text().strip()
        if value:
            return value
    except OSError:
        pass
    cfg = kernel_config_text()
    if "CONFIG_PREEMPT_RT=y" in cfg:
        return "rt"
    if "CONFIG_PREEMPT_NONE=y" in cfg:
        return "none"
    if "CONFIG_PREEMPT_VOLUNTARY=y" in cfg:
        return "voluntary"
    if "CONFIG_PREEMPT=y" in cfg:
        return "full"
    return ""


def preempt_is_full() -> bool:
    return running_preempt_mode() in ("full", "rt")


def bootloader() -> str:
    """Which bootloader owns the kernel cmdline: grub, systemd-boot or unknown."""
    if (GRUB_DEFAULT_FILE.exists() or GRUB_CFG.exists()) \
            and find_program("update-grub", "grub-mkconfig"):
        return "grub"
    if SYSTEMD_BOOT_ENTRIES.exists() and find_program("bootctl"):
        return "systemd-boot"
    return "unknown"


def _grub_add_tokens(tokens: list[str], prefix: list[str]) -> tuple[bool, str]:
    try:
        text = GRUB_DEFAULT_FILE.read_text(errors="replace")
    except OSError as exc:
        return False, f"cannot read {GRUB_DEFAULT_FILE}: {exc}"
    match = re.search(r"^(GRUB_CMDLINE_LINUX_DEFAULT=)(.*)$", text, re.M)
    if match:
        raw = match.group(2).strip()
        value = raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] == '"' else raw
        current = value.split()
        keys = {t.split("=", 1)[0] for t in current}
        missing = [t for t in tokens if t.split("=", 1)[0] not in keys]
        if not missing:
            return True, "already set"
        line = 'GRUB_CMDLINE_LINUX_DEFAULT="' + " ".join(current + missing) + '"'
        text = text[:match.start()] + line + text[match.end():]
    else:
        line = 'GRUB_CMDLINE_LINUX_DEFAULT="' + " ".join(tokens) + '"'
        text = text.rstrip("\n") + "\n" + line + "\n"
    _backup_file(GRUB_DEFAULT_FILE)
    if not _write_system_file(prefix, GRUB_DEFAULT_FILE, text):
        return False, f"could not write {GRUB_DEFAULT_FILE} (needs root)"
    update_grub = find_program("update-grub")
    grub_mkconfig = find_program("grub-mkconfig")
    if update_grub:
        rc = run(prefix + [update_grub]).returncode
    elif grub_mkconfig:
        rc = run(prefix + [grub_mkconfig, "-o", str(GRUB_CFG)]).returncode
    else:
        return True, "wrote the config; run update-grub by hand"
    return (True, "ok") if rc == 0 else (False, "wrote the config but update-grub failed")


def _systemd_boot_add_tokens(tokens: list[str], prefix: list[str]) -> tuple[bool, str]:
    entries = sorted(SYSTEMD_BOOT_ENTRIES.glob("*.conf"))
    if not entries:
        return False, "no systemd-boot entries found"
    changed = 0
    for entry in entries:
        try:
            text = entry.read_text(errors="replace")
        except OSError:
            continue
        match = re.search(r"^(\s*options\s+)(.*)$", text, re.M)
        if not match:
            continue
        current = match.group(2).split()
        keys = {t.split("=", 1)[0] for t in current}
        missing = [t for t in tokens if t.split("=", 1)[0] not in keys]
        if not missing:
            continue
        line = match.group(1) + " ".join(current + missing)
        new_text = text[:match.start()] + line + text[match.end():]
        _backup_file(entry)
        if not _write_system_file(prefix, entry, new_text):
            return False, f"could not write {entry}"
        changed += 1
    return True, "ok" if changed else "already set"


def add_kernel_cmdline(tokens: list[str], prefix: list[str]) -> tuple[bool, str]:
    """Add tokens to the persistent kernel cmdline for the active bootloader."""
    loader = bootloader()
    if loader == "grub":
        return _grub_add_tokens(tokens, prefix)
    if loader == "systemd-boot":
        return _systemd_boot_add_tokens(tokens, prefix)
    return False, "unsupported bootloader (set the kernel cmdline by hand)"


def existing_governor_service() -> Path | None:
    """A governor service that already keeps the CPU at performance."""
    for name in KNOWN_GOVERNOR_UNITS:
        unit = Path("/etc/systemd/system") / name
        if unit.exists():
            return unit
    for name in KNOWN_GOVERNOR_RUNIT:
        for base in ("/etc/sv", "/var/service"):
            path = Path(base) / name
            if path.exists():
                return path
    return None


@dataclass
class AudioFinding:
    key: str
    label: str
    ok: bool
    detail: str
    fixable: bool = False      # can reaper-suite change this automatically?
    action: str = ""           # short description of the fix
    hint: str = ""             # manual instruction when not fixable


def audio_diagnostics() -> list[AudioFinding]:
    """A full check of everything that affects real-time audio on this machine."""
    findings: list[AudioFinding] = []
    groups = user_groups()

    # 1. Group membership.
    rt_group = next((g for g in ("realtime", "audio", "jack") if g in groups), None)
    findings.append(AudioFinding(
        "group", "Realtime group", rt_group is not None,
        f"member of '{rt_group}'" if rt_group else "not in audio/realtime/jack",
        fixable=True, action="add you to the 'audio' group",
        hint="sudo usermod -aG audio $USER   (log out and back in afterwards)",
    ))

    # 2. rtprio + memlock limits.
    text = read_limits()
    has_rt = bool(re.search(r"@?(audio|realtime)\s+-\s+rtprio\s+\d+", text))
    has_mem = bool(re.search(r"@?(audio|realtime)\s+-\s+memlock\s+", text))
    findings.append(AudioFinding(
        "rtprio", "rtprio/memlock limits", has_rt and has_mem,
        "configured" if has_rt and has_mem else
        (f"rtprio={'yes' if has_rt else 'no'}, memlock={'yes' if has_mem else 'no'}"),
        fixable=True, action="write rtprio/memlock rules",
        hint="add to /etc/security/limits.d/99-reaper-suite.conf:\n"
             "  @audio - rtprio 95\n  @audio - memlock unlimited\n  @audio - nice -19",
    ))

    # 3. Duplicated or conflicting rules.
    rtprios = re.findall(r"@?(?:audio|realtime)\s+-\s+rtprio\s+(\d+)", text)
    duplicated = len(rtprios) > 3
    findings.append(AudioFinding(
        "limits-clean", "Limits without duplicates", not duplicated,
        "clean" if not duplicated else f"{len(rtprios)} rtprio lines (duplicates/overlap)",
        fixable=False,
        hint="tidy /etc/security/limits.d/ by hand — several files set the same thing",
    ))

    # 4. CPU governor.
    gov = cpu_governor()
    govs = cpu_governors_available()
    want_perf = "performance" in govs
    gov_service = existing_governor_service()
    gov_ok = gov == "performance" or not want_perf or gov_service is not None
    gov_detail = gov or "unknown"
    if gov_service is not None and gov != "performance":
        gov_detail += f" (kept by {gov_service.name})"
    findings.append(AudioFinding(
        "governor", "CPU governor", gov_ok, gov_detail,
        fixable=want_perf and gov_service is None and gov != "performance",
        action="set performance (permanent on a desktop, only with REAPER on a laptop)",
        hint="echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor",
    ))

    # 5. threadirqs.
    th = kernel_has_threadirqs()
    findings.append(AudioFinding(
        "threadirqs", "threadirqs (kernel)", th,
        "active" if th else "not active",
        fixable=not th and bootloader() != "unknown",
        action="add 'threadirqs' to the kernel cmdline",
        hint="add 'threadirqs' to the kernel cmdline (GRUB/systemd-boot) for steadier IRQ handling",
    ))

    # 6. Full preemption.
    preempt = running_preempt_mode()
    preempt_ok = preempt in ("full", "rt")
    findings.append(AudioFinding(
        "preempt", "Full preemption (kernel)", preempt_ok,
        preempt or "unknown",
        fixable=not preempt_ok and bootloader() != "unknown",
        action="add 'preempt=full' to the kernel cmdline",
        hint="add 'preempt=full' to the kernel cmdline (GRUB/systemd-boot) for lower latency",
    ))

    # 7. PipeWire present and its quantum.
    pw = have("pipewire")
    findings.append(AudioFinding(
        "pipewire", "PipeWire", bool(pw), pw or "missing",
        fixable=False, hint="install pipewire for modern audio on Linux",
    ))
    existing_pw = existing_daw_pipewire_conf()
    findings.append(AudioFinding(
        "pw-conf", "PipeWire low-latency profile", bool(existing_pw),
        f"present: {existing_pw.name}" if existing_pw else "missing",
        fixable=not existing_pw,
        action=f"write {PIPEWIRE_USER_CONF}/99-reaper-daw.conf" if not existing_pw else "",
        hint="quantum 256, 48 kHz, allowed rates 44.1-96 kHz",
    ))

    # 8. Realtime scheduling usable right now?
    rt_ok = rt_group is not None and has_rt and has_mem
    findings.append(AudioFinding(
        "rt-usable", "Realtime available now", rt_ok,
        "yes" if rt_ok else "no - REAPER gets no RT scheduling",
        fixable=False,
        hint="needs group + limits, then a log out and back in",
    ))

    # 9. Virtual memory swappiness.
    sw = ""
    try:
        sw = Path("/proc/sys/vm/swappiness").read_text().strip()
    except OSError:
        pass
    findings.append(AudioFinding(
        "swappiness", "vm.swappiness", sw.isdigit() and int(sw) <= 20,
        sw or "unknown",
        fixable=True, action="set vm.swappiness=10",
        hint="sudo sysctl -w vm.swappiness=10",
    ))

    # 10. Latency tooling.
    findings.append(AudioFinding(
        "tools", "Latency tools", bool(have("chrt") and have("taskset")),
        ", ".join(t for t in ("chrt", "taskset", "rtirq") if have(t)) or "missing",
        fixable=False, hint="install util-linux (chrt/taskset) for troubleshooting",
    ))

    return findings


def _backup_file(path: Path) -> Path | None:
    """Copy a system file aside before we change it."""
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(path.name + f".bak.{stamp}")
    try:
        shutil.copy2(path, backup)
        return backup
    except OSError:
        return None


def optimize_audio(distro: Distro, *, do_sudo: bool = True) -> tuple[list[str], list[str]]:
    """Apply safe, reversible audio optimisations.

    Returns (done, failed): what changed, and what could not be changed (usually
    because root was needed but unavailable).
    """
    done: list[str] = []
    failed: list[str] = []
    prefix = sudo_prefix(noninteractive=not do_sudo)
    # We can attempt root work whenever an escalation tool exists; whether it
    # succeeds (a cached credential, an askpass helper, or an interactive
    # prompt) is reported per action.
    can_root = os.geteuid() == 0 or bool(prefix)

    # 1. Add the user to the audio group (and realtime where it exists).
    groups = user_groups()
    want_groups = ["audio"]
    if have("getent") and run(["getent", "group", "realtime"]).returncode == 0:
        want_groups.append("realtime")
    missing = [g for g in want_groups if g not in groups]
    if missing and can_root:
        for g in missing:
            if run(prefix + ["usermod", "-aG", g, os.environ.get("USER", "")]).returncode == 0:
                done.append(f"added you to the '{g}' group")
            else:
                failed.append(f"group '{g}' (needs root)")
    elif missing:
        failed.append("group membership (needs root)")

    # 2. rtprio / memlock / nice limits.
    if not is_rtprio_configured():
        if can_root:
            content = (
                "# Written by reaper-suite: real-time scheduling for audio work.\n"
                "# Allows members of 'audio' (and 'realtime') to run REAPER at\n"
                "# real-time priority with locked memory, which is what keeps a\n"
                "# recording glitch-free under load.\n"
                "@audio     -  rtprio     95\n"
                "@audio     -  memlock    unlimited\n"
                "@audio     -  nice       -19\n"
                "@realtime  -  rtprio     95\n"
                "@realtime  -  memlock    unlimited\n"
                "@realtime  -  nice       -19\n"
            )
            tmp = Path(tempfile.mkstemp()[1])
            try:
                tmp.write_text(content)
                backup = _backup_file(LIMITS_FILE)
                if run(prefix + ["install", "-m", "0644", str(tmp), str(LIMITS_FILE)]).returncode == 0:
                    done.append(f"wrote {LIMITS_FILE}")
                    if backup:
                        done.append(f"backup: {backup.name}")
                else:
                    failed.append("rtprio/memlock limits (needs root)")
            finally:
                tmp.unlink(missing_ok=True)
        else:
            failed.append("rtprio/memlock limits (needs root)")

    # 3. PipeWire low-latency profile — skip when one already exists.
    if have("pipewire") and not existing_daw_pipewire_conf():
        try:
            PIPEWIRE_USER_CONF.mkdir(parents=True, exist_ok=True)
            (PIPEWIRE_USER_CONF / "99-reaper-daw.conf").write_text(PIPEWIRE_DAW_CONF)
            done.append(f"wrote {PIPEWIRE_USER_CONF}/99-reaper-daw.conf")
        except OSError as exc:
            done.append(f"could not write the PipeWire profile: {exc}")
    elif existing_daw_pipewire_conf():
        done.append(f"PipeWire DAW profile already present ({existing_daw_pipewire_conf().name}) - skipped")

    # 4. vm.swappiness.
    try:
        sw = int(Path("/proc/sys/vm/swappiness").read_text().strip())
    except (OSError, ValueError):
        sw = 60
    if sw > 20 and can_root:
        conf = Path("/etc/sysctl.d/99-reaper-suite.conf")
        tmp = Path(tempfile.mkstemp()[1])
        try:
            tmp.write_text("vm.swappiness = 10\n")
            if run(prefix + ["install", "-m", "0644", str(tmp), str(conf)]).returncode == 0:
                run(prefix + ["sysctl", "-w", "vm.swappiness=10"])
                done.append("set vm.swappiness=10")
            else:
                failed.append("vm.swappiness (needs root)")
        finally:
            tmp.unlink(missing_ok=True)

    # 5. CPU governor: permanent on a desktop, on-demand on a laptop. Leave an
    # existing governor service (ours or someone else's) untouched.
    govs = cpu_governors_available()
    existing = existing_governor_service()
    if "performance" in govs:
        if existing is not None:
            done.append(f"CPU governor already handled by {existing.name} - skipped")
        elif is_laptop():
            if _install_reaper_governor_units(distro, prefix):
                done.append("CPU governor: performance while REAPER runs (laptop mode)")
            else:
                failed.append("CPU governor service (needs root, or unsupported here)")
        else:
            if _install_permanent_governor(distro, prefix):
                done.append("CPU governor: performance, permanently (desktop)")
            else:
                failed.append("CPU governor service (needs root)")

    # 6. Kernel cmdline: threaded IRQs and full preemption (persistent).
    wanted = []
    if not kernel_has_threadirqs():
        wanted.append("threadirqs")
    if not preempt_is_full():
        wanted.append("preempt=full")
    if wanted:
        if can_root:
            ok, msg = add_kernel_cmdline(wanted, prefix)
            if ok:
                done.append(f"kernel cmdline: {' '.join(wanted)} (reboot to apply)")
            else:
                failed.append(f"kernel cmdline ({msg})")
        else:
            failed.append("kernel cmdline (needs root)")
    else:
        done.append("kernel cmdline already tuned (threadirqs, preempt=full)")

    return done, failed


def _write_system_file(prefix: list[str], path: Path, content: str,
                       mode: str = "0644") -> bool:
    """Write a file under a system path, creating the directory if needed."""
    tmp = Path(tempfile.mkstemp()[1])
    try:
        tmp.write_text(content)
        # Ensure the parent directory exists (install does not create it).
        run(prefix + ["mkdir", "-p", str(path.parent)])
        return run(prefix + ["install", "-m", mode, str(tmp), str(path)]).returncode == 0
    finally:
        tmp.unlink(missing_ok=True)


def _governor_apply_snippet() -> str:
    return (
        "for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do\n"
        "    [ -w \"$f\" ] && echo performance > \"$f\"\n"
        "done\n"
    )


def _install_permanent_governor(distro: Distro, prefix: list[str]) -> bool:
    snippet = _governor_apply_snippet()
    if distro.uses_xbps:
        # Void runs runit: a small service is the natural fit.
        sv = Path("/etc/sv/reaper-governor")
        content = f"#!/bin/sh\nexec 2>&1\n{snippet}exec chpst -b reaper-governor pause\n"
        if not _write_system_file(prefix, sv / "run", content, mode="0755"):
            return False
        run(prefix + ["ln", "-sf", str(sv), "/var/service/reaper-governor"])
        run(prefix + ["sv", "up", "reaper-governor"])
        return True
    # systemd
    unit = (
        "[Unit]\n"
        "Description=Set CPU governor to performance for audio work\n"
        "After=multi-user.target\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "RemainAfterExit=yes\n"
        f"ExecStart=/bin/sh -c '{snippet.strip().replace(chr(10), '; ')}'\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )
    if not _write_system_file(prefix, GOVERNOR_SERVICE_SYSTEMD, unit):
        return False
    run(prefix + ["systemctl", "daemon-reload"])
    run(prefix + ["systemctl", "enable", "--now", "cpu-performance.service"])
    return True


def _install_reaper_governor_units(distro: Distro, prefix: list[str]) -> bool:
    """On a laptop, only switch to performance while REAPER is running."""
    snippet_on = _governor_apply_snippet()
    snippet_off = (
        "for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do\n"
        "    [ -w \"$f\" ] && echo powersave > \"$f\"\n"
        "done\n"
    )
    if distro.uses_xbps:
        # Void/runit: a supervised loop that watches for REAPER.
        sv = Path("/etc/sv/reaper-governor")
        run_script = (
            "#!/bin/sh\n"
            "exec 2>&1\n"
            "while true; do\n"
            "    if pgrep -x reaper >/dev/null; then\n"
            f"{_indent(snippet_on, 8)}"
            "        while pgrep -x reaper >/dev/null; do sleep 2; done\n"
            f"{_indent(snippet_off, 8)}"
            "    fi\n"
            "    sleep 2\n"
            "done\n"
        )
        if not _write_system_file(prefix, sv / "run", run_script, mode="0755"):
            return False
        run(prefix + ["ln", "-sf", str(sv), "/var/service/reaper-governor"])
        # runsvdir only looks for new services at boot, so a fresh symlink is
        # picked up on the next start. Try to start it now anyway; if that does
        # not take, the caller tells the user to reboot.
        run(prefix + ["sv", "up", "reaper-governor"])
        return True

    unit = (
        "[Unit]\n"
        "Description=Performance CPU governor while REAPER runs\n"
        "PartOf=graphical-session.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        "ExecStart=/bin/sh -c 'while ! pgrep -x reaper >/dev/null; do sleep 1; done; "
        f"{snippet_on.strip().replace(chr(10), '; ')}; "
        "while pgrep -x reaper >/dev/null; do sleep 2; done; "
        f"{snippet_off.strip().replace(chr(10), '; ')}'\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )
    if not _write_system_file(prefix, REAPER_GOVERNOR_UNIT, unit):
        return False
    run(prefix + ["systemctl", "daemon-reload"])
    run(prefix + ["systemctl", "enable", "--now", "reaper-performance.service"])
    return True


def _indent(text: str, spaces: int) -> str:
    pad = " " * spaces
    return "".join(pad + line + "\n" for line in text.rstrip().splitlines())


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------

def load_state() -> dict:
    path = STATE_DIR / "state.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "state.json").write_text(json.dumps(state, indent=2, sort_keys=True))


def record_install(tool: str, version: str, method: str) -> None:
    state = load_state()
    state.setdefault("installed", {})[tool.lower()] = {
        "version": version,
        "method": method,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    save_state(state)


def last_check() -> str | None:
    return load_state().get("last_check")


def mark_checked() -> None:
    state = load_state()
    state["last_check"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save_state(state)


# --------------------------------------------------------------------------
# Backup and restore
# --------------------------------------------------------------------------

def config_root(prefix: Path | None = None) -> Path:
    """The REAPER resource directory whose settings we back up."""
    return resource_dir(prefix)


def host_label() -> str:
    """A short, filesystem-safe name for this machine, e.g. 'othala'."""
    name = os.uname().nodename.split(".")[0]
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("._-")
    return safe or "machine"


def backup_base_dir() -> Path:
    """Where the per-machine backup folders live."""
    cloud = Path.home() / "Nextcloud"
    if cloud.exists():
        return cloud / BACKUP_SUBDIR
    return BACKUP_LOCAL_DIR


def backup_dir(host: str | None = None) -> Path:
    """This machine's backup folder: <base>/<host>."""
    return backup_base_dir() / (host or host_label())


def _backup_dir_candidates() -> list[Path]:
    """Every per-machine folder we should look in, newest use first."""
    dirs = [backup_dir()]
    if BACKUP_LOCAL_DIR != backup_base_dir() and BACKUP_LOCAL_DIR.exists():
        # Local fallback plus any host folders already there.
        dirs.append(BACKUP_LOCAL_DIR / host_label())
    return dirs


def active_theme() -> tuple[str, Path] | None:
    """Read which colour theme REAPER is using, from reaper.ini.

    Returns (display_name, file) or None. REAPER stores the full path in
    lastthemefn5, and sometimes only in lasttheme/lastthemefn4 for older keys.
    """
    ini = config_root() / "reaper.ini"
    if not ini.exists():
        return None
    text = ini.read_text(errors="replace")
    for key in ("lastthemefn5", "lastthemefn4", "lastthemefn3", "lastthemefn2", "lastthemefn"):
        m = re.search(rf"^{key}=(.*)$", text, re.MULTILINE)
        if not m:
            continue
        path = Path(m.group(1).strip())
        if path.exists():
            name = path.stem
            # A .ReaperThemeZip's stem still ends in '.ReaperTheme', trim it.
            name = re.sub(r"\.ReaperTheme$", "", name)
            return name, path
    return None


# --------------------------------------------------------------------------
# Themes (Niru Noir)
# --------------------------------------------------------------------------

NOIR_REPO = "nirucon/nirureaper-noir"
NOIR_BRANCH = "main"
NOIR_FILE = "nirureaper-noir.py"
NOIR_THEME_NAME = "Niru Noir"
NOIR_DEFAULT_THEME_NAME = "Niru Noir Default"
COLOR_THEMES_DIR = Path.home() / ".config" / "REAPER" / "ColorThemes"


def list_installed_themes() -> list[Path]:
    if not COLOR_THEMES_DIR.is_dir():
        return []
    return sorted(COLOR_THEMES_DIR.glob("*.ReaperThemeZip"))


def installed_noir(variant: str = "noir") -> Path | None:
    """The Niru Noir theme of the given variant in this REAPER install."""
    want = (NOIR_DEFAULT_THEME_NAME if variant == "noir-default"
            else NOIR_THEME_NAME).lower()
    for t in list_installed_themes():
        name = t.name.lower()
        # "Niru Noir Default" must not match a plain "Niru Noir" lookup.
        if name.startswith(want + ".reaperthemezip"):
            return t
    return None


def noir_variants_installed() -> dict[str, Path | None]:
    return {"noir": installed_noir("noir"),
            "noir-default": installed_noir("noir-default")}


def have_reapertips_theme() -> bool:
    return any("reapertips" in t.name.lower() for t in list_installed_themes())


def fetch_noir_generator(dest: Path) -> Path:
    """Download the noir generator from its repository.

    Uses the GitHub contents API with the raw media type. That works anonymously
    for the public repository and, with a token, for a private one — and unlike
    the raw host it does not serve a stale branch pointer right after a push.
    Falls back to the raw host if the API is unavailable.
    """
    headers = github_headers()
    headers["Accept"] = "application/vnd.github.raw"
    api = f"{GITHUB_API}/repos/{NOIR_REPO}/contents/{NOIR_FILE}?ref={NOIR_BRANCH}"
    try:
        blob = http_get(api, headers=headers)
    except NetworkError:
        raw = f"https://raw.githubusercontent.com/{NOIR_REPO}/{NOIR_BRANCH}/{NOIR_FILE}"
        blob = http_get(raw, headers=github_headers())

    if len(blob) < 512:
        raise NetworkError("the noir generator came back too small; refusing to use it")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(blob)
    dest.chmod(0o755)
    return dest


def build_noir_theme(*, variant: str = "auto", workdir: Path | None = None) -> Path:
    """Fetch the generator and build one variant. Returns the theme zip path.

    variant is "noir", "noir-default", or "auto" (Reapertips when present, else
    the stock Default theme).
    """
    workdir = workdir or (CACHE_DIR / "noir")
    workdir.mkdir(parents=True, exist_ok=True)
    generator = workdir / NOIR_FILE
    fetch_noir_generator(generator)

    cmd = [sys.executable, str(generator), "--variant", variant,
           "--out", str(workdir / "dist")]
    res = run(cmd)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or "the noir generator failed").strip())

    name = NOIR_DEFAULT_THEME_NAME if variant == "noir-default" else NOIR_THEME_NAME
    built = workdir / "dist" / f"{name}.ReaperThemeZip"
    if not built.exists():
        # "auto" resolves inside the generator; find whatever it produced.
        candidates = sorted((workdir / "dist").glob("Niru Noir*.ReaperThemeZip"))
        if not candidates:
            raise RuntimeError("the noir generator produced no theme")
        built = candidates[0]
    return built


def install_noir_theme(*, variant: str = "auto") -> Path:
    """Build a Niru Noir variant and copy it into REAPER's ColorThemes folder."""
    built = build_noir_theme(variant=variant)
    COLOR_THEMES_DIR.mkdir(parents=True, exist_ok=True)
    dest = COLOR_THEMES_DIR / built.name
    shutil.copy2(built, dest)
    return dest


def reaper_running() -> bool:
    """Whether REAPER is running, in which case it owns reaper.ini."""
    for name in ("reaper", "REAPER"):
        if run(["pgrep", "-x", name]).returncode == 0:
            return True
    return False


def apply_theme(theme_file: Path) -> bool:
    """Point REAPER's configuration at a theme, so it is active next launch.

    Note: REAPER writes reaper.ini when it exits, so a switch made while it runs
    is lost. The caller should check reaper_running() first.
    """
    return activate_theme(theme_file)


def create_backup(*, root: Path | None = None, sections: tuple[str, ...] | list[str] | None = None,
                  note: str = "", host: str | None = None) -> Path:
    """Write a zip of the chosen settings sections into this machine's folder.

    Returns the path to the archive. A manifest.json goes in first so a restore
    knows what the archive holds and when it was taken.
    """
    import zipfile

    root = root or config_root()
    if not root.exists():
        raise RuntimeError(f"No REAPER configuration at {root}")
    sections = tuple(sections or BACKUP_DEFAULT_SECTIONS)

    target_dir = backup_dir(host)
    target_dir.mkdir(parents=True, exist_ok=True)

    stamp = time.strftime("%Y-%m-%d")
    target = _unique_path(target_dir / f"reaper-settings-{stamp}.zip")

    wanted = collect_backup_paths(root, sections)
    manifest = {
        "tool": "reaper-suite",
        "kind": "settings",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "host": os.uname().nodename,
        "distro": detect_distro().id,
        "reaper_version": installed_reaper_tarball() or installed_reaper_package(detect_distro()) or "",
        "resource_dir": str(root),
        "sections": list(sections),
        "note": note,
        "entries": [str(p.relative_to(root)) for p in wanted],
    }

    tmp = target.with_name(target.name + ".part")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        for path in wanted:
            _zip_add(zf, path, root)
    tmp.replace(target)

    _prune_backups(target_dir)
    return target


def create_theme_backup(*, root: Path | None = None, host: str | None = None) -> Path | None:
    """Write a zip of just the theme REAPER is currently using.

    Returns the archive path, or None when no active theme can be found.
    """
    import zipfile

    root = root or config_root()
    found = active_theme()
    if not found:
        return None
    theme_name, theme_file = found

    target_dir = backup_dir(host)
    target_dir.mkdir(parents=True, exist_ok=True)

    safe = re.sub(r"[^A-Za-z0-9._-]", "_", theme_name).strip("._-") or "theme"
    stamp = time.strftime("%Y-%m-%d")
    target = _unique_path(target_dir / f"theme-{safe}-{stamp}.zip")

    manifest = {
        "tool": "reaper-suite",
        "kind": "theme",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "host": os.uname().nodename,
        "theme": theme_name,
        "source": str(theme_file),
    }

    tmp = target.with_name(target.name + ".part")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        zf.write(theme_file, arcname=theme_file.name)
        # A theme may also carry unpacked side-car files under ColorThemes/<name>/.
        side = theme_file.parent / theme_file.stem
        if side.is_dir():
            for item in side.rglob("*"):
                if item.is_file():
                    zf.write(item, arcname=str(item.relative_to(theme_file.parent)))
    tmp.replace(target)

    _prune_backups(target_dir)
    return target


def _zip_add(zf, path: Path, root: Path) -> None:
    """Add a file or a whole directory tree to a zip, preserving structure."""
    if path.is_dir():
        for item in sorted(path.rglob("*")):
            if item.is_file():
                try:
                    zf.write(item, arcname=str(item.relative_to(root)))
                except OSError:
                    continue
    else:
        try:
            zf.write(path, arcname=str(path.relative_to(root)))
        except OSError:
            pass


def _unique_path(path: Path) -> Path:
    """Append -2, -3 ... before the extension until the name is free."""
    if not path.exists():
        return path
    n = 2
    while True:
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def collect_backup_paths(root: Path, sections: tuple[str, ...] | list[str]) -> list[Path]:
    """Return the files and directories a backup of these sections should include."""
    wanted: list[Path] = []
    for name in sections:
        spec = BACKUP_SECTIONS.get(name)
        if not spec:
            continue
        for rel in spec["files"] + spec["dirs"]:
            if any(rel == ex or rel.startswith(ex + "/") for ex in BACKUP_EXCLUDE_ALWAYS):
                continue
            p = root / rel
            if p.exists():
                wanted.append(p)
    return wanted


def _read_zip_manifest(archive: Path) -> dict | None:
    import zipfile
    try:
        with zipfile.ZipFile(archive) as zf:
            if "manifest.json" not in zf.namelist():
                return None
            return json.loads(zf.read("manifest.json"))
    except (OSError, zipfile.BadZipFile, ValueError):
        return None


def list_backups(*, host: str | None = None) -> list[dict]:
    """Every backup we can see, newest first, each tagged with its kind and host."""
    found: list[dict] = []

    # Look in this machine's folder, then in any sibling host folders, so a
    # restore can pull another machine's setup on purpose.
    base = backup_base_dir()
    dirs: list[Path] = [backup_dir(host)] if host else _backup_dir_candidates()
    if base.exists() and host is None:
        for child in sorted(base.iterdir()):
            if child.is_dir() and child not in dirs:
                dirs.append(child)

    seen: set[Path] = set()
    for d in dirs:
        if not d.exists():
            continue
        # Only our own archives: the folder may hold backups from other tools.
        candidates = sorted(list(d.glob("reaper-settings-*.zip"))
                            + list(d.glob("theme-*.zip")), reverse=True)
        for path in candidates:
            if path in seen:
                continue
            seen.add(path)
            entry = {"path": path, "created": "", "kind": "", "sections": [],
                     "note": "", "host": "", "theme": "", "reaper_version": ""}
            manifest = _read_zip_manifest(path)
            if manifest:
                entry.update({k: manifest.get(k, entry[k]) for k in entry if k != "path"})
            if not entry["created"]:
                entry["created"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                                 time.localtime(path.stat().st_mtime))
            if not entry["kind"]:
                entry["kind"] = "theme" if path.name.startswith("theme-") else "settings"
            if not entry["host"]:
                entry["host"] = d.name
            entry["size"] = path.stat().st_size
            found.append(entry)

    found.sort(key=lambda e: e.get("created") or "", reverse=True)
    return found


def restore_backup(archive: Path, *, sections: tuple[str, ...] | list[str] | None = None,
                   root: Path | None = None) -> tuple[list[str], Path | None]:
    """Restore a settings or theme zip over the current configuration.

    Takes a safety backup of the current settings first, then extracts. Returns
    (restored_relative_paths, safety_backup_path).
    """
    import zipfile

    root = root or config_root()
    root.mkdir(parents=True, exist_ok=True)

    manifest = _read_zip_manifest(archive) or {}
    kind = manifest.get("kind", "")

    # Safety net: snapshot the settings as they are now.
    safety: Path | None = None
    if any(root.iterdir()):
        try:
            safety = create_backup(root=root, note="automatic pre-restore snapshot")
        except RuntimeError:
            safety = None

    restored: list[str] = []
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            if name == "manifest.json" or name.endswith("/"):
                continue
            # A theme archive drops its file into ColorThemes; a settings archive
            # restores to the same relative path it came from.
            if kind == "theme":
                target = root / "ColorThemes" / Path(name).name
            elif sections:
                if not _member_in_sections(name, sections):
                    continue
                target = root / name
            else:
                target = root / name
            # Guard against path traversal.
            resolved = target.resolve()
            if not str(resolved).startswith(str(root.resolve()) + os.sep) \
                    and resolved != root.resolve():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            restored.append(str(target.relative_to(root)))

    return sorted(set(restored)), safety


def activate_theme(theme_file: Path) -> bool:
    """Point REAPER's configuration at a restored theme file."""
    ini = config_root() / "reaper.ini"
    if not ini.exists() or not theme_file.exists():
        return False
    text = ini.read_text(errors="replace")
    if re.search(r"^lastthemefn5=.*$", text, re.MULTILINE):
        text = re.sub(r"^lastthemefn5=.*$", f"lastthemefn5={theme_file}", text, flags=re.MULTILINE)
    else:
        text += f"\nlastthemefn5={theme_file}\n"
    try:
        ini.write_text(text)
        return True
    except OSError:
        return False


def _member_in_sections(name: str, sections: tuple[str, ...] | list[str]) -> bool:
    for sect in sections:
        spec = BACKUP_SECTIONS.get(sect)
        if not spec:
            continue
        for rel in spec["files"] + spec["dirs"]:
            if name == rel or name.startswith(rel + "/"):
                return True
    return False


def _prune_backups(directory: Path) -> None:
    """Keep only the newest BACKUP_KEEP of each kind in this folder."""
    for prefix in ("reaper-settings-", "theme-"):
        archives = sorted(directory.glob(f"{prefix}*.zip"), reverse=True)
        for old in archives[BACKUP_KEEP:]:
            try:
                old.unlink()
            except OSError:
                pass


def backup_is_due() -> bool:
    """True when no backup has been taken yet today."""
    today = time.strftime("%Y-%m-%d")
    return load_state().get("last_backup", "")[:10] != today


def mark_backed_up() -> None:
    state = load_state()
    state["last_backup"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save_state(state)


# --------------------------------------------------------------------------
# Plugin catalog
# --------------------------------------------------------------------------
#
# Each entry says where the plugin comes from. The installer prefers a distro
# package and falls back to an official upstream release when there is one.
# "packages" maps a distro id to a package name; "" means "not packaged there".
# "release" describes an upstream asset when a distro has no package.

@dataclass
class Plugin:
    key: str
    name: str
    summary: str
    category: str
    packages: dict = field(default_factory=dict)   # distro id -> package name
    release_repo: str = ""                          # e.g. "surge-synthesizer/releases-xt"
    release_asset: str = ""                         # e.g. "surge-xt-linux-x86_64-{ver}.tar.gz"
    release_kind: str = "tar"                       # "tar" or "deb"
    aur: str = ""                                   # AUR package where relevant
    needs_7z: bool = False                          # release is a .7z archive


PLUGIN_CATALOG: dict[str, Plugin] = {
    "surge-xt": Plugin(
        key="surge-xt",
        name="Surge XT",
        summary="Hybrid synth, the flagship free synth on Linux",
        category="Instrument",
        packages={"arch": "surge-xt", "debian": "", "void": ""},
        release_repo="surge-synthesizer/releases-xt",
        release_asset="surge-xt-linux-x86_64-{ver}.tar.gz",
    ),
    "vital": Plugin(
        key="vital",
        name="Vital",
        summary="Spectral warping wavetable synth (manual download from vital.audio)",
        category="Instrument",
        packages={"arch": "", "debian": "", "void": ""},
    ),
    "cardinal": Plugin(
        key="cardinal",
        name="Cardinal",
        summary="Modular synth and effects rack (VCV-style)",
        category="Instrument",
        packages={"arch": "cardinal", "debian": "", "void": ""},
        release_repo="DISTRHO/Cardinal",
        release_asset="Cardinal-linux-x86_64-{ver}.tar.gz",
    ),
    "dexed": Plugin(
        key="dexed",
        name="Dexed",
        summary="Six-operator FM synth, a close DX7 emulation",
        category="Instrument",
        packages={"arch": "dexed", "debian": "dexed", "void": ""},
        release_repo="asb2m10/dexed",
        release_asset="Dexed-{ver}-lnx.zip",
    ),
    "helm": Plugin(
        key="helm",
        name="Helm",
        summary="Polyphonic synth with a clear, hands-on interface",
        category="Instrument",
        packages={"arch": "helm", "debian": "helm", "void": ""},
    ),
    "lsp": Plugin(
        key="lsp",
        name="LSP Plugins",
        summary="Large studio set: EQ, compressor, limiter, reverb and more",
        category="Effects",
        packages={"arch": "lsp-plugins", "debian": "lsp-plugins", "void": ""},
        release_repo="lsp-plugins/lsp-plugins",
        release_asset="lsp-plugins-{ver}-Linux-x86_64.7z",
        needs_7z=True,
    ),
    "calf": Plugin(
        key="calf",
        name="Calf Studio Gear",
        summary="Classic effect suite: vintage EQs, compressors, modulation",
        category="Effects",
        packages={"arch": "calf", "debian": "", "void": ""},
    ),
    "zam": Plugin(
        key="zam",
        name="ZamPlugins",
        summary="Guitar and bass amp simulators, cabinet loading",
        category="Effects",
        packages={"arch": "zam-plugins", "debian": "zam-plugins", "void": ""},
    ),
    "x42": Plugin(
        key="x42",
        name="x42 Plugins",
        summary="Drum machines (DrumGizmo), meters and utility effects",
        category="Effects",
        packages={"arch": "x42-plugins", "debian": "x42-plugins", "void": ""},
    ),
    "dragonfly": Plugin(
        key="dragonfly",
        name="Dragonfly Reverb",
        summary="Reverb suite: room, hall, plate and early reflections",
        category="Effects",
        packages={"arch": "dragonfly-reverb", "debian": "dragonfly-reverb", "void": ""},
    ),
}

# Order shown in menus and used by "all".
PLUGIN_ORDER = ("surge-xt", "cardinal", "dexed", "helm", "lsp", "calf", "zam", "x42", "dragonfly")

PLUGIN_INSTALLED_DIR = Path.home() / ".local" / "lib" / "vst3"
PLUGIN_INSTALLED_LV2 = Path.home() / ".local" / "lib" / "lv2"


def plugin_available(distro: Distro) -> dict[str, str]:
    """For each catalog plugin, say how it would be installed on this machine.

    Returns a mapping key -> "package" | "release" | "aur" | "" (unavailable).
    """
    methods: dict[str, str] = {}
    for key in PLUGIN_ORDER:
        p = PLUGIN_CATALOG[key]
        pkg = p.packages.get(distro.id, "")
        if pkg and package_available(distro, pkg):
            methods[key] = "package"
            continue
        if distro.uses_pacman and p.aur and aur_available(p.aur):
            methods[key] = "aur"
            continue
        if p.release_repo:
            if p.needs_7z and not (have("7z") or have("7za") or have("7zr")):
                methods[key] = ""
                continue
            methods[key] = "release"
            continue
        methods[key] = ""
    return methods


def plugin_installed(distro: Distro, key: str) -> bool:
    p = PLUGIN_CATALOG.get(key)
    if not p:
        return False
    pkg = p.packages.get(distro.id, "")
    if pkg and package_installed(distro, pkg):
        return True
    # A tarball install drops a marker.
    return (STATE_DIR / f"plugin-{key}.txt").exists()


def installed_plugins(distro: Distro) -> list[str]:
    return [k for k in PLUGIN_ORDER if plugin_installed(distro, k)]


def latest_plugin_release(plugin: Plugin) -> tuple[str, str] | None:
    """Return (version, download_url) for a plugin's upstream release."""
    if not plugin.release_repo:
        return None

    def producer():
        try:
            data = http_get_json(f"{GITHUB_API}/repos/{plugin.release_repo}/releases/latest",
                                 headers=github_headers())
        except (NetworkError, ValueError, KeyError):
            return None
        tag = (data.get("tag_name") or "").lstrip("v")
        if not tag or tag.lower() == "nightly":
            return None
        want = plugin.release_asset.format(ver=tag) if plugin.release_asset else ""
        for asset in data.get("assets", []):
            name = asset.get("name", "")
            if want and name == want:
                return {"version": tag, "url": asset.get("browser_download_url")}
            # Fall back to any matching linux asset of a supported kind.
            if not want and "linux" in name.lower() and name.endswith((".tar.gz", ".zip", ".7z", ".deb")):
                return {"version": tag, "url": asset.get("browser_download_url")}
        return None

    data = cached(f"plugin_{plugin.key}", producer)
    if not data:
        return None
    return data["version"], data["url"]


def install_plugin_release(plugin: Plugin, version: str, url: str) -> None:
    """Install a plugin from its upstream archive into ~/.local."""
    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / Path(url).name
        download(url, blob)
        name = blob.name.lower()
        if name.endswith(".deb"):
            _install_plugin_deb(blob)
        elif name.endswith(".zip"):
            _install_plugin_zip(blob, Path(tmp) / "x")
        elif name.endswith(".7z"):
            _install_plugin_7z(blob, Path(tmp) / "x")
        else:
            extract = Path(tmp) / "x"
            extract.mkdir()
            with _open_tar(blob) as tar:
                _safe_extract(tar, extract)
            _install_plugin_tree(extract)

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / f"plugin-{plugin.key}.txt").write_text(version)


def _install_plugin_zip(blob: Path, dest: Path) -> None:
    import zipfile
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(blob) as zf:
        zf.extractall(dest)
    _install_plugin_tree(dest)


def _install_plugin_7z(blob: Path, dest: Path) -> None:
    """Extract a .7z with the 7z binary, since Python cannot read 7-Zip."""
    seven = have("7z") or have("7za") or have("7zr")
    if not seven:
        raise RuntimeError("this plugin ships as .7z; install the '7zip' package or use your distro package")
    dest.mkdir(parents=True, exist_ok=True)
    proc = run([seven, "x", "-y", f"-o{dest}", str(blob)])
    if proc.returncode != 0:
        raise RuntimeError(f"7z failed: {proc.stderr.strip()}")
    _install_plugin_tree(dest)


def _install_plugin_tree(root: Path) -> None:
    """Copy VST3/LV2/CLAP payloads from an extracted archive into ~/.local."""
    targets = {
        ".vst3": Path.home() / ".local" / "lib" / "vst3",
        ".lv2": Path.home() / ".local" / "lib" / "lv2",
        ".clap": Path.home() / ".local" / "lib" / "clap",
    }
    for item in root.rglob("*"):
        if item.suffix in targets:
            dest_dir = targets[item.suffix]
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / item.name
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True) if dest.is_dir() else dest.unlink()
            if item.is_dir():
                shutil.copytree(item, dest, symlinks=True)
            else:
                shutil.copy2(item, dest)


def _install_plugin_deb(deb: Path) -> None:
    """Extract a .deb into ~/.local without dpkg, for user-scope installs."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if run(["ar", "x", str(deb)], capture=False).returncode != 0:
            raise RuntimeError("ar is needed to unpack a .deb")
        members = [p for p in root.iterdir() if p.name.startswith("data.tar")]
        if not members:
            raise RuntimeError("No data.tar in the .deb")
        with _open_tar(members[0]) as tar:
            _safe_extract(tar, root / "data")
        _install_plugin_tree(root / "data")


def windows_vst_status() -> dict:
    """Report what Windows-VST support is present on this machine."""
    wine = have("wine") or have("wine64")
    yabridge_bin = _yabridge_bin_dir()
    yabridgectl = _yabridgectl_path()
    return {
        "wine": wine or "",
        "yabridge": str(yabridge_bin) if yabridge_bin else "",
        "yabridgectl": str(yabridgectl) if yabridgectl else "",
        "synced": bool(_windows_plugin_dirs()),
    }


# --------------------------------------------------------------------------
# yabridge (Windows VST/VST3/CLAP support)
# --------------------------------------------------------------------------

YABRIDGE_GITHUB = "robbert-vdh/yabridge"
YABRIDGE_SHARE = Path.home() / ".local" / "share" / "yabridge"
YABRIDGE_BIN = Path.home() / ".local" / "bin"


def _yabridge_bin_dir() -> Path | None:
    """Where the yabridge binaries live, from a package or from our tarball."""
    for cand in (YABRIDGE_SHARE, Path("/usr/lib/yabridge")):
        if (cand / "yabridge-host.exe").exists():
            return cand
    return None


def _yabridgectl_path() -> Path | None:
    p = have("yabridgectl")
    return Path(p) if p else None


def latest_yabridge() -> tuple[str, str] | None:
    def producer():
        try:
            data = http_get_json(f"{GITHUB_API}/repos/{YABRIDGE_GITHUB}/releases/latest",
                                 headers=github_headers())
        except (NetworkError, ValueError, KeyError):
            return None
        tag = data.get("tag_name") or ""
        if not tag:
            return None
        for asset in data.get("assets", []):
            if asset.get("name", "").endswith(".tar.gz"):
                return {"version": tag, "url": asset.get("browser_download_url")}
        return None

    data = cached("yabridge_latest", producer)
    if not data:
        return None
    return data["version"], data["url"]


def install_yabridge_release(version: str, url: str) -> Path:
    """Install the prebuilt yabridge tarball into ~/.local/share/yabridge.

    The tarball ships yabridge, yabridgectl, the Wine host programs and the
    plugin libraries, all prebuilt — nothing is compiled here.
    """
    with tempfile.TemporaryDirectory() as tmp:
        blob = Path(tmp) / "yabridge.tar.gz"
        download(url, blob)
        extract = Path(tmp) / "x"
        extract.mkdir()
        with _open_tar(blob) as tar:
            _safe_extract(tar, extract)

        src = extract / "yabridge"
        if not src.exists():
            candidates = [p for p in extract.iterdir() if p.is_dir()]
            src = candidates[0] if candidates else extract

        if YABRIDGE_SHARE.exists():
            shutil.rmtree(YABRIDGE_SHARE)
        shutil.copytree(src, YABRIDGE_SHARE)

    # Put yabridgectl on PATH and make sure it finds the binaries next to it.
    YABRIDGE_BIN.mkdir(parents=True, exist_ok=True)
    ctl = YABRIDGE_SHARE / "yabridgectl"
    link = YABRIDGE_BIN / "yabridgectl"
    if ctl.exists():
        try:
            if link.is_symlink() or link.exists():
                link.unlink()
            link.symlink_to(ctl)
        except OSError:
            pass

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "yabridge-version.txt").write_text(version)
    return YABRIDGE_SHARE


def installed_yabridge_version(distro: Distro | None = None) -> str | None:
    if distro is not None and distro.uses_pacman and package_installed(distro, "yabridge"):
        return package_version(distro, "yabridge")
    marker = STATE_DIR / "yabridge-version.txt"
    if marker.exists() and _yabridge_bin_dir():
        return _clean_version(marker.read_text(errors="replace"))
    if _yabridge_bin_dir():
        return "installed"
    return None


def _wine_prefix() -> Path:
    return Path(os.environ.get("WINEPREFIX") or (Path.home() / ".wine"))


def windows_plugin_dirs() -> list[Path]:
    """The Windows plugin folders under the Wine prefix, if they exist."""
    return _windows_plugin_dirs()


def _windows_plugin_dirs() -> list[Path]:
    prefix = _wine_prefix()
    drive_c = prefix / "drive_c"
    candidates = [
        drive_c / "Program Files" / "Common Files" / "VST3",
        drive_c / "Program Files" / "Common Files" / "VST2",
        drive_c / "Program Files" / "Steinberg" / "VSTPlugins",
        drive_c / "Program Files (x86)" / "Steinberg" / "VSTPlugins",
        drive_c / "Program Files" / "VstPlugins",
    ]
    return [c for c in candidates if c.is_dir()]


def yabridgectl_configure(*, verbose: bool = True) -> bool:
    """Teach yabridgectl about the Wine plugin folders, then sync.

    Any Windows plugin directories that exist are added, REAPER's own user VST
    folder is added too, and `yabridgectl sync` writes the bridged .so files
    REAPER then picks up.
    """
    ctl = _yabridgectl_path()
    if not ctl:
        return False

    dirs = _windows_plugin_dirs()
    # Also bridge anything the user dropped into REAPER's own VST folder.
    reaper_vst = resource_dir() / "VST"
    if reaper_vst.is_dir():
        dirs.append(reaper_vst)

    for d in dirs:
        run([str(ctl), "add", str(d)])
    if verbose:
        pass
    proc = run([str(ctl), "sync"])
    return proc.returncode == 0


def install_wine(distro: Distro, *, staging: bool = False, noninteractive: bool = False) -> bool:
    """Install Wine through the package manager where possible."""
    packages: list[str] = []
    if distro.uses_pacman:
        packages = ["wine-staging" if staging else "wine"]
    elif distro.uses_apt:
        packages = ["wine64", "wine32:i386"] if not staging else ["wine64"]
    elif distro.uses_xbps:
        packages = ["wine"]
    else:
        return False
    if not package_available(distro, packages[0]):
        return False
    return install_packages(distro, packages, noninteractive=noninteractive)
