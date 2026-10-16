# reaper-suite

Install and keep [REAPER](https://www.reaper.fm/), the
[SWS extension](https://www.sws-extension.org/) and
[ReaPack](https://reapack.com/) up to date on **Arch / Omarchy** (pacman),
**Debian / Ubuntu** (apt) and **Void Linux** (xbps).

This is a personal script written for my own machines. It is free to use, read
and change. There is no warranty; you run it at your own risk.

## What it does

- Finds the latest REAPER, SWS and ReaPack for your architecture.
- On Arch and Omarchy it uses the `extra` repository
  (`reaper`, `sws`, `reapack`) — no AUR, no compiling.
- On Debian and Void it installs the official upstream tarballs into
  `~/.local/opt/reaper`, because neither distro packages REAPER.
- Falls back to the official tarballs anywhere a package is missing, or when
  you pass `--tarball`.
- Installs your REAPER licence automatically when it can find one, and reminds
  you where to put it when it cannot.
- Writes a `.desktop` entry, an icon and a `~/.local/bin/reaper` shim for
  tarball installs, so REAPER shows up in the launcher and on `PATH`.
- Runs a short audio-environment check: realtime group, `rtprio` limits,
  JACK/PipeWire, ffmpeg and GTK3.
- Optionally checks for updates once a day, on its own.

## Install

```sh
git clone https://github.com/nirucon/reaper
cd reaper
./install.sh
```

Then run:

```sh
reaper-suite
```

If `~/.local/bin` is not on your `PATH`, add it:

```sh
export PATH="$HOME/.local/bin:$PATH"
```

## Commands

| Command | What it does |
| --- | --- |
| `reaper-suite` | The menu: install, update, licence, audio checks, settings |
| `reaper-suite --check` | Print installed and latest versions, change nothing |
| `reaper-suite --check --json` | The same, machine-readable |
| `reaper-suite --update` | Install or update everything |
| `reaper-suite --install reaper,sws` | Update only the named tools |
| `reaper-suite --tarball` | Force the official tarballs instead of packages |
| `reaper-suite --prefix DIR` | Where tarball installs go (default `~/.local/opt/reaper`) |
| `reaper-suite --license` | Show and install the REAPER licence |
| `reaper-suite --audio` | Run the audio-environment checks |
| `reaper-suite --backup` | Back up the REAPER configuration and themes |
| `reaper-suite --list-backups` | List available backups |
| `reaper-suite --restore latest` | Restore a backup (or a specific archive path) |
| `reaper-suite --autoupdate` | Quiet update run, for a timer |
| `reaper-suite --enable-autoupdate` | Turn on the daily update check |
| `reaper-suite --disable-autoupdate` | Turn it off |
| `reaper-suite --self-update` | Fetch the newest reaper-suite itself |
| `reaper-suite --clear-cache` | Forget the cached version lookups |

## How it works

The distro decides the method:

| Distro | REAPER | SWS | ReaPack |
| --- | --- | --- | --- |
| Arch / Omarchy | `pacman` (`extra`) | `pacman` (`extra`) | `pacman` (`extra`) |
| Debian / Ubuntu | official tarball | official tarball | Codeberg release |
| Void Linux | official tarball | official tarball | Codeberg release |

Fresh tarball installs are **portable**: REAPER, its extensions, its
configuration and the licence all live together under the prefix
(`~/.local/opt/reaper`), so nothing is scattered into `/opt` and no root is
needed. The previous tree is kept as a `.bak` during the swap, so a failed
update does not leave you without a working REAPER.

If a system install already exists — for example `/opt/REAPER`, created by
Cockos' own `install-reaper.sh` — the script **updates it in place** with `sudo`
rather than creating a second copy. Cockos installs like that keep their
configuration in `~/.config/REAPER`, and SWS, ReaPack and the licence go there
too. Pass `--prefix` to override the choice.

Version detection:

- REAPER — the official download page (`reaper.fm/download.php`).
- SWS — the GitHub releases API (`reaper-oss/sws`), with a page scrape fallback.
- ReaPack — the Codeberg releases API (`cfillion/reapack`), with a GitHub fallback.

Lookups are cached for six hours in `~/.cache/reaper-suite/`, so a machine that
is briefly offline still reports the last known versions.

## The licence

REAPER does not ship a licence file; you copy yours in yourself. The script
looks for `reaper-license.txt` (a file that starts with `:REAPER LICENSE` and
ends with `:END`) in this order:

1. `$REAPER_LICENSE` or `$REAPER_LICENSE_FILE`, if set.
2. `~/.config/reaper-suite/reaper-license.txt` — the drop-box for machines
   without Nextcloud. Copy your licence here once.
3. `~/Nextcloud/Licenser-koder/Reaper/reaper-license.txt` — synced machines.
4. Any `~/Nextcloud/*/Licenser-koder/Reaper/reaper-license.txt`.

When it finds one it installs it into the REAPER resource directory
(`<prefix>/reaper-license.txt` for tarball installs, `~/.config/REAPER/` for
package installs). When it does not, it tells you where to put one.

On a machine without Nextcloud, just run it once with the licence to hand:

```sh
mkdir -p ~/.config/reaper-suite
cp /path/to/reaper-license.txt ~/.config/reaper-suite/
reaper-suite --license
```

## Backup and restore

Your REAPER setup — preferences, key maps, presets, FX chains, track and project
templates, themes and scripts — can be archived and moved between machines.

- **Before every update** the script snapshots the configuration automatically
  (once a day), so a bad update can always be undone.
- **On demand** with `reaper-suite --backup`, from the menu, or on a schedule.
- **Restore** interactively from the menu, or with `reaper-suite --restore latest`.
  A safety snapshot of the current configuration is taken before anything is
  overwritten.

Backups are written as `reaper-config-<date>.tar.zst` (or `.tar.gz` where
`zstd` is not installed) to:

1. `~/Nextcloud/Backup/` when a Nextcloud folder exists — so backups travel
   between your machines on their own;
2. otherwise `~/.local/state/reaper-suite/backups/`.

Each archive carries a `manifest.json` recording the date, host, REAPER version
and which sections it holds. The newest 10 are kept; older ones are pruned.

You choose what goes in a backup, by section:

| Section | Contents |
| --- | --- |
| `settings` | `reaper.ini`, key maps, presets, FX chains, OSC, templates, menus |
| `themes` | `ColorThemes/` |
| `scripts` | `Scripts/` (ReaScript, JSFX and the like) |
| `custom` | Track icons and other personal resources under `Data/` |

Things REAPER rebuilds for you are left out on purpose: `UserPlugins` (SWS and
ReaPack are reinstalled by this tool), the ReaPack package index, and the 40 MB
`Data/toolbar_icons` that ship with REAPER.

```sh
reaper-suite --backup                              # everything personal
reaper-suite --backup --backup-sections settings,themes
reaper-suite --list-backups
reaper-suite --restore latest
reaper-suite --restore latest --restore-sections settings
```

## Auto-update

`reaper-suite --enable-autoupdate` installs a once-a-day check using whatever
the machine already has:

- a **systemd user timer** on Arch, Omarchy and Debian,
- a **cron entry** where cron is set up,
- a small supervised loop under **runit** on Void.

The daily run also updates the tool itself, so fixes and new behaviour arrive
without you opening the menu. On Arch and Omarchy the timer defers to `pacman`,
which is where REAPER actually comes from there.

## Requirements

- Python 3.10 or newer. Standard library only — nothing to `pip install`.
- No `curl` or `wget`; downloads use Python's own HTTP client.
- `sudo` or `doas` only when a package manager needs it, or when updating an
  existing system-wide install. Plain per-user tarball installs need neither.
  Set `SUDO_ASKPASS` for unattended runs where sudo would otherwise prompt.

## Notes on audio setup

`reaper-suite --audio` reports, but never changes, the audio environment. The
usual fixes it suggests:

```
# realtime priority for your audio group
sudo usermod -aG audio "$USER"          # then log out and back in

# /etc/security/limits.d/99-reaper.conf
@audio - rtprio 95
@audio - memlock unlimited
```

## Uninstall

```sh
reaper-suite --disable-autoupdate
rm -rf ~/.local/share/reaper-suite ~/.local/bin/reaper-suite \
       ~/.local/share/applications/reaper-suite.desktop \
       ~/.config/reaper-suite ~/.local/state/reaper-suite ~/.cache/reaper-suite
```

A tarball install is removed with `rm -rf ~/.local/opt/reaper`. A package
install is removed with your package manager (`pacman -Rns reaper sws reapack`).
Backups are yours to keep or remove from `~/Nextcloud/Backup/`.

## Licence

MIT. Do what you like with it.

REAPER is commercial software by Cockos Incorporated. SWS and ReaPack are
community projects. This tool only downloads and installs their official
releases; it does not include or redistribute them.
