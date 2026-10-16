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
            ("Install / update everything", "all"),
            ("Choose what to install", "choose"),
            ("Backup inställningar och teman", "backup"),
            ("Återställ från backup", "restore"),
            ("Visa backuper", "list-backups"),
            ("Install the licence", "license"),
            ("Audio environment checks", "audio"),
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
        if action == "all":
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


def show_audio_checks() -> None:
    tui.header("Audio environment")
    for check in core.audio_checks():
        mark = tui.C.green("✓") if check.ok else tui.C.yellow("!")
        print(f"  {mark} {check.name:<18} {check.detail}")
        if not check.ok and check.hint:
            for line in check.hint.splitlines():
                print(f"      {tui.C.dim(line)}")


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
        show_audio_checks()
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
