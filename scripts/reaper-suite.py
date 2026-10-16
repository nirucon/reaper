#!/usr/bin/env python3
"""reaper-suite: install and keep REAPER, SWS and ReaPack up to date.

Works the same way on Arch/Omarchy (pacman), Debian/Ubuntu (apt) and Void Linux
(xbps), and falls back to the official upstream tarballs wherever a distro does
not provide a package.

Typical use:
    reaper-suite                 # menu
    reaper-suite --check         # only report versions, change nothing
    reaper-suite --update        # install/refresh everything
    reaper-suite --enable-autoupdate
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reaperlib as core  # noqa: E402
import reapertui as tui  # noqa: E402

VERSION = "1.0.0"

# Where the tool checks for its own updates. Point this at your fork so
# self-update only ever fetches code you control.
SELF_REPO = os.environ.get("REAPER_SUITE_REPO") or "nirucon/reaper"
SELF_BRANCH = os.environ.get("REAPER_SUITE_BRANCH") or "main"
SELF_FILES = ("scripts/reaper-suite.py", "scripts/reaperlib.py", "scripts/reapertui.py")

TOOLS = ("reaper", "sws", "reapack")


# --------------------------------------------------------------------------
# Reporting helpers
# --------------------------------------------------------------------------

def _rel(release: core.Release | None) -> str:
    return release.version if release else "?"


def gather(distro: core.Distro, prefix: Path | None = None) -> dict:
    """Work out what is installed and what is available, on this machine."""
    info: dict = {
        "distro": distro,
        "reaper": {"installed": None, "method": None, "latest": None},
        "sws": {"installed": None, "method": None, "latest": None},
        "reapack": {"installed": None, "method": None, "latest": None},
    }

    # --- REAPER ---
    pkg_ver = core.installed_reaper_package(distro)
    tar_ver = core.installed_reaper_tarball(prefix)
    if pkg_ver:
        info["reaper"]["installed"] = pkg_ver.rstrip("-1").split("-")[0]
        info["reaper"]["method"] = "package"
    elif tar_ver:
        info["reaper"]["installed"] = tar_ver
        info["reaper"]["method"] = "tarball"
    info["reaper"]["latest"] = core.latest_reaper()

    # --- SWS ---
    sws_pkg = core.installed_sws(distro, prefix)
    if sws_pkg:
        info["sws"]["installed"] = sws_pkg
        info["sws"]["method"] = "package" if core.package_installed(distro, "sws") else "tarball"
    info["sws"]["mtime"] = core.installed_sws_mtime(prefix)
    info["sws"]["latest"] = core.latest_sws()

    # --- ReaPack ---
    reapack = core.installed_reapack(distro, prefix)
    if reapack:
        info["reapack"]["installed"] = reapack
        info["reapack"]["method"] = "package" if core.package_installed(distro, "reapack") else "tarball"
    info["reapack"]["mtime"] = core.installed_reapack_mtime(prefix)
    info["reapack"]["latest"] = core.latest_reapack()

    return info


def needs_update(installed: str | None, latest: core.Release | None,
                 mtime: float = 0.0) -> bool:
    if latest is None:
        return False
    if not installed:
        return True
    if installed == "installed":
        # No version on disk. If the newest release predates the installed file,
        # the file is already current; otherwise an update is worth offering.
        if latest.published and mtime:
            return latest.published > mtime
        return False
    # Both package and upstream versions may carry revisions; compare the heads.
    a = core.reaper_version_key(installed)
    b = core.reaper_version_key(latest.version)
    return b > a


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------

def action_check(distro: core.Distro, *, json_out: bool = False,
                 prefix: Path | None = None) -> int:
    info = gather(distro, prefix)
    if json_out:
        import json
        payload = {
            "distro": distro.id,
            "omarchy": distro.is_omarchy,
            "arch": core.cpu_arch(),
            "tools": {
                t: {
                    "installed": info[t]["installed"],
                    "latest": info[t]["latest"].version if info[t]["latest"] else None,
                    "method": info[t]["method"],
                    "update": needs_update(info[t]["installed"], info[t]["latest"], info[t].get("mtime", 0.0)),
                } for t in TOOLS
            },
            "license": core.license_installed(prefix),
        }
        print(json.dumps(payload, indent=2))
        return 0

    tui.header(f"reaper-suite {VERSION}")
    tui.kv("Distribution", distro.pretty)
    tui.kv("Architecture", core.cpu_arch())
    print()
    for tool in TOOLS:
        row = info[tool]
        installed = row["installed"] or tui.C.dim("not installed")
        if row["installed"] == "installed":
            installed = tui.C.dim("installed")
        latest = _rel(row["latest"])
        state = tui.C.green("up to date") if not needs_update(row["installed"], row["latest"], row.get("mtime", 0.0)) \
            else tui.C.yellow("update available")
        if not row["installed"]:
            state = tui.C.cyan("not installed")
        tui.kv(row["latest"].name if row["latest"] else tool.capitalize(),
               f"{installed}  →  {latest}   {state}")
    print()
    lic = core.license_installed(prefix)
    tui.kv("Licence", tui.C.green("installed") if lic else tui.C.yellow("not installed"))
    if not lic:
        found = core.find_license()
        if found:
            tui.kv("", tui.C.dim(f"found a licence to use: {found}"))
        else:
            tui.kv("", tui.C.dim("no reaper-license.txt found (run --license for help)"))
    core.mark_checked()
    return 0


def action_install(distro: core.Distro, *, tools: list[str], force_tarball: bool = False,
                   prefix: Path | None = None, quiet: bool = False) -> int:
    """Install or update the selected tools. Returns 0 on success."""
    # Resolve where a tarball install belongs: an existing /opt install is
    # updated in place (with sudo); otherwise a per-user prefix is used.
    resolved_prefix, needs_root = core.resolve_prefix(prefix, distro=distro)
    if prefix is None:
        prefix = resolved_prefix
    info = gather(distro, prefix)
    rc = 0

    # Snapshot the REAPER configuration before anything is touched, once a day.
    # This is the safety net for a bad update or an unexpected reset.
    if any(needs_update(info[t]["installed"], info[t]["latest"], info[t].get("mtime", 0.0))
           or not info[t]["installed"] for t in tools):
        root = core.config_root(prefix)
        if root.exists() and core.backup_is_due():
            if not quiet:
                tui.info("Säkerhetskopierar nuvarande konfiguration…")
            action_backup(quiet=quiet, note="före uppdatering")

    # Decide, per tool, whether the package manager or a tarball is right.
    use_pkg = {}
    for tool in tools:
        if force_tarball or distro.id == "unknown":
            use_pkg[tool] = False
            continue
        # Prefer packages only when the repo actually carries the tool. On Arch
        # all three are in extra; on Debian/Void REAPER generally is not.
        use_pkg[tool] = core.package_available(distro, core.PACKAGE_NAMES[distro.id][tool])

    # Arch: one pacman transaction for everything packaged, after a db refresh.
    pkg_tools = [t for t in tools if use_pkg.get(t)]
    if pkg_tools:
        if not core.can_elevate():
            if not quiet:
                tui.warn("No sudo/doas available — cannot use the package manager.")
            use_pkg = {t: False for t in tools}
            pkg_tools = []
        else:
            if not quiet:
                tui.info(f"Refreshing package database…")
            core.refresh_package_db(distro, noninteractive=quiet)
            names = [core.PACKAGE_NAMES[distro.id][t] for t in pkg_tools]
            if not quiet:
                tui.info(f"Installing from the repo: {', '.join(names)}")
            ok = core.install_packages(distro, names, noninteractive=quiet)
            if ok:
                for t in pkg_tools:
                    core.record_install(t, "package", "package")
                    if not quiet:
                        tui.ok(f"{t.capitalize()} via package manager")
            else:
                rc = 1
                if not quiet:
                    tui.warn("Package install failed; falling back to the official tarballs.")
                use_pkg = {t: False for t in tools}

    # Tarball path for anything not covered by packages. REAPER goes first so
    # the resource directory it establishes is what SWS and ReaPack target.
    ordered = [t for t in ("reaper", "sws", "reapack") if t in tools]
    for tool in ordered:
        if use_pkg.get(tool):
            continue
        try:
            if tool == "reaper":
                rel = info["reaper"]["latest"] or core.latest_reaper()
                if not rel:
                    tui.warn("Could not determine the latest REAPER version (offline?).")
                    rc = 1
                    continue
                if not force_tarball and info["reaper"]["installed"] \
                        and not needs_update(info["reaper"]["installed"], rel):
                    if not quiet:
                        tui.dim(f"REAPER {rel.version} already installed.")
                    continue
                if not quiet:
                    tui.info(f"Installing REAPER {rel.version} from the official tarball…")
                    if needs_root:
                        tui.dim(f"  {prefix} is system-wide; sudo will be used.")
                core.install_reaper_tarball(rel, prefix=prefix)
                core.record_install("reaper", rel.version, "tarball")
                if not quiet:
                    tui.ok(f"REAPER {rel.version} → {prefix or core.DEFAULT_PREFIX}")

            elif tool == "sws":
                rel = info["sws"]["latest"] or core.latest_sws()
                if not rel:
                    tui.warn("Could not determine the latest SWS version.")
                    rc = 1
                    continue
                if info["sws"]["installed"] and not needs_update(info["sws"]["installed"], rel, info["sws"].get("mtime", 0.0)):
                    if not quiet:
                        tui.dim(f"SWS {rel.version} already installed.")
                    continue
                if not quiet:
                    tui.info(f"Installing SWS {rel.version}…")
                core.install_sws_tarball(rel, prefix=prefix)
                core.record_install("sws", rel.version, "tarball")
                if not quiet:
                    tui.ok(f"SWS {rel.version}")

            elif tool == "reapack":
                rel = info["reapack"]["latest"] or core.latest_reapack()
                if not rel:
                    tui.warn("Could not determine the latest ReaPack version.")
                    rc = 1
                    continue
                if info["reapack"]["installed"] and not needs_update(info["reapack"]["installed"], rel, info["reapack"].get("mtime", 0.0)):
                    if not quiet:
                        tui.dim(f"ReaPack {rel.version} already installed.")
                    continue
                if not quiet:
                    tui.info(f"Installing ReaPack {rel.version}…")
                core.install_reapack_tarball(rel, prefix=prefix)
                core.record_install("reapack", rel.version, "tarball")
                if not quiet:
                    tui.ok(f"ReaPack {rel.version}")
        except core.NetworkError as exc:
            tui.warn(str(exc))
            rc = 1
        except Exception as exc:  # noqa: BLE001 - report, do not crash the batch
            tui.warn(f"{tool}: {exc}")
            rc = 1

    # Desktop/icon/PATH niceties for tarball installs.
    if not use_pkg.get("reaper") and (prefix or core.DEFAULT_PREFIX).exists():
        core.ensure_path_shim(prefix)
        entry = core.write_desktop_entry(distro, prefix=prefix)
        if entry and not quiet:
            tui.ok(f"Desktop entry → {entry}")

    # Licence: copy silently when we can find one, otherwise remind.
    ensure_license(prefix=prefix, quiet=quiet)

    core.mark_checked()
    return rc


def ensure_license(*, prefix: Path | None = None, quiet: bool = False,
                   prompt: bool = True) -> bool:
    if core.license_installed(prefix):
        return True
    source = core.find_license()
    if source and core.license_looks_valid(source):
        try:
            target = core.install_license(source, prefix)
            if not quiet:
                tui.ok(f"Licence installed → {target}")
            return True
        except OSError as exc:
            if not quiet:
                tui.warn(f"Could not install the licence: {exc}")
    if not quiet:
        _license_reminder()
    return False


def _license_reminder() -> None:
    print()
    tui.warn("No REAPER licence is installed — REAPER will run in evaluation mode.")
    print("  Put your licence file at one of these locations and re-run:")
    for path in core.license_search_paths()[:3]:
        print(f"    • {path}")
    print()
    print(f"  {tui.C.dim('The file must begin with :REAPER LICENSE and end with :END.')}")


def action_license(distro: core.Distro, *, show_help: bool = False) -> int:
    target = core.license_target()
    found = core.find_license()
    tui.header("REAPER licence")
    tui.kv("Installed", tui.C.green(str(target)) if core.license_installed() else tui.C.yellow("no"))
    tui.kv("Found", str(found) if found else tui.C.yellow("none"))
    print()
    if found and core.license_looks_valid(found) and not core.license_installed():
        if tui.confirm("Install this licence now?"):
            core.install_license(found)
            tui.ok(f"Installed → {target}")
    elif not found:
        _license_reminder()
    return 0


# --------------------------------------------------------------------------
# Backup and restore
# --------------------------------------------------------------------------

def _human_size(n: int) -> str:
    for unit in ("B", "K", "M", "G"):
        if n < 1024:
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}T"


def action_backup(*, sections: tuple[str, ...] | None = None, quiet: bool = False,
                  note: str = "") -> Path | None:
    """Create a backup of the REAPER configuration."""
    try:
        dest = core.create_backup(sections=sections, note=note)
    except core.NetworkError as exc:  # pragma: no cover - defensive
        tui.warn(str(exc))
        return None
    except Exception as exc:  # noqa: BLE001
        tui.warn(f"Backup failed: {exc}")
        return None
    core.mark_backed_up()
    if not quiet:
        tui.ok(f"Backup → {dest}  ({_human_size(dest.stat().st_size)})")
    return dest


def action_restore(*, interactive: bool = True) -> int:
    backups = core.list_backups()
    tui.header("Återställ REAPER-inställningar")
    if not backups:
        tui.warn("Inga backuper hittades.")
        tui.dim(f"Letaplats: {core.backup_dir()}")
        return 1

    labels = []
    for b in backups[:20]:
        created = b.get("created") or "?"
        ver = b.get("reaper_version") or "?"
        secs = ",".join(b.get("sections") or [])
        size = _human_size(b.get("size", 0))
        labels.append(f"{created}  REAPER {ver}  [{secs}]  {size}")
    for line in labels:
        print(f"  • {line}")
    print()

    if not interactive:
        return 0
    choice = tui.select_one(labels + ["Avbryt"])
    if choice is None or choice == len(labels):
        tui.info("Avbrutet.")
        return 0
    chosen = backups[choice]

    # Let the user pick which sections to restore.
    available = chosen.get("sections") or list(core.BACKUP_DEFAULT_SECTIONS)
    picked = tui.checklist(available, preselected=available)
    if not picked:
        tui.info("Inga sektioner valda — avbrutet.")
        return 0

    print()
    tui.warn(f"Detta skriver över nuvarande {', '.join(picked)} i {core.config_root()}.")
    tui.dim("En säkerhetskopia av nuvarande konfiguration tas först.")
    if not tui.confirm("Fortsätt med återställningen?"):
        tui.info("Avbrutet.")
        return 0

    try:
        restored, safety = core.restore_backup(chosen["path"], sections=tuple(picked))
    except Exception as exc:  # noqa: BLE001
        tui.warn(f"Återställning misslyckades: {exc}")
        return 1

    tui.ok(f"Återställde: {', '.join(restored)}")
    if safety:
        tui.dim(f"Säkerhetskopia av tidigare läge: {safety}")
    tui.dim("Starta om REAPER för att ändringarna ska slå igenom.")
    return 0


def action_list_backups() -> int:
    backups = core.list_backups()
    tui.header("REAPER-backuper")
    tui.kv("Plats", str(core.backup_dir()))
    print()
    if not backups:
        tui.dim("Inga backuper ännu. Kör --backup för att skapa en.")
        return 0
    for b in backups:
        created = b.get("created") or "?"
        ver = b.get("reaper_version") or "?"
        secs = ",".join(b.get("sections") or [])
        size = _human_size(b.get("size", 0))
        note = f"  — {b['note']}" if b.get("note") else ""
        print(f"  • {created}  REAPER {ver}  [{secs}]  {size}{note}")
        print(f"    {tui.C.dim(str(b['path']))}")
    return 0


def action_restore_cli(archive_arg: str, sections_arg: str | None) -> int:
    """Restore from the command line: a path, or 'latest'."""
    if archive_arg == "latest":
        backups = core.list_backups()
        if not backups:
            tui.warn("Inga backuper hittades.")
            return 1
        archive = backups[0]["path"]
    else:
        archive = Path(archive_arg).expanduser()
    if not archive.exists():
        tui.warn(f"Hittar ingen backup: {archive}")
        return 1

    sections = None
    if sections_arg:
        sections = tuple(s.strip() for s in sections_arg.split(",") if s.strip())
    try:
        restored, safety = core.restore_backup(archive, sections=sections)
    except Exception as exc:  # noqa: BLE001
        tui.warn(f"Återställning misslyckades: {exc}")
        return 1
    tui.ok(f"Återställde från {archive.name}: {', '.join(restored)}")
    if safety:
        tui.dim(f"Säkerhetskopia av tidigare läge: {safety}")
    return 0


# --------------------------------------------------------------------------
# Plugins and Windows VST support
# --------------------------------------------------------------------------

def action_plugins(distro: core.Distro, *, keys: list[str] | None = None,
                   quiet: bool = False) -> int:
    """Install or update plugins from the catalog."""
    methods = core.plugin_available(distro)
    if not keys:
        keys = [k for k in core.PLUGIN_ORDER]
    rc = 0

    # Package-managed plugins go through one transaction per package manager.
    pkg_keys = [k for k in keys if methods.get(k) == "package"]
    if pkg_keys:
        names = [core.PLUGIN_CATALOG[k].packages[distro.id] for k in pkg_keys]
        if not core.can_elevate():
            tui.warn("No sudo/doas available — cannot install these from packages.")
        else:
            to_install = [n for k, n in zip(pkg_keys, names) if not core.package_installed(distro, n)]
            if to_install:
                if not quiet:
                    tui.info(f"Installerar: {', '.join(to_install)}")
                if core.install_packages(distro, to_install, noninteractive=quiet):
                    for k, n in zip(pkg_keys, names):
                        if core.package_installed(distro, n) and not quiet:
                            tui.ok(f"{core.PLUGIN_CATALOG[k].name}")
                else:
                    tui.warn("Paketinstallationen misslyckades.")
                    rc = 1
            elif not quiet:
                for k in pkg_keys:
                    tui.dim(f"{core.PLUGIN_CATALOG[k].name} redan installerad.")

    # AUR, where a helper exists.
    aur_keys = [k for k in keys if methods.get(k) == "aur"]
    if aur_keys:
        for k in aur_keys:
            p = core.PLUGIN_CATALOG[k]
            if not quiet:
                tui.info(f"Installerar {p.name} från AUR…")
            if not core.install_aur_packages([p.aur], noninteractive=quiet):
                tui.warn(f"{p.name}: AUR-installationen misslyckades.")
                rc = 1

    # Upstream releases.
    rel_keys = [k for k in keys if methods.get(k) == "release"]
    for k in rel_keys:
        p = core.PLUGIN_CATALOG[k]
        rel = core.latest_plugin_release(p)
        if not rel:
            tui.warn(f"{p.name}: kunde inte hitta någon release.")
            rc = 1
            continue
        version, url = rel
        if core.plugin_installed(distro, k) and not quiet:
            tui.dim(f"{p.name} redan installerad.")
            continue
        try:
            if not quiet:
                tui.info(f"Hämtar {p.name} {version}…")
            core.install_plugin_release(p, version, url)
            if not quiet:
                tui.ok(f"{p.name} {version} → ~/.local/lib")
        except Exception as exc:  # noqa: BLE001
            tui.warn(f"{p.name}: {exc}")
            rc = 1

    # Report anything the catalog knows but this machine cannot install.
    missing = [k for k in keys if not methods.get(k)]
    if missing and not quiet:
        for k in missing:
            p = core.PLUGIN_CATALOG[k]
            tui.warn(f"{p.name}: inte tillgänglig på {distro.pretty} — installera manuellt.")

    if not quiet:
        tui.dim("Kör 'reaper-suite --plugins-list' för status.")
    return rc


def action_plugins_list(distro: core.Distro) -> int:
    methods = core.plugin_available(distro)
    tui.header("Plugins")
    tui.kv("System", distro.pretty)
    print()
    for k in core.PLUGIN_ORDER:
        p = core.PLUGIN_CATALOG[k]
        installed = core.plugin_installed(distro, k)
        mark = tui.C.green("✓") if installed else tui.C.dim("·")
        how = {
            "package": "paket", "aur": "AUR", "release": "release", "": "saknas",
        }.get(methods.get(k, ""), "?")
        state = tui.C.green("installerad") if installed else tui.C.dim(how)
        print(f"  {mark} {p.name:<18} {p.category:<11} {state}")
        print(f"      {tui.C.dim(p.summary)}")
    return 0


def action_plugins_menu(distro: core.Distro) -> int:
    methods = core.plugin_available(distro)
    labels = []
    for k in core.PLUGIN_ORDER:
        p = core.PLUGIN_CATALOG[k]
        how = {"package": "paket", "aur": "AUR", "release": "release", "": "saknas"}.get(methods.get(k, ""), "?")
        labels.append(f"{p.name} — {p.category} ({how})")
    picked = tui.checklist(labels, preselected=[labels[i] for i, k in enumerate(core.PLUGIN_ORDER)
                                                if not core.plugin_installed(distro, k) and methods.get(k)])
    keys = [core.PLUGIN_ORDER[i] for i, lbl in enumerate(labels) if lbl in picked]
    if not keys:
        tui.info("Inga plugins valda.")
        return 0
    return action_plugins(distro, keys=keys)


def action_windows_vst(distro: core.Distro, *, wine_staging: bool = False,
                       quiet: bool = False) -> int:
    """Set up Wine + yabridge for running Windows VST2/VST3/CLAP in REAPER."""
    rc = 0
    status = core.windows_vst_status()

    # 1. Wine
    if not status["wine"]:
        if not quiet:
            tui.info("Installerar Wine…")
        if not core.install_wine(distro, staging=wine_staging, noninteractive=quiet):
            tui.warn("Kunde inte installera Wine automatiskt — installera det manuellt.")
            rc = 1
    elif not quiet:
        tui.dim(f"Wine finns: {status['wine']}")

    # 2. yabridge
    if distro.uses_pacman and core.package_available(distro, "yabridge"):
        names = ["yabridge", "yabridgectl"]
        todo = [n for n in names if not core.package_installed(distro, n)]
        if todo and core.can_elevate():
            if not quiet:
                tui.info(f"Installerar {', '.join(todo)}…")
            core.install_packages(distro, todo, noninteractive=quiet)
    if not core._yabridge_bin_dir():
        rel = core.latest_yabridge()
        if not rel:
            tui.warn("Kunde inte hitta någon yabridge-release.")
            return 1
        version, url = rel
        try:
            if not quiet:
                tui.info(f"Hämtar yabridge {version}…")
            core.install_yabridge_release(version, url)
            if not quiet:
                tui.ok(f"yabridge {version} → {core.YABRIDGE_SHARE}")
        except Exception as exc:  # noqa: BLE001
            tui.warn(f"yabridge: {exc}")
            return 1
    elif not quiet:
        tui.dim("yabridge finns redan.")

    # 3. Configure and sync
    if core._yabridgectl_path():
        if core.yabridgectl_configure(verbose=not quiet):
            if not quiet:
                tui.ok("yabridgectl-synk klar — bridgade plugins syns nu i REAPER.")
        else:
            tui.warn("yabridgectl sync misslyckades (kör det manuellt efteråt).")
            rc = 1
    else:
        tui.warn("yabridgectl saknas på PATH.")
        rc = 1

    if not quiet:
        _windows_vst_guide(distro)
    return rc


def _windows_vst_guide(distro: core.Distro) -> None:
    prefix = core._wine_prefix()
    print()
    tui.header("Så använder du Windows-plugins")
    print(f"  1. Sätt upp ett Wine-prefix (en gång):")
    print(f"       {tui.C.dim('WINEPREFIX=' + str(prefix) + ' winecfg')}")
    print(f"  2. Installera en Windows-plugin genom att köra dess .exe:")
    print(f"       {tui.C.dim('wine /sökväg/till/plugin-installer.exe')}")
    print(f"  3. Låt yabridgectl hitta den och bygga bryggorna:")
    print(f"       {tui.C.dim('yabridgectl sync')}")
    print(f"  4. Starta REAPER — pluginen dyker upp under VST3/VST.")
    print()
    dirs = core.windows_plugin_dirs()
    if dirs:
        tui.kv("Wine-pluginmappar", "")
        for d in dirs:
            print(f"      {tui.C.dim(str(d))}")
    else:
        tui.dim("Inga Windows-pluginmappar hittades ännu — skapas när du installerar en plugin.")


def action_windows_vst_status(distro: core.Distro) -> int:
    status = core.windows_vst_status()
    tui.header("Windows-VST-stöd (yabridge)")
    tui.kv("Wine", status["wine"] or tui.C.yellow("saknas"))
    tui.kv("yabridge", status["yabridge"] or tui.C.yellow("saknas"))
    tui.kv("yabridgectl", status["yabridgectl"] or tui.C.yellow("saknas"))
    ver = core.installed_yabridge_version(distro)
    tui.kv("Version", ver or tui.C.dim("okänd"))
    print()
    dirs = core.windows_plugin_dirs()
    if dirs:
        tui.kv("Wine-pluginmappar", "")
        for d in dirs:
            print(f"      {d}")
    else:
        tui.dim("Inga Windows-pluginmappar hittades.")
    return 0


def action_full_setup(distro: core.Distro) -> int:
    """Guide through a complete, working REAPER setup in one pass.

    Installs/updates REAPER, SWS and ReaPack, the recommended plugins, the
    Windows-plugin bridge, applies the audio optimisations, and installs the
    licence — each step confirmed, so nothing happens that you did not ask for.
    """
    tui.header("Komplett uppsättning")
    print("  Detta går igenom:")
    print("    1. REAPER, SWS och ReaPack (senaste versionerna)")
    print("    2. Rekommenderade plugins")
    print("    3. Windows-VST-stöd (Wine + yabridge)")
    print("    4. Ljudoptimering för inspelning")
    print("    5. Licens")
    print()

    if not tui.confirm("Fortsätt?", default=True):
        return 0

    print()
    tui.info("Steg 1: REAPER, SWS och ReaPack")
    action_install(distro, tools=list(TOOLS))

    print()
    if tui.confirm("Steg 2: installera rekommenderade plugins?", default=True):
        action_plugins(distro, keys=list(core.PLUGIN_ORDER))

    print()
    if tui.confirm("Steg 3: aktivera Windows-VST-stöd (Wine + yabridge)?", default=True):
        action_windows_vst(distro)

    print()
    if tui.confirm("Steg 4: optimera ljudmiljön för inspelning?", default=True):
        done, failed = core.optimize_audio(distro)
        for line in done:
            tui.ok(line)
        for line in failed:
            tui.warn(f"kunde inte: {line}")
        if done:
            tui.dim("Logga ut och in (eller starta om) för att allt ska slå igenom.")

    print()
    tui.info("Steg 5: licens")
    ensure_license()

    print()
    tui.ok("Klart. Starta REAPER och börja spela in.")
    return 0


def action_self_update() -> int:
    """Fetch the newest reaper-suite from GitHub, replacing the installed copy.

    Files are fetched through the raw media type on the contents endpoint, which
    returns the file bytes directly. (The default JSON listing sometimes omits
    `content` entirely, which would otherwise write empty files.)
    """
    here = Path(__file__).resolve().parent
    updated = 0
    checked = 0

    for rel in SELF_FILES:
        name = Path(rel).name
        dest = here / name
        url = f"{core.GITHUB_API}/repos/{SELF_REPO}/contents/{rel}?ref={SELF_BRANCH}"
        try:
            headers = core.github_headers()
            headers["Accept"] = "application/vnd.github.raw"
            blob = core.http_get(url, headers=headers)
        except core.NetworkError as exc:
            tui.warn(f"Self-update: {name}: {exc}")
            continue

        checked += 1
        # Never overwrite a good file with an empty or truncated download.
        if len(blob) < 64:
            tui.warn(f"Self-update: {name} came back too small ({len(blob)} bytes); skipped.")
            continue
        if dest.exists() and dest.read_bytes() == blob:
            continue
        dest.write_bytes(blob)
        dest.chmod(0o755 if name in ("reaper-suite.py", "install.sh") else 0o644)
        updated += 1

    if updated:
        tui.ok(f"Updated {updated} file(s). Restart reaper-suite to use them.")
    elif checked:
        tui.info("Already up to date.")
    else:
        tui.warn("Self-update could not reach the repository.")
        return 1
    return 0


# --------------------------------------------------------------------------
# Auto-update plumbing
# --------------------------------------------------------------------------

SYSTEMD_UNIT = "reaper-suite.service"
SYSTEMD_TIMER = "reaper-suite.timer"
CRON_TAG = "# reaper-suite autoupdate"


def _installed_command() -> str:
    """How an unattended run should invoke us."""
    exe = Path.home() / ".local" / "bin" / "reaper-suite"
    if exe.exists():
        return str(exe)
    return f"{sys.executable} {Path(__file__).resolve()}"


def enable_autoupdate(distro: core.Distro) -> int:
    cmd = f"{_installed_command()} --autoupdate"
    unit_dir = Path.home() / ".config" / "systemd" / "user"

    if have := shutil.which("systemctl"):
        unit_dir.mkdir(parents=True, exist_ok=True)
        (unit_dir / SYSTEMD_UNIT).write_text(
            "[Unit]\n"
            "Description=Update REAPER, SWS and ReaPack\n"
            "After=network-online.target\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"ExecStart={cmd}\n"
        )
        (unit_dir / SYSTEMD_TIMER).write_text(
            "[Unit]\n"
            "Description=Daily REAPER suite update check\n\n"
            "[Timer]\n"
            "OnCalendar=daily\n"
            "Persistent=true\n"
            "RandomizedDelaySec=1h\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        )
        subprocess.run([have, "--user", "daemon-reload"], capture_output=True)
        subprocess.run([have, "--user", "enable", "--now", SYSTEMD_TIMER], capture_output=True)
        tui.ok("Daily update enabled (systemd user timer).")
        tui.dim("  systemctl --user list-timers reaper-suite.timer")
        return 0

    if distro.uses_void and (runit := shutil.which("chpst")):
        # Void uses runit; a supervised daily loop is the closest fit.
        sv_dir = Path.home() / ".local" / "share" / "runit" / "reaper-suite"
        sv_dir.mkdir(parents=True, exist_ok=True)
        (sv_dir / "run").write_text(
            "#!/bin/sh\n"
            "exec 2>&1\n"
            f"while true; do {cmd}; sleep 86400; done\n"
        )
        (sv_dir / "run").chmod(0o755)
        tui.ok("Daily update enabled (runit service).")
        tui.dim(f"  To start it: ln -s {sv_dir} ~/.config/runit/runsvdir/default/")
        return 0

    if (crontab := shutil.which("crontab")):
        existing = subprocess.run([crontab, "-l"], capture_output=True, text=True).stdout
        lines = [ln for ln in existing.splitlines() if CRON_TAG not in ln]
        lines.append(f"0 9 * * * {cmd} {CRON_TAG}")
        proc = subprocess.run([crontab, "-"], input="\n".join(lines) + "\n",
                              capture_output=True, text=True)
        if proc.returncode == 0:
            tui.ok("Daily update enabled (cron).")
            return 0

    tui.warn("No systemd, runit or cron found — cannot enable automatic updates.")
    return 1


def disable_autoupdate() -> int:
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    if (systemctl := shutil.which("systemctl")):
        subprocess.run([systemctl, "--user", "disable", "--now", SYSTEMD_TIMER], capture_output=True)
    for name in (SYSTEMD_UNIT, SYSTEMD_TIMER):
        (unit_dir / name).unlink(missing_ok=True)
    if (crontab := shutil.which("crontab")):
        existing = subprocess.run([crontab, "-l"], capture_output=True, text=True).stdout
        if CRON_TAG in existing:
            lines = [ln for ln in existing.splitlines() if CRON_TAG not in ln]
            subprocess.run([crontab, "-"], input="\n".join(lines) + "\n",
                           capture_output=True, text=True)
    tui.ok("Automatic updates disabled.")
    return 0


def autoupdate_enabled() -> str | None:
    unit = Path.home() / ".config" / "systemd" / "user" / SYSTEMD_TIMER
    if unit.exists():
        return "systemd timer"
    sv_dir = Path.home() / ".local" / "share" / "runit" / "reaper-suite"
    if (sv_dir / "run").exists():
        return "runit service"
    if (crontab := shutil.which("crontab")):
        out = subprocess.run([crontab, "-l"], capture_output=True, text=True).stdout
        if CRON_TAG in out:
            return "cron"
    return None


# --------------------------------------------------------------------------
# Menu
# --------------------------------------------------------------------------

def menu(distro: core.Distro) -> int:
    while True:
        tui.header(f"reaper-suite {VERSION}  —  {distro.pretty}")
        info = gather(distro)
        auto = autoupdate_enabled()

        rows = []
        for tool in TOOLS:
            row = info[tool]
            name = row["latest"].name if row["latest"] else tool.capitalize()
            inst = row["installed"] or "—"
            if inst == "installed":
                inst = "—"
            latest = _rel(row["latest"])
            upd = needs_update(row["installed"], row["latest"], row.get("mtime", 0.0))
            status = tui.C.green("✓") if not upd and row["installed"] else \
                (tui.C.yellow("↑") if upd else tui.C.dim("·"))
            rows.append(f"  {status} {name:<10} {inst:<12} → {latest}")

        for line in rows:
            print(line)
        lic = tui.C.green("installed") if core.license_installed() else tui.C.yellow("missing")
        print(f"    Licence      {lic}")
        print(f"    Auto-update  {auto or tui.C.dim('off')}")
        print()

        options = [
            ("Komplett uppsättning (REAPER + plugins + ljudmiljö)", "setup"),
            ("Install / update everything", "all"),
            ("Choose what to install", "choose"),
            ("Plugins (synthar och effekter)", "plugins"),
            ("Visa plugin-status", "plugins-list"),
            ("Windows-VST-stöd (Wine + yabridge)", "windows-vst"),
            ("Backup inställningar och teman", "backup"),
            ("Återställ från backup", "restore"),
            ("Visa backuper", "list-backups"),
            ("Install the licence", "license"),
            ("Ljudmiljö och optimering", "audio"),
            ("Refresh version info", "refresh"),
            ("Toggle automatic updates", "toggle-auto"),
            ("Self-update reaper-suite", "self"),
            ("Quit", "quit"),
        ]
        choice = tui.menu([label for label, _ in options])
        if choice is None:
            return 0
        action = options[choice][1]

        if action == "quit":
            return 0
        if action == "setup":
            action_full_setup(distro)
            tui.pause()
        elif action == "all":
            action_install(distro, tools=list(TOOLS))
            tui.pause()
        elif action == "choose":
            picked = tui.checklist(TOOLS, preselected=[t for t in TOOLS
                                                       if needs_update(info[t]["installed"], info[t]["latest"], info[t].get("mtime", 0.0))
                                                       or not info[t]["installed"]])
            if picked:
                action_install(distro, tools=picked)
            tui.pause()
        elif action == "license":
            action_license(distro)
            tui.pause()
        elif action == "backup":
            action_backup()
            tui.pause()
        elif action == "plugins":
            action_plugins_menu(distro)
            tui.pause()
        elif action == "plugins-list":
            action_plugins_list(distro)
            tui.pause()
        elif action == "windows-vst":
            action_windows_vst(distro)
            tui.pause()
        elif action == "restore":
            action_restore()
            tui.pause()
        elif action == "list-backups":
            action_list_backups()
            tui.pause()
        elif action == "audio":
            show_audio_checks()
            tui.pause()
        elif action == "refresh":
            core.cache_clear()
            tui.ok("Version cache cleared.")
            tui.pause()
        elif action == "toggle-auto":
            if auto:
                disable_autoupdate()
            else:
                enable_autoupdate(distro)
            tui.pause()
        elif action == "self":
            action_self_update()
            tui.pause()


def show_audio_checks(*, allow_fix: bool = True) -> None:
    """Full audio diagnostics. When allow_fix is true, offers the safe fixes."""
    findings = core.audio_diagnostics()
    laptop = core.is_laptop()
    model, cores = core.cpu_model()

    tui.header("Ljudmiljö för REAPER")
    tui.kv("Dator", f"{model} ({cores} trådar)")
    tui.kv("Typ", "laptop" if laptop else "stationär")
    tui.kv("CPU-governor", core.cpu_governor() or "okänd")
    print()

    problems = [f for f in findings if not f.ok]
    for f in findings:
        mark = tui.C.green("✓") if f.ok else tui.C.yellow("!")
        print(f"  {mark} {f.label:<30} {f.detail}")

    # Show the hints for anything broken.
    for f in problems:
        if f.hint:
            for line in f.hint.splitlines():
                print(f"      {tui.C.dim(line)}")

    fixable = [f for f in problems if f.fixable]
    print()
    if not problems:
        tui.ok("Allt ser bra ut — redo för inspelning.")
        return

    if not fixable:
        tui.warn(f"{len(problems)} sak(er) att åtgärda manuellt (se ovan).")
        return

    if not allow_fix:
        tui.info(f"{len(fixable)} sak(er) kan åtgärdas automatiskt:")
        for f in fixable:
            print(f"      • {f.label}: {f.action}")
        tui.dim("Kör 'reaper-suite --audio-optimize' för att åtgärda dem.")
        return

    tui.info(f"{len(fixable)} sak(er) kan reaper-suite åtgärda automatiskt:")
    for f in fixable:
        print(f"      • {f.label}: {f.action}")
    print()

    if not tui.confirm("Vill du åtgärda dessa nu?", default=True):
        tui.info("Inget ändrat. Kör 'reaper-suite --audio-optimize' när du vill.")
        return

    distro = core.detect_distro()
    done, failed = core.optimize_audio(distro)
    print()
    for line in done:
        tui.ok(line)
    for line in failed:
        tui.warn(f"kunde inte: {line}")
    if done:
        tui.dim("Logga ut och in (eller starta om) för att grupp- och limits-ändringar ska slå igenom.")
        if any("CPU-governor" in d for d in done):
            tui.dim("Ny runit/systemd-tjänst: starta om en gång om governor-bytet inte syns direkt.")
    elif not failed:
        tui.info("Inget att ändra.")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="reaper-suite",
        description="Install and update REAPER, SWS and ReaPack on Arch/Omarchy, Debian and Void.")
    p.add_argument("--version", action="version", version=f"reaper-suite {VERSION}")
    p.add_argument("--check", action="store_true", help="report versions and exit")
    p.add_argument("--json", action="store_true", help="with --check, emit JSON")
    p.add_argument("--install", metavar="TOOLS",
                   help="install/update named tools (comma list: reaper,sws,reapack)")
    p.add_argument("--update", action="store_true", help="install/update everything")
    p.add_argument("--tarball", action="store_true",
                   help="force the official tarballs even when packages exist")
    p.add_argument("--prefix", metavar="DIR",
                   help=f"tarball install prefix (default {core.DEFAULT_PREFIX})")
    p.add_argument("--license", action="store_true", help="show/install the REAPER licence")
    p.add_argument("--audio", action="store_true", help="run the audio environment checks")
    p.add_argument("--audio-optimize", action="store_true",
                   help="check the audio environment and apply the safe fixes")
    p.add_argument("--setup", action="store_true",
                   help="full guided setup: REAPER, plugins, Windows VST, audio, licence")
    p.add_argument("--backup", action="store_true",
                   help="back up the REAPER configuration")
    p.add_argument("--backup-sections", metavar="LIST",
                   help="sections for --backup (settings,themes,scripts,custom)")
    p.add_argument("--backup-note", metavar="TEXT", help="note to store with --backup")
    p.add_argument("--list-backups", action="store_true", help="list available backups")
    p.add_argument("--restore", metavar="ARCHIVE",
                   help="restore a backup archive (or 'latest')")
    p.add_argument("--restore-sections", metavar="LIST",
                   help="sections for --restore")
    p.add_argument("--plugins", metavar="LIST", nargs="?", const="all",
                   help="install plugins (comma list, or omit for everything)")
    p.add_argument("--plugins-list", action="store_true",
                   help="show plugin availability and status")
    p.add_argument("--windows-vst", action="store_true",
                   help="set up Wine + yabridge for running Windows plugins")
    p.add_argument("--windows-vst-status", action="store_true",
                   help="report the Windows-plugin setup")
    p.add_argument("--wine-staging", action="store_true",
                   help="use wine-staging rather than plain wine")
    p.add_argument("--autoupdate", action="store_true", help="quiet update run (for a timer)")
    p.add_argument("--enable-autoupdate", action="store_true")
    p.add_argument("--disable-autoupdate", action="store_true")
    p.add_argument("--self-update", action="store_true")
    p.add_argument("--clear-cache", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    tui.setup_colour()
    distro = core.detect_distro()
    prefix = Path(args.prefix).expanduser() if args.prefix else None

    if args.clear_cache:
        core.cache_clear()
        tui.ok("Version cache cleared.")
        return 0
    if args.self_update:
        return action_self_update()
    if args.enable_autoupdate:
        return enable_autoupdate(distro)
    if args.disable_autoupdate:
        return disable_autoupdate()
    if args.audio:
        show_audio_checks(allow_fix=False)
        return 0
    if args.setup:
        return action_full_setup(distro)
    if args.audio_optimize:
        done, failed = core.optimize_audio(distro)
        for line in done:
            tui.ok(line)
        for line in failed:
            tui.warn(f"kunde inte: {line}")
        if done:
            tui.dim("Logga ut och in för att grupp- och limits-ändringar ska slå igenom.")
        elif not failed:
            tui.info("Inget att åtgärda.")
        return 0
    if args.list_backups:
        return action_list_backups()
    if args.backup:
        sections = None
        if args.backup_sections:
            sections = tuple(s.strip() for s in args.backup_sections.split(",") if s.strip())
        return 0 if action_backup(sections=sections, note=args.backup_note or "") else 1
    if args.restore:
        return action_restore_cli(args.restore, args.restore_sections)
    if args.plugins_list:
        return action_plugins_list(distro)
    if args.windows_vst_status:
        return action_windows_vst_status(distro)
    if args.plugins is not None:
        if args.plugins == "all":
            keys = list(core.PLUGIN_ORDER)
        else:
            keys = [k.strip().lower() for k in args.plugins.split(",") if k.strip()]
            bad = [k for k in keys if k not in core.PLUGIN_CATALOG]
            if bad:
                tui.warn(f"Okänd(a) plugin(s): {', '.join(bad)}")
                return 2
        return action_plugins(distro, keys=keys)
    if args.windows_vst:
        return action_windows_vst(distro, wine_staging=args.wine_staging)
    if args.license:
        return action_license(distro)
    if args.check:
        return action_check(distro, json_out=args.json)
    if args.autoupdate:
        return action_install(distro, tools=list(TOOLS), quiet=True)
    if args.update:
        return action_install(distro, tools=list(TOOLS), force_tarball=args.tarball, prefix=prefix)
    if args.install is not None:
        tools = [t.strip().lower() for t in args.install.split(",") if t.strip()]
        if not tools:
            tui.warn("No tools named. Use: --install reaper,sws,reapack")
            return 2
        bad = [t for t in tools if t not in TOOLS]
        if bad:
            tui.warn(f"Unknown tool(s): {', '.join(bad)}")
            return 2
        return action_install(distro, tools=tools,
                              force_tarball=args.tarball, prefix=prefix)

    if not sys.stdin.isatty():
        # Non-interactive with no command: behave like --check.
        return action_check(distro)
    return menu(distro)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print()
        raise SystemExit(130)
