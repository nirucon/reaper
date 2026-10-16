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
# a local state directory as the fallback when there is no sync folder.
BACKUP_SUBDIR = "Backup"
BACKUP_LOCAL_DIR = STATE_DIR / "backups"
BACKUP_KEEP = 10  # keep the newest N backups, prune the rest

# What a backup covers, grouped in named sections the user can choose between.
# The split is by how costly each part is to recreate versus how personal it is.
BACKUP_SECTIONS: dict[str, dict] = {
    "settings": {
        "label": "Inställningar",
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
    "themes": {
        "label": "Teman",
        "files": [],
        "dirs": ["ColorThemes"],
    },
    "scripts": {
        "label": "Scripts (ReaScript mm.)",
        "files": [],
        "dirs": ["Scripts"],
    },
    "custom": {
        "label": "Egna resurser (ikoner, JSFX-presets)",
        "files": [],
        "dirs": ["Data/track_icons", "Data/ix_keymaps", "Data/ix_sequences",
                 "Data/ix_scales", "Data/amp_models", "Data/joystick_midi",
                 "Data/seqbaby_data"],
    },
}

# Default selection: everything personal, but not what is rebuilt for us.
BACKUP_DEFAULT_SECTIONS = ("settings", "themes", "scripts", "custom")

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
    if exe:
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
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=REAPER\n"
        "GenericName=Digital Audio Workstation\n"
        "Comment=Audio production without limits\n"
        f"Exec={reaper_bin} %f\n"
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
    """Symlink the tarball binary into ~/.local/bin so `reaper` is on PATH."""
    prefix = prefix or DEFAULT_PREFIX
    binary = prefix / "reaper"
    if not binary.exists():
        return None
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    link = bin_dir / "reaper"
    try:
        if link.is_symlink() or link.exists():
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
    limits = ""
    try:
        limits = Path("/etc/security/limits.conf").read_text(errors="replace")
    except OSError:
        pass
    for d in sorted(Path("/etc/security/limits.d").glob("*.conf")) if Path("/etc/security/limits.d").exists() else []:
        try:
            limits += d.read_text(errors="replace")
        except OSError:
            pass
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


def backup_dir() -> Path:
    """Where backups live: ~/Nextcloud/Backup when Nextcloud exists, else local."""
    cloud = Path.home() / "Nextcloud"
    if cloud.exists():
        target = cloud / BACKUP_SUBDIR
    else:
        target = BACKUP_LOCAL_DIR
    return target


def backup_filename(when: float | None = None, compressor: str = "zst") -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(when or time.time()))
    ext = "tar.zst" if compressor == "zst" else "tar.gz"
    return f"reaper-config-{stamp}.{ext}"


def unique_backup_path(directory: Path, *, compressor: str = "zst") -> Path:
    """A backup filename that does not collide with an existing archive."""
    base = backup_filename(compressor=compressor)  # reaper-config-<stamp>.tar.zst
    target = directory / base
    if not target.exists():
        return target
    # Split into reaper-config-<stamp> and .tar.zst
    stem = base[:-len(".tar.zst" if base.endswith(".tar.zst") else ".tar.gz")]
    ext = base[len(stem):]
    n = 2
    while True:
        candidate = directory / f"{stem}-{n}{ext}"
        if not candidate.exists():
            return candidate
        n += 1


def _has_zstd() -> bool:
    return have("zstd") is not None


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


def create_backup(root: Path | None = None, *, sections: tuple[str, ...] | list[str] | None = None,
                  note: str = "", compressor: str | None = None) -> Path:
    """Write a compressed archive of the chosen config sections.

    Returns the path to the archive. A small manifest.json goes in first so a
    restore knows what the archive holds and when it was taken.
    """
    root = root or config_root()
    if not root.exists():
        raise RuntimeError(f"No REAPER configuration at {root}")
    sections = tuple(sections or BACKUP_DEFAULT_SECTIONS)

    if compressor is None:
        compressor = "zst" if _has_zstd() else "gz"

    target_dir = backup_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = unique_backup_path(target_dir, compressor=compressor)

    wanted = collect_backup_paths(root, sections)
    manifest = {
        "tool": "reaper-suite",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "host": os.uname().nodename,
        "distro": detect_distro().id,
        "reaper_version": installed_reaper_tarball() or installed_reaper_package(detect_distro()) or "",
        "resource_dir": str(root),
        "sections": list(sections),
        "note": note,
        "entries": [str(p.relative_to(root)) for p in wanted],
    }

    tmp = target.with_suffix(target.suffix + ".part")
    mode = "w:zst" if compressor == "zst" else "w:gz"
    # tarfile gained zstd support only in 3.14; fall back to the zstd binary.
    supports_zstd = sys.version_info >= (3, 14)
    if compressor == "zst" and not supports_zstd:
        return _create_backup_with_cli(root, target, wanted, manifest)

    with tarfile.open(tmp, mode) as tar:
        _add_manifest(tar, manifest)
        for p in wanted:
            tar.add(p, arcname=str(p.relative_to(root)), recursive=True)
    tmp.replace(target)

    _prune_backups(target_dir)
    return target


def _create_backup_with_cli(root: Path, target: Path, wanted: list[Path],
                            manifest: dict) -> Path:
    """Use the external zstd binary, for Pythons without tarfile zstd support."""
    tmp_manifest = root / ".reaper-suite-manifest.json"
    try:
        tmp_manifest.write_text(json.dumps(manifest, indent=2))
        args = ["tar", "--zstd", "-cf", str(target)] + \
               ["-C", str(root), tmp_manifest.name] + \
               [str(p.relative_to(root)) for p in wanted]
        proc = run(args)
        if proc.returncode != 0:
            raise RuntimeError(f"tar failed: {proc.stderr.strip()}")
    finally:
        tmp_manifest.unlink(missing_ok=True)
    _prune_backups(target.parent)
    return target


def _add_manifest(tar: tarfile.TarFile, manifest: dict) -> None:
    import io
    data = json.dumps(manifest, indent=2).encode()
    info = tarfile.TarInfo(name=".reaper-suite-manifest.json")
    info.size = len(data)
    info.mtime = int(time.time())
    tar.addfile(info, io.BytesIO(data))


def list_backups() -> list[dict]:
    """Every backup archive we can see, newest first, with its manifest."""
    found: list[dict] = []
    dirs = [backup_dir()]
    if BACKUP_LOCAL_DIR != backup_dir():
        dirs.append(BACKUP_LOCAL_DIR)
    seen = set()
    for d in dirs:
        if not d.exists():
            continue
        for path in sorted(d.glob("reaper-config-*.tar.*"), reverse=True):
            if path in seen:
                continue
            seen.add(path)
            entry = {"path": path, "created": "", "sections": [], "note": "",
                     "reaper_version": "", "host": ""}
            manifest = read_backup_manifest(path)
            if manifest:
                entry.update({k: manifest.get(k, entry.get(k)) for k in entry if k != "path"})
            else:
                entry["created"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                                 time.localtime(path.stat().st_mtime))
            entry["size"] = path.stat().st_size
            found.append(entry)
    found.sort(key=lambda e: e.get("created") or "", reverse=True)
    return found


def read_backup_manifest(path: Path) -> dict | None:
    """Read just the manifest from an archive, without extracting everything."""
    try:
        with _open_backup(path) as tar:
            member = tar.next()
            while member is not None and member.name != ".reaper-suite-manifest.json":
                member = tar.next()
            if member is None:
                return None
            return json.loads(tar.extractfile(member).read())
    except (OSError, tarfile.TarError, ValueError, RuntimeError):
        return None


@contextlib.contextmanager
def _open_backup(path: Path):
    """Open a backup archive transparently (.tar.zst or .tar.gz).

    tarfile reads zstd only from Python 3.14; before that the zstd binary
    decompresses into a temporary tar that we read and then remove.
    """
    if str(path).endswith(".zst") and sys.version_info < (3, 14):
        if not have("zstd"):
            raise RuntimeError(
                "This backup is zstd-compressed and needs either Python 3.14+ "
                "or the zstd program to open.")
        fd, tmp_name = tempfile.mkstemp(suffix=".tar", dir=str(CACHE_DIR / "tmp")
                                        if (CACHE_DIR / "tmp").exists() else None)
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            with open(tmp, "wb") as fh:
                proc = subprocess.run(["zstd", "-dc", str(path)], stdout=fh)
            if proc.returncode != 0:
                raise RuntimeError("zstd could not decompress the backup")
            with tarfile.open(tmp, "r:") as tar:
                yield tar
        finally:
            tmp.unlink(missing_ok=True)
        return

    mode = "r:zst" if str(path).endswith(".zst") else "r:gz"
    with tarfile.open(path, mode) as tar:
        yield tar


def restore_backup(archive: Path, *, sections: tuple[str, ...] | list[str] | None = None,
                   root: Path | None = None) -> tuple[list[str], Path | None]:
    """Restore a backup over the current config.

    Takes a safety backup of the current config first, then extracts the chosen
    sections. Returns (restored_relative_paths, safety_backup_path).
    """
    root = root or config_root()
    root.mkdir(parents=True, exist_ok=True)

    manifest = read_backup_manifest(archive) or {}
    want = tuple(sections or manifest.get("sections") or BACKUP_DEFAULT_SECTIONS)

    # Safety net: snapshot what is there now, whatever it is.
    safety: Path | None = None
    if any(root.iterdir()) if root.exists() else False:
        try:
            safety = create_backup(root, sections=BACKUP_DEFAULT_SECTIONS,
                                   note="automatic pre-restore snapshot")
        except RuntimeError:
            safety = None

    restored: list[str] = []
    with _open_backup(archive) as tar:
        for member in tar.getmembers():
            if member.name == ".reaper-suite-manifest.json":
                continue
            top = member.name.split("/", 1)[0]
            # Match a member to a section by its relative path.
            if not _member_in_sections(member.name, want):
                continue
            # Guard against path traversal.
            target = (root / member.name).resolve()
            if not str(target).startswith(str(root.resolve()) + os.sep) and target != root.resolve():
                continue
            tar.extract(member, root)
            restored.append(top)

    return sorted(set(restored)), safety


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
    """Keep only the newest BACKUP_KEEP archives."""
    archives = sorted(directory.glob("reaper-config-*.tar.*"), reverse=True)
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
