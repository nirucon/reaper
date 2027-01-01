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
import reaperkeys as keys  # noqa: E402
import reaperprofiles as profiles  # noqa: E402
import reaperstudio as studio  # noqa: E402
import reapertui as tui  # noqa: E402

VERSION = "1.8.0"

# Where the tool checks for its own updates. Point this at your fork so
# self-update only ever fetches code you control.
SELF_REPO = os.environ.get("REAPER_SUITE_REPO") or "nirucon/reaper"
SELF_BRANCH = os.environ.get("REAPER_SUITE_BRANCH") or "main"
SELF_FILES = ("scripts/reaper-suite.py", "scripts/reaperlib.py", "scripts/reaperprofiles.py",
              "scripts/reapertui.py", "scripts/reaperstudio.py", "scripts/reaperkeys.py",
              "scripts/reaperalsa.py", "scripts/reapernanok2.py", "scripts/reapervault.py",
              "scripts/reaperdevice.py",
              "scripts/lua/nirux_autocolor.lua", "scripts/lua/nirux_autocolor_toggle.lua",
              "scripts/lua/nirux_autocolor_recolor.lua", "scripts/lua/nirux_status.lua",
              "scripts/lua/nirux_send_to_masterlab.lua", "scripts/lua/nirux_send_to_masterlab_run.lua",
              "scripts/lua/nirux_studiokeys.lua", "scripts/lua/nirux_key_countin.lua",
              "scripts/lua/nirux_key_monitor.lua", "scripts/lua/nirux_key_newtrack.lua",
              "scripts/lua/nirux_pedal_master.lua", "scripts/lua/nirux_pedal_metronome.lua",
              "scripts/lua/nirux_nanok2.lua", "scripts/lua/nirux_vault.lua")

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
            "tuning": core.tune_status(VERSION),
            "studio_defaults": studio.status(VERSION),
            "studio_keys": keys.status(VERSION),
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
                tui.info("Backing up the current configuration...")
            action_backup(quiet=quiet, note="before update")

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
                tui.warn("No sudo/doas available - cannot use the package manager.")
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
    tui.warn("No REAPER licence is installed - REAPER will run in evaluation mode.")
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
                  note: str = "", theme: bool = True) -> list[Path]:
    """Create the settings zip, and by default a zip of the active theme too.

    Both go into this machine's own folder under the backup location. Returns
    the archives that were written.
    """
    written: list[Path] = []
    try:
        dest = core.create_backup(sections=sections, note=note)
        written.append(dest)
        if not quiet:
            tui.ok(f"Settings -> {dest}  ({_human_size(dest.stat().st_size)})")
    except Exception as exc:  # noqa: BLE001
        tui.warn(f"Settings backup failed: {exc}")

    if theme:
        try:
            tdest = core.create_theme_backup()
            if tdest:
                written.append(tdest)
                if not quiet:
                    tui.ok(f"Theme    -> {tdest}  ({_human_size(tdest.stat().st_size)})")
            elif not quiet:
                tui.dim("No active theme found to back up (set one in REAPER first).")
        except Exception as exc:  # noqa: BLE001
            tui.warn(f"Theme backup failed: {exc}")

    if written:
        core.mark_backed_up()
    elif not quiet:
        tui.warn("Nothing was backed up.")
    return written


def action_backup_menu() -> int:
    """The backup sub-menu: create, choose sections, theme only, list, restore."""
    while True:
        backups = core.list_backups()
        theme = core.active_theme()

        rows = [
            ("This machine", core.host_label(), "info"),
            ("Location", str(core.backup_dir()), "info"),
            ("Archives", str(len(backups)), "ok" if backups else "info"),
            ("Active theme", theme[0] if theme else "none set", "ok" if theme else "warn"),
        ]
        for b in backups[:6]:
            rows.append((b.get("host", "") + " " + b.get("kind", ""),
                         _backup_label(b)[:60], "info"))

        options = [
            ("Back up settings and theme", "all"),
            ("Back up selected sections", "sections"),
            ("Back up the active theme only", "theme"),
            ("List all backups", "list"),
            ("Restore from a backup", "restore"),
            ("Shared and machine profiles", "profiles"),
            ("Back", "back"),
        ]
        choice = tui.status_screen(
            rows,
            title="Backups",
            subtitle="Per-machine folders under the backup location",
            actions=[label for label, _ in options],
        )
        if choice is None:
            return 0
        act = options[choice][1]

        if act == "back":
            return 0
        if act == "all":
            action_backup()
        elif act == "sections":
            available = list(core.BACKUP_DEFAULT_SECTIONS)
            picked = tui.checklist(available, preselected=available,
                                   title="Sections to back up")
            if picked:
                action_backup(sections=tuple(picked), theme=False)
        elif act == "theme":
            action_backup(sections=(), theme=True)
        elif act == "list":
            action_list_backups()
        elif act == "restore":
            action_restore()
        elif act == "profiles":
            action_profiles_menu()
        tui.pause()


def _print_profile_plan(plan: dict) -> None:
    tui.header("REAPER profile preview")
    tui.kv("Kind", plan["kind"])
    tui.kv("Source machine", plan["host"])
    tui.kv("This machine", plan["current_host"])
    for key, values in sorted(plan["settings"].items()):
        print(f"  {key}: {values['before']!r} -> {values['after']!r}")
    for name in plan["files"]:
        print(f"  file: {name}")
    for name in plan["sections"]:
        print(f"  audio channel aliases: [{name}]")
    if not plan["settings"] and not plan["files"] and not plan["sections"]:
        tui.info("No changes.")


def action_profile_save(kind: str, destination: str) -> int:
    try:
        path = profiles.save_profile(kind, Path(destination))
    except (OSError, ValueError, RuntimeError) as exc:
        tui.warn(str(exc)); return 1
    tui.ok(f"{kind.capitalize()} profile saved: {path}")
    return 0


def action_profile_apply(path: str, *, yes: bool = False) -> int:
    try:
        plan = profiles.preview_profile(Path(path))
        _print_profile_plan(plan)
        if plan["kind"] == "machine" and plan["host"] != plan["current_host"]:
            raise ValueError("Machine profile belongs to another computer")
        if not yes:
            if not sys.stdin.isatty() or not tui.confirm("Apply these changes?", default=False):
                tui.info("Not applied. Use --yes after reviewing the preview.")
                return 1
        _, backup = profiles.apply_profile(Path(path))
        tui.ok("Profile applied. Restart REAPER.")
        if backup:
            tui.dim(f"Rollback copy: {backup}")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        tui.warn(str(exc)); return 1


def action_profiles_menu() -> int:
    """Simple explicit path-based profile operations, with preview before apply."""
    options = [("Save shared profile", "shared"), ("Save this machine's audio profile", "machine"),
               ("Preview/apply a profile", "apply"), ("Back", "back")]
    choice = tui.status_screen([], title="Shared and machine profiles",
                               subtitle="REAPER must be closed when saving or applying",
                               actions=[x[0] for x in options])
    if choice is None or options[choice][1] == "back":
        return 0
    kind = options[choice][1]
    print("Profile file path (empty cancels): ", end="", flush=True)
    path = input().strip()
    if not path:
        return 0
    return action_profile_apply(path) if kind == "apply" else action_profile_save(kind, path)


def _backup_label(b: dict) -> str:
    created = (b.get("created") or "?")[:16].replace("T", " ")
    size = _human_size(b.get("size", 0))
    host = b.get("host") or "?"
    kind = b.get("kind") or "settings"
    if kind == "theme":
        return f"{created}  [{host}]  theme: {b.get('theme') or '?'}  {size}"
    ver = b.get("reaper_version") or "?"
    secs = ",".join(b.get("sections") or [])
    return f"{created}  [{host}]  settings (REAPER {ver})  [{secs}]  {size}"


def action_restore(*, interactive: bool = True) -> int:
    backups = core.list_backups()
    tui.header("Restore REAPER configuration")
    tui.kv("This machine", f"{core.host_label()}  ({core.backup_dir()})")
    print()
    if not backups:
        tui.warn("No backups found.")
        return 1

    labels = [_backup_label(b) for b in backups[:30]]
    for line in labels:
        print(f"  - {line}")
    print()

    if not interactive:
        return 0
    choice = tui.select_one(labels + ["Cancel"])
    if choice is None or choice == len(labels):
        tui.info("Cancelled.")
        return 0
    chosen = backups[choice]

    # Warn when the archive comes from a different machine, since it may carry
    # that machine's audio device and paths.
    here = core.host_label()
    src_host = chosen.get("host") or "?"
    if src_host and src_host.split(".")[0] != here:
        print()
        tui.warn(f"This backup is from '{src_host}', not '{here}'.")
        tui.dim("Its settings may name a different audio device or file paths.")
        if not tui.confirm("Restore it anyway?", default=False):
            tui.info("Cancelled.")
            return 0

    kind = chosen.get("kind") or "settings"
    sections: tuple[str, ...] | None = None
    if kind == "settings":
        available = chosen.get("sections") or list(core.BACKUP_DEFAULT_SECTIONS)
        picked = tui.checklist(available, preselected=available,
                               title="Sections to restore")
        if not picked:
            tui.info("No sections selected - cancelled.")
            return 0
        sections = tuple(picked)

    print()
    tui.warn(f"This overwrites the current {kind} in {core.config_root()}.")
    tui.dim("A safety copy of the current settings is taken first.")
    if not tui.confirm("Continue with the restore?"):
        tui.info("Cancelled.")
        return 0

    try:
        restored, safety = core.restore_backup(chosen["path"], sections=sections)
    except Exception as exc:  # noqa: BLE001
        tui.warn(f"Restore failed: {exc}")
        return 1

    tui.ok(f"Restored {len(restored)} item(s).")
    if safety:
        tui.dim(f"Safety copy of the previous state: {safety}")
    if kind == "theme":
        target = core.config_root() / "ColorThemes" / Path(chosen["path"]).name
        tui.dim("Use Options > Themes in REAPER to switch to it.")
    tui.dim("Restart REAPER for the changes to take effect.")
    return 0


def action_list_backups() -> int:
    backups = core.list_backups()
    tui.header("REAPER backups")
    tui.kv("This machine", core.host_label())
    tui.kv("Location", str(core.backup_base_dir()))
    print()

    # Group by host so the per-machine folders are obvious.
    by_host: dict[str, list[dict]] = {}
    for b in backups:
        by_host.setdefault(b.get("host") or "?", []).append(b)

    if not by_host:
        tui.dim("No backups yet. Run --backup to create one.")
        return 0

    for host in sorted(by_host):
        marker = "" if host.split(".")[0] == core.host_label() else tui.C.dim("  (other machine)")
        print(f"  {tui.C.bold(host)}{marker}")
        for b in by_host[host]:
            print(f"    {_backup_label(b)}")
        print()
    return 0


def action_restore_cli(archive_arg: str, sections_arg: str | None) -> int:
    """Restore from the command line: a path, or 'latest'."""
    if archive_arg == "latest":
        backups = core.list_backups()
        if not backups:
            tui.warn("No backups found.")
            return 1
        archive = backups[0]["path"]
    else:
        archive = Path(archive_arg).expanduser()
    if not archive.exists():
        tui.warn(f"No such backup: {archive}")
        return 1

    sections = None
    if sections_arg:
        sections = tuple(s.strip() for s in sections_arg.split(",") if s.strip())
    try:
        restored, safety = core.restore_backup(archive, sections=sections)
    except Exception as exc:  # noqa: BLE001
        tui.warn(f"Restore failed: {exc}")
        return 1
    tui.ok(f"Restored {len(restored)} item(s) from {archive.name}.")
    if safety:
        tui.dim(f"Safety copy of the previous state: {safety}")
    return 0


# --------------------------------------------------------------------------
# Plugins and Windows VST support
# --------------------------------------------------------------------------

def switch_theme(theme: Path) -> bool:
    """Activate a theme, warning when REAPER would overwrite the change.

    REAPER rewrites reaper.ini on exit, so a switch made while it is running is
    lost. When that is the case we say so rather than leaving the user to
    discover it.
    """
    if core.reaper_running():
        tui.warn("REAPER is running - it will overwrite this on exit.")
        tui.dim("Quit REAPER first, or switch the theme inside REAPER:")
        tui.dim("   Options > Themes > " + Path(theme).stem.replace(".ReaperTheme", ""))
        if not tui.confirm("Set it anyway (for the next time REAPER starts)?",
                           default=False):
            return False
    if core.apply_theme(theme):
        tui.ok(f"Active theme set to {theme.name}.")
        tui.dim("Start (or restart) REAPER to see it.")
        return True
    tui.warn("Could not write the theme setting; pick it under Options > Themes.")
    return False


def action_theme_menu(distro: core.Distro) -> int:
    """The theme sub-menu: build either Niru Noir variant, or switch to one."""
    while True:
        themes = core.list_installed_themes()
        active = core.active_theme()
        installed = core.noir_variants_installed()

        rows = [
            ("Installed themes", str(len(themes)), "info"),
            ("Active theme", active[0] if active else "none", "ok" if active else "warn"),
            ("Reapertips available", "yes" if core.have_reapertips_theme() else "no",
             "ok" if core.have_reapertips_theme() else "info"),
            ("Niru Noir",
             "installed" if installed["noir"] else "not built",
             "ok" if installed["noir"] else "info"),
            ("Niru Noir Default",
             "installed" if installed["noir-default"] else "not built",
             "ok" if installed["noir-default"] else "info"),
        ]

        options = [
            ("Build Niru Noir (Reapertips base)", "build-noir"),
            ("Build Niru Noir Default (stock base)", "build-default"),
            ("Switch to Niru Noir", "use-noir"),
            ("Switch to Niru Noir Default", "use-default"),
            ("Back", "back"),
        ]
        choice = tui.status_screen(
            rows, title="Themes",
            subtitle="Niru Noir is generated from an existing theme",
            actions=[label for label, _ in options])
        if choice is None:
            return 0
        act = options[choice][1]

        if act == "back":
            return 0
        elif act == "build-noir":
            action_theme(distro, name="noir")
        elif act == "build-default":
            action_theme(distro, name="noir-default")
        elif act in ("use-noir", "use-default"):
            variant = "noir" if act == "use-noir" else "noir-default"
            theme = core.installed_noir(variant)
            if theme:
                switch_theme(theme)
            else:
                tui.warn("That variant is not installed yet - build it first.")
        tui.pause()


def action_themes(distro: core.Distro) -> int:
    """List the themes installed in REAPER, marking the active one."""
    themes = core.list_installed_themes()
    active = core.active_theme()
    tui.header("REAPER themes")
    tui.kv("Folder", str(core.COLOR_THEMES_DIR))
    if active:
        tui.kv("Active", active[0])
    print()
    if not themes:
        tui.dim("No themes installed.")
        return 0
    for t in themes:
        mark = tui.C.green("*") if active and active[1] == t else tui.C.dim("-")
        print(f"  {mark} {t.name}")
    return 0


def action_theme(distro: core.Distro, *, name: str) -> int:
    """Build and install a Niru Noir variant.

    'noir' builds on the Reapertips theme, 'noir-default' on REAPER's stock
    Default 7 theme, and 'auto' picks Reapertips when it is installed and falls
    back to Default otherwise.
    """
    variant = name.lower().replace("niru-noir", "noir").replace("niru noir", "noir")
    if variant not in ("noir", "noir-default", "auto"):
        tui.warn(f"Unknown theme '{name}'. Available: noir, noir-default, auto")
        return 2

    if not core.list_installed_themes():
        tui.warn("No base theme found to build from.")
        tui.dim("Import a theme into REAPER first (Options - Themes), then retry.")
        return 1

    # Explain which base will be used, so "auto" is never a surprise.
    if variant == "auto":
        if core.have_reapertips_theme():
            tui.info("Building Niru Noir on the Reapertips theme (auto).")
        else:
            tui.info("Reapertips not found; building Niru Noir Default (auto).")
    elif variant == "noir-default":
        tui.info("Building Niru Noir Default on REAPER's stock Default 7 theme.")
    else:
        tui.info("Building Niru Noir on the Reapertips theme.")

    try:
        dest = core.install_noir_theme(variant=variant)
    except Exception as exc:  # noqa: BLE001
        tui.warn(f"Theme build failed: {exc}")
        return 1

    tui.ok(f"Installed -> {dest}")
    if tui.confirm("Switch REAPER to it now?", default=True):
        switch_theme(dest)
    else:
        tui.dim("Pick it in REAPER under Options > Themes.")
    return 0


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
            tui.warn("No sudo/doas available - cannot install these from packages.")
        else:
            to_install = [n for k, n in zip(pkg_keys, names) if not core.package_installed(distro, n)]
            if to_install:
                if not quiet:
                    tui.info(f"Installing: {', '.join(to_install)}")
                if core.install_packages(distro, to_install, noninteractive=quiet):
                    for k, n in zip(pkg_keys, names):
                        if core.package_installed(distro, n) and not quiet:
                            tui.ok(f"{core.PLUGIN_CATALOG[k].name}")
                else:
                    tui.warn("The package install failed.")
                    rc = 1
            elif not quiet:
                for k in pkg_keys:
                    tui.dim(f"{core.PLUGIN_CATALOG[k].name} already installed.")

    # AUR, where a helper exists.
    aur_keys = [k for k in keys if methods.get(k) == "aur"]
    if aur_keys:
        for k in aur_keys:
            p = core.PLUGIN_CATALOG[k]
            if not quiet:
                tui.info(f"Installing {p.name} from the AUR...")
            if not core.install_aur_packages([p.aur], noninteractive=quiet):
                tui.warn(f"{p.name}: the AUR install failed.")
                rc = 1

    # Upstream releases.
    rel_keys = [k for k in keys if methods.get(k) == "release"]
    for k in rel_keys:
        p = core.PLUGIN_CATALOG[k]
        rel = core.latest_plugin_release(p)
        if not rel:
            tui.warn(f"{p.name}: no upstream release found.")
            rc = 1
            continue
        version, url = rel
        if core.plugin_installed(distro, k) and not quiet:
            tui.dim(f"{p.name} already installed.")
            continue
        try:
            if not quiet:
                tui.info(f"Fetching {p.name} {version}...")
            core.install_plugin_release(p, version, url)
            if not quiet:
                tui.ok(f"{p.name} {version} -> ~/.local/lib")
        except Exception as exc:  # noqa: BLE001
            tui.warn(f"{p.name}: {exc}")
            rc = 1

    # Report anything the catalog knows but this machine cannot install.
    missing = [k for k in keys if not methods.get(k)]
    if missing and not quiet:
        for k in missing:
            p = core.PLUGIN_CATALOG[k]
            tui.warn(f"{p.name}: not available on {distro.pretty} - install it by hand.")

    if not quiet:
        tui.dim("Run 'reaper-suite --plugins-list' for status.")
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
            "package": "package", "aur": "AUR", "release": "download", "": "unavailable",
        }.get(methods.get(k, ""), "?")
        state = tui.C.green("installed") if installed else tui.C.dim(how)
        print(f"  {mark} {p.name:<18} {p.category:<11} {state}")
        print(f"      {tui.C.dim(p.summary)}")
    return 0


def action_plugins_menu(distro: core.Distro) -> int:
    methods = core.plugin_available(distro)
    labels = []
    for k in core.PLUGIN_ORDER:
        p = core.PLUGIN_CATALOG[k]
        how = {"package": "package", "aur": "AUR", "release": "download", "": "unavailable"}.get(methods.get(k, ""), "?")
        labels.append(f"{p.name} - {p.category} ({how})")
    picked = tui.checklist(labels, preselected=[labels[i] for i, k in enumerate(core.PLUGIN_ORDER)
                                                if not core.plugin_installed(distro, k) and methods.get(k)])
    keys = [core.PLUGIN_ORDER[i] for i, lbl in enumerate(labels) if lbl in picked]
    if not keys:
        tui.info("No plugins selected.")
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
            tui.info("Installing Wine...")
        if not core.install_wine(distro, staging=wine_staging, noninteractive=quiet):
            tui.warn("Could not install Wine automatically - install it by hand.")
            rc = 1
    elif not quiet:
        tui.dim(f"Wine present: {status['wine']}")

    # 2. yabridge
    if distro.uses_pacman and core.package_available(distro, "yabridge"):
        names = ["yabridge", "yabridgectl"]
        todo = [n for n in names if not core.package_installed(distro, n)]
        if todo and core.can_elevate():
            if not quiet:
                tui.info(f"Installing {', '.join(todo)}...")
            core.install_packages(distro, todo, noninteractive=quiet)
    if not core._yabridge_bin_dir():
        rel = core.latest_yabridge()
        if not rel:
            tui.warn("No yabridge release found.")
            return 1
        version, url = rel
        try:
            if not quiet:
                tui.info(f"Fetching yabridge {version}...")
            core.install_yabridge_release(version, url)
            if not quiet:
                tui.ok(f"yabridge {version} → {core.YABRIDGE_SHARE}")
        except Exception as exc:  # noqa: BLE001
            tui.warn(f"yabridge: {exc}")
            return 1
    elif not quiet:
        tui.dim("yabridge already present.")

    # 3. Configure and sync
    if core._yabridgectl_path():
        if core.yabridgectl_configure(verbose=not quiet):
            if not quiet:
                tui.ok("yabridgectl sync done - bridged plugins now show up in REAPER.")
        else:
            tui.warn("yabridgectl sync failed (run it by hand afterwards).")
            rc = 1
    else:
        tui.warn("yabridgectl is not on PATH.")
        rc = 1

    if not quiet:
        _windows_vst_guide(distro)
    return rc


def _windows_vst_guide(distro: core.Distro) -> None:
    prefix = core._wine_prefix()
    print()
    tui.header("Using Windows plugins")
    print(f"  1. Set up a Wine prefix (once):")
    print(f"       {tui.C.dim('WINEPREFIX=' + str(prefix) + ' winecfg')}")
    print(f"  2. Install a Windows plugin by running its .exe:")
    print(f"       {tui.C.dim('wine /path/to/plugin-installer.exe')}")
    print(f"  3. Let yabridgectl find it and build the bridges:")
    print(f"       {tui.C.dim('yabridgectl sync')}")
    print(f"  4. Start REAPER - the plugin appears under VST3/VST.")
    print()
    dirs = core.windows_plugin_dirs()
    if dirs:
        tui.kv("Wine plugin folders", "")
        for d in dirs:
            print(f"      {tui.C.dim(str(d))}")
    else:
        tui.dim("No Windows plugin folders yet - they appear once you install a plugin.")


def action_windows_vst_status(distro: core.Distro) -> int:
    status = core.windows_vst_status()
    tui.header("Windows VST support (yabridge)")
    tui.kv("Wine", status["wine"] or tui.C.yellow("missing"))
    tui.kv("yabridge", status["yabridge"] or tui.C.yellow("missing"))
    tui.kv("yabridgectl", status["yabridgectl"] or tui.C.yellow("missing"))
    ver = core.installed_yabridge_version(distro)
    tui.kv("Version", ver or tui.C.dim("unknown"))
    print()
    dirs = core.windows_plugin_dirs()
    if dirs:
        tui.kv("Wine plugin folders", "")
        for d in dirs:
            print(f"      {d}")
    else:
        tui.dim("No Windows plugin folders found.")
    return 0


def action_full_setup(distro: core.Distro) -> int:
    """Guide through a complete, working REAPER setup in one pass.

    Installs/updates REAPER, SWS and ReaPack, the recommended plugins, the
    Windows-plugin bridge, applies the audio optimisations, and installs the
    licence - each step confirmed, so nothing happens that you did not ask for.
    """
    tui.header("Complete setup")
    print("  This walks through:")
    print("    1. REAPER, SWS and ReaPack (latest versions)")
    print("    2. Recommended plugins")
    print("    3. Windows VST support (Wine + yabridge)")
    print("    4. Audio optimisation for recording")
    print("    5. Licence")
    print("    6. Studio defaults and track auto colour")
    print()

    if not tui.confirm("Continue?", default=True):
        return 0

    print()
    tui.info("Step 1: REAPER, SWS and ReaPack")
    action_install(distro, tools=list(TOOLS))

    print()
    if tui.confirm("Step 2: install the recommended plugins?", default=True):
        action_plugins(distro, keys=list(core.PLUGIN_ORDER))

    print()
    if tui.confirm("Step 3: enable Windows VST support (Wine + yabridge)?", default=True):
        action_windows_vst(distro)

    print()
    if tui.confirm("Step 4: optimise the audio environment for recording?", default=True):
        done, failed = core.optimize_audio(distro)
        for line in done:
            tui.ok(line)
        for line in failed:
            tui.warn(f"could not: {line}")
        if done:
            tui.dim("Log out and back in (or reboot) for everything to take effect.")

    print()
    tui.info("Step 5: licence")
    ensure_license()

    print()
    if tui.confirm("Step 6: REAPER studio defaults and NIRUX track auto colour?", default=True):
        action_defaults()

    print()
    tui.ok("Done. Start REAPER and record something.")
    return 0


def action_self_update() -> int:
    """Fetch the newest reaper-suite from GitHub, replacing the installed copy.

    Files are fetched through the raw media type on the contents endpoint, which
    returns the file bytes directly. (The default JSON listing sometimes omits
    `content` entirely, which would otherwise write empty files.)
    """
    here = Path(__file__).resolve().parent
    updated = 0
    pending = {}

    for rel in SELF_FILES:
        name = Path(rel).name
        dest = here / Path(rel).relative_to("scripts")
        url = f"{core.GITHUB_API}/repos/{SELF_REPO}/contents/{rel}?ref={SELF_BRANCH}"
        try:
            headers = core.github_headers()
            headers["Accept"] = "application/vnd.github.raw"
            blob = core.http_get(url, headers=headers)
        except core.NetworkError as exc:
            tui.warn(f"Self-update: {name}: {exc}")
            tui.warn("No files were changed because the update is incomplete.")
            return 1

        # Fetch the complete set before changing any installed module.
        if len(blob) < 64:
            tui.warn(f"Self-update: {name} came back too small ({len(blob)} bytes).")
            tui.warn("No files were changed because the update is incomplete.")
            return 1
        pending[dest] = blob

    for dest, blob in pending.items():
        name = dest.name
        if dest.exists() and dest.read_bytes() == blob:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
        dest.chmod(0o755 if name in ("reaper-suite.py", "install.sh") else 0o644)
        updated += 1

    if updated:
        tui.ok(f"Updated {updated} file(s). Restart reaper-suite to use them.")
        # Bring an installed NIRUX Auto Color up to date, with the new code.
        subprocess.run([sys.executable, str(here / "reaper-suite.py"), "--autocolor-refresh"],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)
    elif pending:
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

    tui.warn("No systemd, runit or cron found - cannot enable automatic updates.")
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

def _status_rows(distro: core.Distro, info: dict, auto: str | None) -> list[tuple[str, str, str]]:
    """Build the status table shown on the main screen."""
    rows: list[tuple[str, str, str]] = []

    for tool in TOOLS:
        row = info[tool]
        name = row["latest"].name if row["latest"] else tool.capitalize()
        if not row["installed"]:
            rows.append((name, "not installed", "warn"))
            continue
        inst = row["installed"] if row["installed"] != "installed" else "installed"
        latest = _rel(row["latest"])
        if needs_update(row["installed"], row["latest"], row.get("mtime", 0.0)):
            rows.append((name, f"{inst} -> {latest}  update available", "warn"))
        else:
            rows.append((name, f"{inst}  up to date", "ok"))

    # Plugins: a count reads better than a list on the summary.
    methods = core.plugin_available(distro)
    installed_plugins = core.installed_plugins(distro)
    available = [k for k in core.PLUGIN_ORDER if methods.get(k)]
    if installed_plugins:
        rows.append(("Plugins", f"{len(installed_plugins)} installed of {len(available)} available", "ok"))
    elif available:
        rows.append(("Plugins", f"none installed, {len(available)} available", "info"))
    else:
        rows.append(("Plugins", "none available on this system", "info"))

    # Windows plugin bridge.
    wv = core.windows_vst_status()
    if wv["wine"] and wv["yabridge"]:
        rows.append(("Windows VST", "Wine + yabridge ready", "ok"))
    elif wv["wine"] or wv["yabridge"]:
        rows.append(("Windows VST", "partly set up", "warn"))
    else:
        rows.append(("Windows VST", "not set up", "info"))

    # Audio environment: count the problems rather than list them here.
    findings = core.audio_diagnostics()
    problems = [f for f in findings if not f.ok]
    rt = next((f for f in findings if f.key == "rt-usable"), None)
    if not problems:
        rows.append(("Audio environment", "ready to record", "ok"))
    else:
        detail = "realtime OK" if (rt and rt.ok) else "realtime NOT available"
        rows.append(("Audio environment", f"{len(problems)} item(s) to fix, {detail}", "warn"))

    # Licence.
    rows.append(("Licence",
                 "installed" if core.license_installed() else "not installed",
                 "ok" if core.license_installed() else "warn"))

    # Backups.
    backups = core.list_backups()
    if backups:
        rows.append(("Backup", f"{len(backups)} available, newest {backups[0].get('created', '?')[:10]}", "ok"))
    else:
        rows.append(("Backup", "none yet", "info"))

    # Studio defaults and NIRUX Auto Color: file reads only.
    try:
        st = studio.status(VERSION)
        if not st["dirs"]:
            rows.append(("Studio defaults", "start REAPER once first", "info"))
        elif st["errors"]:
            rows.append(("Studio defaults", "left alone: " + "; ".join(st["errors"]), "warn"))
        elif st["pending"]:
            rows.append(("Studio defaults", f"version {st['defaults_version']} not applied yet", "warn"))
        else:
            rows.append(("Studio defaults", f"version {st['defaults_version']}, Auto Color installed", "ok"))
    except Exception:  # never let a status row break the screen
        pass

    rows.append(("Auto-update", auto or "off", "ok" if auto else "info"))
    return rows


def menu(distro: core.Distro) -> int:
    """The main screen: a status overview over a menu of actions."""
    while True:
        info = gather(distro)
        auto = autoupdate_enabled()
        rows = _status_rows(distro, info, auto)

        actions = [
            ("Complete setup", "setup"),
            ("Install / update REAPER, SWS, ReaPack", "all"),
            ("Install plugins", "plugins"),
            ("Themes", "theme-menu"),
            ("Set up Windows VST support", "windows-vst"),
            ("Check and optimise audio", "audio"),
            ("Studio defaults and track auto colour", "defaults"),
            ("Install licence", "license"),
            ("Backups", "backup-menu"),
            ("Refresh version info", "refresh"),
            ("Toggle auto-update", "toggle-auto"),
            ("Update reaper-suite itself", "self"),
            ("Quit", "quit"),
        ]

        choice = tui.status_screen(
            rows,
            title=f"reaper-suite {VERSION}",
            subtitle=f"{distro.pretty}  -  {core.cpu_arch()}",
            actions=[label for label, _ in actions],
        )
        if choice is None:
            return 0
        action = actions[choice][1]

        # Wrap each action so the status screen comes back refreshed, and so a
        # failure never drops out of the interface.
        try:
            if action in ("quit",):
                return 0
            if action == "setup":
                action_full_setup(distro)
            elif action == "all":
                action_install(distro, tools=list(TOOLS))
            elif action == "plugins":
                action_plugins_menu(distro)
            elif action == "theme-menu":
                action_theme_menu(distro)
            elif action == "windows-vst":
                action_windows_vst(distro)
            elif action == "audio":
                _audio_screen(distro)
            elif action == "defaults":
                action_defaults()
            elif action == "license":
                action_license(distro)
            elif action == "backup-menu":
                action_backup_menu()
            elif action == "refresh":
                core.cache_clear()
                tui.ok("Version cache cleared.")
            elif action == "toggle-auto":
                if auto:
                    disable_autoupdate()
                else:
                    enable_autoupdate(distro)
            elif action == "self":
                action_self_update()
        except KeyboardInterrupt:
            print()
        tui.pause()


def _audio_screen(distro: core.Distro) -> None:
    """The audio screen: a status list, then the fixable items."""
    findings = core.audio_diagnostics()
    laptop = core.is_laptop()
    model, cores = core.cpu_model()

    rows = [(f.label, f.detail, "ok" if f.ok else "warn") for f in findings]
    tui.status_screen(
        rows,
        title=f"Audio environment - {'laptop' if laptop else 'desktop'}",
        subtitle=f"{model} ({cores} threads)  -  governor {core.cpu_governor() or 'unknown'}",
        actions=["Back"],
    )

    problems = [f for f in findings if not f.ok]
    if not problems:
        tui.ok("Everything looks good - ready to record.")
        return

    # Show the manual hints, then the items we can fix.
    for f in problems:
        if f.hint and not f.fixable:
            print(f"  {tui.C.yellow('!')} {f.label}: {f.detail}")
            for line in f.hint.splitlines():
                print(f"      {tui.C.dim(line)}")

    fixable = [f for f in problems if f.fixable]
    print()
    if not fixable:
        tui.warn(f"{len(problems)} item(s) to fix by hand (see above).")
        return

    tui.info(f"{len(fixable)} item(s) reaper-suite can fix automatically:")
    for f in fixable:
        print(f"      - {f.label}: {f.action}")
    print()
    if not tui.confirm("Fix these now?", default=True):
        tui.info("Nothing changed. Run 'reaper-suite --audio-optimize' when you want to.")
        return

    done, failed = core.optimize_audio(distro)
    print()
    for line in done:
        tui.ok(line)
    for line in failed:
        tui.warn(f"could not: {line}")
    if done:
        tui.dim("Log out and back in (or reboot) for group and limits changes to take effect.")
        if any("governor" in d.lower() for d in done):
            tui.dim("New service installed: reboot once if the governor change does not show up.")
    elif not failed:
        tui.info("Nothing to change.")


def show_audio_checks(*, allow_fix: bool = True) -> None:
    """Plain audio diagnostics for the --audio flag and non-interactive runs."""
    findings = core.audio_diagnostics()
    laptop = core.is_laptop()
    model, cores = core.cpu_model()

    tui.header("Audio environment for REAPER")
    tui.kv("Machine", f"{model} ({cores} threads)")
    tui.kv("Type", "laptop" if laptop else "desktop")
    tui.kv("CPU governor", core.cpu_governor() or "unknown")
    print()

    problems = [f for f in findings if not f.ok]
    for f in findings:
        mark = tui.C.green("+") if f.ok else tui.C.yellow("!")
        print(f"  {mark} {f.label:<30} {f.detail}")

    for f in problems:
        if f.hint:
            for line in f.hint.splitlines():
                print(f"      {tui.C.dim(line)}")

    fixable = [f for f in problems if f.fixable]
    print()
    if not problems:
        tui.ok("Everything looks good - ready to record.")
        return
    if not fixable or not allow_fix:
        if fixable:
            tui.info(f"{len(fixable)} item(s) can be fixed automatically:")
            for f in fixable:
                print(f"      - {f.label}: {f.action}")
            tui.dim("Run 'reaper-suite --audio-optimize' to fix them.")
        else:
            tui.warn(f"{len(problems)} item(s) to fix by hand (see above).")
        return

    tui.info(f"{len(fixable)} item(s) reaper-suite can fix automatically:")
    for f in fixable:
        print(f"      - {f.label}: {f.action}")
    print()
    if not tui.confirm("Fix these now?", default=True):
        tui.info("Nothing changed. Run 'reaper-suite --audio-optimize' when you want to.")
        return

    distro = core.detect_distro()
    done, failed = core.optimize_audio(distro)
    print()
    for line in done:
        tui.ok(line)
    for line in failed:
        tui.warn(f"could not: {line}")
    if done:
        tui.dim("Log out and back in (or reboot) for group and limits changes to take effect.")
    elif not failed:
        tui.info("Nothing to change.")


def action_tune_status(*, json_out: bool = False) -> int:
    """The realtime tuning, without the network: for NIRUSETTINGS and NIRUX."""
    status = core.tune_status(VERSION)
    if json_out:
        import json
        print(json.dumps(status, indent=2))
        return 0
    rt = status["realtime"]
    tui.header("Realtime audio")
    via = {"limits": "yes, from the limits", "rtkit": "PipeWire only, through rtkit",
           "none": "no"}[rt["via"]]
    tui.kv("Realtime now", via)
    tui.kv("rtprio / memlock", f"{rt['rtprio']} / "
           f"{'unlimited' if rt['memlock_kib'] == -1 else str(rt['memlock_kib']) + ' KiB'}")
    print()
    for item in status["items"]:
        mark = tui.C.green("+") if item["ok"] else tui.C.yellow("!")
        print(f"  {mark} {item['label']:<30} {item['detail']}")
    print()
    if status["needs_relogin"]:
        tui.info("Log out and in once to get what is already set up.")
    if status["needs_reboot"]:
        tui.info("Restart the computer for the kernel options.")
    if any(i["fixable"] for i in status["items"]):
        tui.dim("Run 'reaper-suite --tune' to apply the tuning.")
    return 0


def action_tune(distro: core.Distro, *, yes: bool = False, kernel: bool = False,
                no_kernel: bool = False, json_out: bool = False) -> int:
    """Apply the realtime tuning. With --yes nothing is asked: sudo uses
    SUDO_ASKPASS when set (NIRUX), otherwise only a cached credential, and
    the bootloader is left alone unless --kernel is given."""
    interactive = not yes and sys.stdin.isatty()
    if interactive:
        tui.header("Realtime audio tuning")
        findings = [f for f in core.audio_diagnostics() if not f.ok and f.fixable]
        kernel_items = [f for f in findings if f.key in ("threadirqs", "preempt")]
        for f in findings:
            if f.key not in ("threadirqs", "preempt"):
                print(f"      - {f.label}: {f.action}")
        if not findings:
            tui.ok("Everything reaper-suite tunes is already in place.")
        if kernel_items and not no_kernel and not kernel:
            print()
            tui.info("The kernel options " + ", ".join(f.label.split(' (')[0] for f in kernel_items)
                     + " go into the bootloader (with a backup; put back if the update fails).")
            kernel = tui.confirm("Add them to the kernel command line too?", default=True)
    if no_kernel:
        kernel = False
    res = core.tune(distro, kernel=kernel, ops=core.SystemOps(interactive=interactive),
                    version=VERSION)
    if json_out:
        import json
        print(json.dumps({"ok": res.ok, "done": res.done, "failed": res.failed,
                          "skipped": res.skipped, "notes": res.notes,
                          "needs_relogin": res.needs_relogin,
                          "needs_reboot": res.needs_reboot,
                          "tuning_version": core.TUNING_VERSION}, indent=2))
        return 0 if res.ok else 1
    for line in res.done:
        tui.ok(line)
    for line in res.skipped:
        tui.dim(f"  {line}")
    for line in res.notes:
        tui.warn(line)
    for line in res.failed:
        tui.warn(f"could not: {line}")
    if res.needs_relogin:
        tui.info("Log out and back in once for the group and limits to take effect.")
    if res.needs_reboot:
        tui.info("Restart the computer for the kernel options.")
    if not res.done and res.ok:
        tui.ok("Realtime tuning already in place.")
    return 0 if res.ok else 1


# --------------------------------------------------------------------------
# Studio defaults and NIRUX Auto Color
# --------------------------------------------------------------------------

def action_defaults_status(*, json_out: bool = False) -> int:
    """Which studio defaults version each REAPER configuration has, offline."""
    st = studio.status(VERSION)
    if json_out:
        import json
        print(json.dumps(st, indent=2))
        return 0
    tui.header("REAPER studio defaults")
    tui.kv("Defaults version", str(st["defaults_version"]))
    tui.kv("REAPER running", "yes (defaults wait until it is closed)" if st["reaper_running"] else "no")
    if not st["dirs"]:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return 0
    for d in st["dirs"]:
        print()
        tui.kv("Configuration", d["path"])
        tui.kv("Applied", f"version {d['applied']}" if d["applied"] else "not yet")
        if d["error"]:
            tui.warn(f"left alone: {d['error']}")
        if d["pending"]:
            tui.kv("Pending", ", ".join(d["pending"]))
        tui.kv("NIRUX Auto Color", ("installed" if d["autocolor_installed"] else "not installed")
               + (", starts with REAPER" if d["autocolor_startup"] else ""))
        if d["sws_track_autocolor"] is not None:
            tui.kv("SWS track auto colour", "on" if d["sws_track_autocolor"] else "off")
    if st["pending"]:
        print()
        tui.dim("Run 'reaper-suite --defaults' to apply them.")
    return 0


def _print_defaults_result(res) -> None:
    for line in res.done:
        tui.ok(line)
    for line in res.failed:
        tui.warn(f"could not: {line}")
    if res.backups:
        tui.dim("Backups: " + ", ".join(sorted(set(res.backups))))


def action_defaults(*, yes: bool = False, json_out: bool = False) -> int:
    """Apply the studio defaults once per version, and install NIRUX Auto
    Color. Writes nothing while REAPER runs (exit 75) or before REAPER has
    a configuration (exit 76)."""
    interactive = not yes and sys.stdin.isatty()
    dirs = studio.resource_dirs()
    running = studio.reaper_running()
    if interactive:
        tui.header("REAPER studio defaults")
        if not dirs:
            tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once, close it, and run this again.")
            return studio.EXIT_NO_CONFIG
        state = studio.load_state()
        anything = False
        for rdir in dirs:
            plan = studio.plan_dir(rdir, state)
            lines = plan.describe()
            print()
            tui.kv("Configuration", str(rdir))
            if plan.applied:
                tui.kv("Applied", f"version {plan.applied}")
            if not lines:
                tui.dim("    nothing to change")
            for line in lines:
                print(f"      - {line}")
            anything = anything or bool(lines) or plan.due
            if plan.error:
                tui.warn(f"This configuration is left alone: {plan.error}")
        print()
        tui.dim("Each defaults version is applied once; what you change in REAPER afterwards stays.")
        if running:
            tui.warn("REAPER is running. Close it first: it rewrites reaper.ini when it exits.")
            return studio.EXIT_REAPER_RUNNING
        if not anything:
            tui.ok("Everything is already in place.")
            return 0
        if not tui.confirm("Apply these changes?", default=True):
            return 0
    res = studio.apply_defaults(dirs=dirs, running=running)
    if json_out:
        import json
        print(json.dumps({"ok": res.code == 0, "code": res.code, "done": res.done,
                          "failed": res.failed, "backups": res.backups,
                          "defaults_version": studio.DEFAULTS_VERSION}, indent=2))
        return res.code
    if res.code == studio.EXIT_REAPER_RUNNING:
        tui.warn("REAPER is running: nothing changed. Close REAPER and run this again.")
        return res.code
    if res.code == studio.EXIT_NO_CONFIG:
        tui.info("No REAPER configuration (reaper.ini) yet: nothing changed. Start REAPER once first.")
        return res.code
    _print_defaults_result(res)
    if res.code == 0:
        if not res.done:
            tui.ok(f"Studio defaults {studio.DEFAULTS_VERSION} already in place.")
        else:
            tui.ok(f"Studio defaults {studio.DEFAULTS_VERSION} applied. They take effect when REAPER starts.")
        # The studio keys come with the defaults (once per keys version).
        kres = keys.apply_keys(dirs=dirs, running=running)
        _print_keys_result(kres)
        if kres.code not in (0, keys.EXIT_REAPER_RUNNING, keys.EXIT_NO_CONFIG):
            return kres.code
    return res.code


def action_autocolor(*, refresh_only: bool = False) -> int:
    """Install (or, with refresh_only, update an installed) NIRUX Auto Color."""
    dirs = studio.resource_dirs()
    if not dirs:
        if not refresh_only:
            tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
            return studio.EXIT_NO_CONFIG
        return 0
    rc = 0
    for rdir in dirs:
        try:
            done = studio.install_autocolor(rdir, refresh_only=refresh_only)
        except OSError as exc:
            tui.warn(f"could not: {rdir}: {exc}")
            rc = 1
            continue
        if refresh_only:
            continue
        for line in done:
            tui.ok(f"{rdir}: {line}")
        if not done:
            tui.ok(f"{rdir}: NIRUX Auto Color already installed.")
    if not refresh_only and rc == 0:
        tui.dim("It starts with REAPER; restart REAPER if it is running.")
    return rc


def action_autocolor_remove() -> int:
    running = studio.reaper_running()
    rc = 0
    for rdir in studio.resource_dirs():
        try:
            for line in studio.remove_autocolor(rdir, running=running):
                tui.ok(f"{rdir}: {line}")
        except OSError as exc:
            tui.warn(f"could not: {rdir}: {exc}")
            rc = 1
    tui.dim("Track colours already set stay, and so do the studio defaults in reaper.ini.")
    return rc


# --------------------------------------------------------------------------
# Studio keys and the FCB1010 pedal layout
# --------------------------------------------------------------------------

def _print_keys_result(res) -> None:
    for line in res.done:
        tui.ok(line)
    for line in res.skipped:
        tui.warn(f"skipped: {line}")
    for line in res.failed:
        tui.warn(f"could not: {line}")
    if res.deferred:
        tui.info("REAPER is running: the studio keys wait until it is closed "
                 "(the next 'reaper-suite --keys' or 'nirux extras update' writes them).")
    if res.backups:
        tui.dim("Backups: " + ", ".join(sorted(set(res.backups))))


def action_keys_status(*, json_out: bool = False) -> int:
    st = keys.status(VERSION)
    if json_out:
        import json
        print(json.dumps(st, indent=2))
        return 0
    tui.header("REAPER studio keys")
    tui.kv("Keys version", str(st["keys_version"]))
    tui.kv("REAPER running", "yes (keys wait until it is closed)" if st["reaper_running"] else "no")
    if not st["dirs"]:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return 0
    for d in st["dirs"]:
        print()
        tui.kv("Configuration", d["path"])
        tui.kv("Applied", "off (reaper-suite --keys on)" if d["off"]
               else (f"version {d['applied']}" if d["applied"] else "not yet"))
        for line in keys.key_rows_text(d["keys"]):
            print(line)
        ped = d["pedal"]
        if ped["learned"]:
            tui.kv("FCB1010 pedal", "learned" + (", waits for REAPER to close" if ped["pending"] else ""))
        nk = d["nanok2"]
        tui.kv("nanoKONTROL2", "off (reaper-suite --nanok2 apply)" if nk["off"] else
               f"{nk['bindings_set']} of {nk['bindings_total']} controls set, MIDI input: {nk['input']}"
               " (reaper-suite --nanok2 status)")
    return 0


def action_keys(cmd: str, *, json_out: bool = False) -> int:
    cmd = (cmd or "apply").lower()
    if cmd == "status":
        return action_keys_status(json_out=json_out)
    if cmd not in ("apply", "on", "off"):
        tui.warn("Use --keys apply, --keys on, --keys off or --keys status.")
        return 2
    if cmd == "off":
        res = keys.keys_off()
    elif cmd == "on":
        res = keys.keys_on()
    else:
        res = keys.apply_keys()
    if json_out:
        import json
        print(json.dumps({"ok": res.code == 0, "code": res.code, "done": res.done, "skipped": res.skipped,
                          "failed": res.failed, "backups": res.backups, "deferred": res.deferred,
                          "keys_version": keys.KEYS_VERSION}, indent=2))
        return res.code
    if res.code == keys.EXIT_NO_CONFIG:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return res.code
    if res.code == keys.EXIT_REAPER_RUNNING:
        tui.warn("REAPER is running: nothing changed. Close REAPER and run this again "
                 "(REAPER rewrites reaper-kb.ini when it exits).")
        return res.code
    _print_keys_result(res)
    if res.code == 0:
        if cmd == "off":
            tui.ok("Studio keys off: only the lines reaper-suite added were removed.")
        elif not res.done:
            tui.ok(f"Studio keys {keys.KEYS_VERSION} in place.")
        else:
            tui.ok(f"Studio keys {keys.KEYS_VERSION} written. They work when REAPER starts.")
    return res.code


def action_nanok2_status(*, json_out: bool = False) -> int:
    import reapernanok2 as nk
    st = nk.status(VERSION)
    if json_out:
        import json
        print(json.dumps(st, indent=2))
        return 0
    tui.header("KORG nanoKONTROL2 in REAPER (NIRUNANOK2)")
    tui.kv("MIDI input", f"\"{st['device']}\", channel {st['channel']}")
    tui.kv("REAPER running", "yes (changes wait until it is closed)" if st["reaper_running"] else "no")
    tui.kv("Feedback file", (st["state_file"] or "no XDG_RUNTIME_DIR") +
           ("" if st["state_file_present"] else " (not there: service or REAPER not running)"))
    if not st["dirs"]:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return 0
    for d in st["dirs"]:
        print()
        tui.kv("Configuration", d["path"])
        if d["off"]:
            tui.kv("Layout", "off (reaper-suite --nanok2 apply turns it on)")
            continue
        tui.kv("Layout", f"{d['bindings_set']} of {d['bindings_total']} controls set"
               + ("" if d["applied"] else " (not applied yet)"))
        cw = max(len(r["control"]) for r in d["bindings"])
        aw = max(len(r["action"]) for r in d["bindings"])
        for r in d["bindings"]:
            if r["status"] != "set":
                print(f"      {r['control']:<{cw}}  {r['action']:<{aw}}  {r['status']}")
        tui.kv("Feedback script", "installed, starts with REAPER" if d["scripts"] and d["startup"] else "missing")
        inp = d["input"]
        tui.kv("MIDI input", f"{inp['status']}" + (f": {inp['device']} (#{inp['index']})" if inp["device"] else ""))
        if inp["status"] != "enabled":
            tui.dim("      " + inp["hint"])
    return 0


def action_nanok2(cmd: str, *, json_out: bool = False) -> int:
    import reapernanok2 as nk
    cmd = (cmd or "status").lower()
    if cmd == "status":
        return action_nanok2_status(json_out=json_out)
    if cmd not in ("apply", "off"):
        tui.warn("Use --nanok2 status, --nanok2 apply or --nanok2 off.")
        return 2
    res = nk.run(cmd)
    if json_out:
        import json
        print(json.dumps({"ok": res.code == 0, "code": res.code, "done": res.done, "skipped": res.skipped,
                          "failed": res.failed, "backups": res.backups, "deferred": res.deferred,
                          "layout_version": nk.NANOK2_VERSION}, indent=2))
        return res.code
    if res.code == keys.EXIT_NO_CONFIG:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return res.code
    if res.code == keys.EXIT_REAPER_RUNNING:
        tui.warn("REAPER is running: nothing changed. Close REAPER and run this again "
                 "(REAPER rewrites reaper-kb.ini and reaper.ini when it exits).")
        return res.code
    for line in res.done:
        tui.ok(line)
    for line in res.skipped:
        tui.warn(f"skipped: {line}")
    for line in res.failed:
        tui.warn(f"could not: {line}")
    if res.backups:
        tui.dim("Backups: " + ", ".join(sorted(set(res.backups))))
    if res.code == 0:
        if cmd == "off":
            tui.ok("nanoKONTROL2 off: its shortcuts, scripts, start block and MIDI input bits are gone.")
        else:
            tui.ok("nanoKONTROL2 layout in place. It works when REAPER starts.")
            for d in nk.status(VERSION)["dirs"]:
                if d["input"]["status"] != "enabled":
                    tui.info(f"{d['path']}: MIDI input {d['input']['hint']}")
    return res.code


def action_vault(cmd: str, *, json_out: bool = False) -> int:
    import json
    import reapervault as vault
    cmd = (cmd or "status").lower()
    if cmd == "status":
        st = vault.status(VERSION)
        if json_out:
            print(json.dumps(st, indent=2))
            return 0
        tui.header("NIRUVAULT in REAPER")
        tui.kv("niruvault", st["niruvault"] or "not installed (the script does nothing without it)")
        if not st["dirs"]:
            tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
            return 0
        for d in st["dirs"]:
            print()
            tui.kv("Configuration", d["path"])
            if d["off"]:
                tui.kv("Script", "off (reaper-suite --vault apply turns it on)")
            elif d["on"]:
                tui.kv("Script", "installed, starts with REAPER" + ("" if d["current"] else " (an update is due)"))
            else:
                tui.kv("Script", "not installed (reaper-suite --vault apply)")
        return 0
    if cmd not in ("apply", "off", "auto", "remove"):
        tui.warn("Use --vault status, --vault apply or --vault off.")
        return 2
    res = vault.run(cmd)
    if json_out:
        print(json.dumps({"ok": res.code == 0, "code": res.code, "done": res.done, "skipped": res.skipped,
                          "failed": res.failed, "vault_version": vault.VAULT_VERSION}, indent=2))
        return res.code
    if res.code == keys.EXIT_NO_CONFIG:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return res.code
    for line in res.done:
        tui.ok(line)
    for line in res.skipped:
        tui.dim(f"skipped: {line}")
    for line in res.failed:
        tui.warn(f"could not: {line}")
    if res.code == 0 and cmd == "off":
        tui.ok("NIRUVAULT off: the script and its start block are gone (from REAPER's next start).")
    elif res.code == 0 and cmd == "apply":
        tui.ok("NIRUVAULT script in place. It works from REAPER's next start.")
    return res.code


def action_audio_device(cmd: str, *, json_out: bool = False) -> int:
    """REAPER's ALSA device gone: switch to JACK (reaperdevice.py)."""
    import json
    try:
        import reaperdevice as dev
    except ImportError:
        # A self-update from an older version that has not fetched it yet.
        if (cmd or "").lower() == "launch":
            return 0
        tui.warn("reaperdevice.py is missing: run ./install.sh or reaper-suite --self-update again.")
        return 1
    cmd = (cmd or "status").lower()
    if cmd == "launch":
        # From the REAPER launcher: one line per switch, never a failure.
        try:
            res = dev.switch()
        except Exception as exc:  # noqa: BLE001 - REAPER must start anyway
            print(f"reaper-suite: audio device check failed: {exc}", file=sys.stderr)
            return 0
        for line in res.notices:
            print(line, file=sys.stderr)
            dev.notify(line)
        for line in res.failed:
            print(f"reaper-suite: could not: {line}", file=sys.stderr)
        return 0
    if cmd == "status":
        st = dev.status()
        if json_out:
            print(json.dumps(st, indent=2))
            return 0
        tui.header("REAPER's audio device")
        tui.kv("ALSA to JACK", "off (reaper-suite --audio-device on)" if st["off"]
               else "on: a gone ALSA device switches REAPER to JACK when it starts")
        iface = st["interface"]
        tui.kv("Interface", f"{iface['name']} ({iface['card']}): {iface['nch_in']} in, {iface['nch_out']} out"
               if iface else "none found (no USB card with inputs and outputs)")
        for name, state in st["launchers"].items():
            if state != "missing":
                tui.kv(f"Launcher {name}", {"on": "checks the device before REAPER starts",
                                            "off": "no check (reaper-suite --audio-device apply)",
                                            "outdated": "an older check (reaper-suite --audio-device apply)",
                                            "unsupported": "not a launcher this can change"}.get(state, state))
        if not st["dirs"]:
            tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        for d in st["dirs"]:
            print()
            tui.kv("Configuration", d["path"])
            if "error" in d:
                tui.warn(d["error"])
                continue
            devices = ", ".join(sorted(set(d["devices"].values()))) or "none named"
            words = {
                "jack": "JACK (PipeWire): nothing to do",
                "other": f"audio system {d['mode']}: not ALSA, nothing to do",
                "alsa-ok": f"ALSA, {devices}: connected",
                "unknown": f"ALSA, {devices}: not one card, left alone",
                "gone": f"ALSA, {' and '.join(d['missing'])} is GONE: switches to JACK at the next start "
                        "(or reaper-suite --audio-device apply)",
            }
            tui.kv("Audio", words.get(d["state"], d["state"]))
            if d["changes"]:
                tui.kv("Will set", ", ".join(f"{k}={v}" for k, v in d["changes"].items()))
        return 0
    if cmd in ("off", "on"):
        state = dev.load_state()
        state["off"] = cmd == "off"
        dev.save_state(state)
        if json_out:
            print(json.dumps({"ok": True, "off": cmd == "off"}))
        elif cmd == "off":
            tui.ok("ALSA to JACK off: REAPER keeps its ALSA device even when it is gone.")
        else:
            tui.ok("ALSA to JACK on: a gone ALSA device switches REAPER to JACK when it starts.")
        return 0
    if cmd not in ("apply", "auto", "remove"):
        tui.warn("Use --audio-device status, apply, off or on.")
        return 2
    done: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []
    try:
        if cmd == "remove":
            done += dev.remove_hooks()
        elif cmd == "apply" or not dev.is_off():
            done += dev.install_hooks()
    except OSError as exc:
        failed.append(str(exc))
    if cmd == "apply":
        res = dev.switch()
        done += res.notices
        skipped += res.skipped
        failed += res.failed
    if json_out:
        print(json.dumps({"ok": not failed, "done": done, "skipped": skipped, "failed": failed}, indent=2))
        return 1 if failed else 0
    for line in done:
        tui.ok(line)
    for line in skipped:
        tui.dim(f"skipped: {line}")
    for line in failed:
        tui.warn(f"could not: {line}")
    if cmd == "apply" and not done and not failed and not skipped:
        tui.ok("Nothing to change: REAPER's audio device is there (or REAPER uses JACK).")
    return 1 if failed else 0


def action_pedal_show(*, json_out: bool = False) -> int:
    dirs = keys.resource_dirs()
    if json_out:
        import json
        print(json.dumps([dict(keys.pedal_summary(d), path=str(d), control_inputs=keys.control_inputs(d))
                          for d in dirs], indent=2))
        return 0
    tui.header("FCB1010 pedal layout")
    if not dirs:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return 0
    for d in dirs:
        summ = keys.pedal_summary(d)
        print()
        tui.kv("Configuration", str(d))
        if summ["board"]:
            tui.kv("Board", summ["board"])
        for bank in sorted(keys.BANKS):
            print(f"    Bank {bank} \"{keys.BANKS[bank][0]}\"")
            for row in summ["rows"]:
                if row["slot"].startswith(f"{bank}:"):
                    sw = row["slot"].split(":")[1]
                    print(f"      {sw:>2}  {row['action']:<46} {row['midi'] or '-':<24} {row['status']}")
        print("    Expression pedals")
        for row in summ["rows"]:
            if row["slot"] in keys.PEDALS:
                print(f"      {row['slot']:>2}  {row['action']:<46} {row['midi'] or '-':<24} {row['status']}")
        if keys.control_inputs(d) is False:
            tui.warn("No MIDI input has 'Enable input for control messages' on. In REAPER: Preferences > "
                     "Audio > MIDI Inputs, right-click the board's input, Enable input for control messages.")
    return 0


def action_pedal(argv: list[str], *, json_out: bool = False, port: str | None = None,
                 yes: bool = False) -> int:
    cmd = (argv[0] if argv else "show").lower()
    rest = argv[1] if len(argv) > 1 else "all"
    if cmd == "show":
        return action_pedal_show(json_out=json_out)
    dirs = keys.resource_dirs()
    if not dirs:
        tui.info("No REAPER configuration (reaper.ini) yet: start REAPER once first.")
        return keys.EXIT_NO_CONFIG
    running = keys.reaper_running()
    if cmd == "reset":
        if running:
            tui.warn("REAPER is running: close it first (it rewrites reaper-kb.ini when it exits).")
            return keys.EXIT_REAPER_RUNNING
        rc = 0
        for d in dirs:
            res = keys.pedal_reset(d)
            _print_keys_result(res)
            rc = rc or res.code
        tui.ok("Pedal mapping removed; lines of yours it had replaced are back.")
        return rc
    if cmd == "apply":
        if running:
            tui.warn("REAPER is running: the pedal mapping waits until it is closed.")
            return keys.EXIT_REAPER_RUNNING
        for d in dirs:
            _print_keys_result(keys.apply_pedal(d))
        return 0
    if cmd != "learn":
        tui.warn("Use --pedal show, --pedal learn [0|1|exp|all], --pedal reset or --pedal apply.")
        return 2
    try:
        keys.learn_slots(rest)
    except ValueError as exc:
        tui.warn(str(exc))
        return 2
    import reaperalsa
    if not reaperalsa.available():
        tui.warn("No ALSA MIDI sequencer here (libasound or /dev/snd/seq is missing).")
        return 1
    port = port or os.environ.get("REAPER_SUITE_PEDAL_PORT") or None
    try:
        seq = reaperalsa.Sequencer("reaper-suite pedal learn", receive=True)
    except reaperalsa.AlsaError as exc:
        tui.warn(str(exc))
        return 1
    with seq:
        sources = seq.sources(port)
        if not sources:
            tui.warn("No MIDI source found" + (f" matching {port!r}" if port else "") +
                     ". Connect the FCB1010 (through its MIDI interface) and try again.")
            return 1
        for s in sources:
            seq.connect_from(s)
        tui.header("Learn the FCB1010 layout")
        tui.dim("Listening to: " + "; ".join(s.label for s in sources))
        tui.dim("Any firmware and any MIDI channel: each switch may send a Program Change, a CC or a note.")
        board = sources[0].label if len(sources) == 1 else ""
        result = keys.learn(rest, seq=seq, dirs=dirs, keyboard=keys.Keyboard(None if not yes else _NoInput()),
                            out=print, board=board)
    if not result["learned"]:
        tui.info("Nothing learned.")
        return 0
    tui.ok(f"Learned {len(result['learned'])} of the layout's controls.")
    if keys.reaper_running():
        tui.info("REAPER is running: the mapping is saved and written into REAPER when it is closed "
                 "(reaper-suite --pedal apply, --keys, or the next nirux extras update).")
        return 0
    for d in dirs:
        _print_keys_result(keys.apply_pedal(d))
    if any(keys.control_inputs(d) is False for d in dirs):
        tui.warn("Turn on 'Enable input for control messages' for the board's MIDI input in REAPER "
                 "(Preferences > Audio > MIDI Inputs), or REAPER ignores the board.")
    tui.dim("reaper-suite --pedal show lists the layout.")
    return 0


class _NoInput:
    def isatty(self):
        return False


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
                   help="back up settings and the current theme for this machine")
    p.add_argument("--backup-sections", metavar="LIST",
                   help="sections for --backup (settings,scripts,custom)")
    p.add_argument("--backup-note", metavar="TEXT", help="note to store with --backup")
    p.add_argument("--no-theme", action="store_true",
                   help="with --backup, skip the theme archive")
    p.add_argument("--backup-theme", action="store_true",
                   help="back up only the active theme")
    p.add_argument("--list-backups", action="store_true", help="list available backups")
    p.add_argument("--restore", metavar="ARCHIVE",
                   help="restore a backup archive (or 'latest')")
    p.add_argument("--restore-sections", metavar="LIST",
                   help="sections for --restore")
    p.add_argument("--shared-save", metavar="FILE", help="save portable UI/workflow settings")
    p.add_argument("--machine-save", metavar="FILE", help="save this machine's audio/MIDI settings")
    p.add_argument("--profile-preview", metavar="FILE", help="show profile changes without applying")
    p.add_argument("--profile-apply", metavar="FILE", help="apply a reviewed profile, with rollback copy")
    p.add_argument("--yes", action="store_true",
                   help="no questions: with --profile-apply, --tune or --defaults")
    p.add_argument("--tune", action="store_true",
                   help="apply the realtime audio tuning (idempotent; asks for sudo)")
    p.add_argument("--kernel", action="store_true",
                   help="with --tune --yes: also add threadirqs and preempt=full to the kernel cmdline")
    p.add_argument("--no-kernel", action="store_true",
                   help="with --tune: never touch the kernel cmdline")
    p.add_argument("--tune-status", action="store_true",
                   help="report the realtime tuning (offline; --json for machines)")
    p.add_argument("--defaults", action="store_true",
                   help="apply the REAPER studio defaults once per version and install "
                        "NIRUX Auto Color (--yes: no questions; exit 75 while REAPER runs)")
    p.add_argument("--defaults-status", action="store_true",
                   help="report the studio defaults (offline; --json for machines)")
    p.add_argument("--autocolor", action="store_true",
                   help="install or update NIRUX Auto Color in REAPER")
    p.add_argument("--autocolor-refresh", action="store_true",
                   help="update NIRUX Auto Color where it is installed (quiet)")
    p.add_argument("--autocolor-remove", action="store_true",
                   help="remove NIRUX Auto Color (track colours stay)")
    p.add_argument("--keys", metavar="CMD", nargs="?", const="apply",
                   help="studio keys: apply (default), on, off or status (offline; --json)")
    p.add_argument("--nanok2", metavar="CMD", nargs="?", const="status",
                   help="KORG nanoKONTROL2 layout: status (default; --json), apply or off")
    p.add_argument("--vault", metavar="CMD", nargs="?", const="status",
                   help="NIRUVAULT project sync script: status (default; --json), apply, off or auto")
    p.add_argument("--audio-device", metavar="CMD", nargs="?", const="status",
                   help="REAPER's ALSA device gone: switch to JACK. status (default; --json), "
                        "apply, off, on, launch (from the REAPER launcher)")
    p.add_argument("--pedal", metavar="CMD", nargs="+",
                   help="FCB1010 pedal layout: show, learn [0|1|exp|all], reset or apply")
    p.add_argument("--pedal-port", metavar="NAME",
                   help="with --pedal learn: only listen to MIDI ports whose name contains NAME")
    p.add_argument("--theme", metavar="NAME", nargs="?", const="noir",
                   help="build and install a theme: noir, noir-default, or auto")
    p.add_argument("--themes", action="store_true",
                   help="list the themes installed in REAPER")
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

    if args.shared_save:
        return action_profile_save("shared", args.shared_save)
    if args.machine_save:
        return action_profile_save("machine", args.machine_save)
    if args.profile_preview:
        try:
            _print_profile_plan(profiles.preview_profile(Path(args.profile_preview)))
            return 0
        except (OSError, ValueError, RuntimeError) as exc:
            tui.warn(str(exc)); return 1
    if args.profile_apply:
        return action_profile_apply(args.profile_apply, yes=args.yes)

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
    if args.tune_status:
        return action_tune_status(json_out=args.json)
    if args.keys:
        return action_keys(args.keys, json_out=args.json)
    if args.nanok2:
        return action_nanok2(args.nanok2, json_out=args.json)
    if args.vault:
        return action_vault(args.vault, json_out=args.json)
    if args.audio_device:
        return action_audio_device(args.audio_device, json_out=args.json)
    if args.pedal:
        return action_pedal(args.pedal, json_out=args.json, port=args.pedal_port, yes=args.yes)
    if args.defaults_status:
        return action_defaults_status(json_out=args.json)
    if args.defaults:
        return action_defaults(yes=args.yes, json_out=args.json)
    if args.autocolor_refresh:
        return action_autocolor(refresh_only=True)
    if args.autocolor:
        return action_autocolor()
    if args.autocolor_remove:
        return action_autocolor_remove()
    if args.tune:
        return action_tune(distro, yes=args.yes, kernel=args.kernel,
                           no_kernel=args.no_kernel, json_out=args.json)
    if args.audio_optimize:
        done, failed = core.optimize_audio(distro)
        for line in done:
            tui.ok(line)
        for line in failed:
            tui.warn(f"could not: {line}")
        if done:
            tui.dim("Log out and back in for group and limits changes to take effect.")
        elif not failed:
            tui.info("Nothing to fix.")
        return 0
    if args.list_backups:
        return action_list_backups()
    if args.backup:
        sections = None
        if args.backup_sections:
            sections = tuple(s.strip() for s in args.backup_sections.split(",") if s.strip())
        written = action_backup(sections=sections, note=args.backup_note or "",
                                theme=not args.no_theme)
        return 0 if written else 1
    if args.backup_theme:
        dest = core.create_theme_backup()
        if dest:
            tui.ok(f"Theme -> {dest}  ({_human_size(dest.stat().st_size)})")
            return 0
        tui.warn("No active theme found to back up.")
        return 1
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
                tui.warn(f"Unknown plugin(s): {', '.join(bad)}")
                return 2
        return action_plugins(distro, keys=keys)
    if args.windows_vst:
        return action_windows_vst(distro, wine_staging=args.wine_staging)
    if args.themes:
        return action_themes(distro)
    if args.theme is not None:
        return action_theme(distro, name=args.theme)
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
