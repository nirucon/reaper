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
  (`reaper`, `sws`, `reapack`): no AUR, no compiling.
- On Debian and Void it installs the official upstream tarballs into
  `~/.local/opt/reaper`, because neither distro packages REAPER.
- Falls back to the official tarballs anywhere a package is missing, or when
  you pass `--tarball`.
- Installs your REAPER licence automatically when it can find one, and reminds
  you where to put it when it cannot.
- Writes a `.desktop` entry, an icon and a `~/.local/bin/reaper` shim for
  tarball installs, so REAPER shows up in the launcher and on `PATH`.
- Checks and tunes the audio environment for realtime work on all three
  distros (`--tune`, see below).
- Optionally checks for updates once a day, on its own.

## Install

On NIRUX: `nirux extras install reaper-suite` (NIRUX then runs the realtime
tuning once per tuning version during its updates). Anywhere else:

```sh
git clone https://github.com/nirucon/reaper
cd reaper
./install.sh
```

Then run:

```sh
reaper-suite
```

That opens a full-screen status screen: what is installed and up to date, the
state of your plugins, Windows-VST bridge, audio environment, licence and
backups, with the actions listed underneath. Arrow keys move, Enter selects, `q`
quits. On a terminal that is not interactive (a timer, or piped output) the same
choices appear as a plain numbered list, so scripts keep working.

If `~/.local/bin` is not on your `PATH`, add it:

```sh
export PATH="$HOME/.local/bin:$PATH"
```

## Commands

| Command | What it does |
| --- | --- |
| `reaper-suite` | The status screen: overview and actions |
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
| `reaper-suite --shared-save FILE` | Save shared UI and workflow settings |
| `reaper-suite --machine-save FILE` | Save this computer's audio and MIDI profile |
| `reaper-suite --profile-preview FILE` | Preview a profile without changing REAPER |
| `reaper-suite --profile-apply FILE` | Preview and apply a profile with a rollback copy |
| `reaper-suite --plugins` | Install the plugin collection |
| `reaper-suite --plugins surge-xt,lsp` | Install named plugins only |
| `reaper-suite --plugins-list` | Show plugin availability and status |
| `reaper-suite --windows-vst` | Set up Wine + yabridge for Windows plugins |
| `reaper-suite --windows-vst-status` | Report the Windows-plugin setup |
| `reaper-suite --theme noir` | Build and install the Niru Noir theme |
| `reaper-suite --themes` | List the themes installed in REAPER |
| `reaper-suite --audio` | Diagnose the audio environment |
| `reaper-suite --audio-optimize` | Apply the audio optimisations (asks first) |
| `reaper-suite --tune` | Apply the realtime tuning (`--yes`: no questions; `--kernel`: kernel options too) |
| `reaper-suite --tune-status` | The realtime tuning status, offline (`--json` for programs) |
| `reaper-suite --setup` | Full guided setup: everything above, step by step |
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

If a system install already exists (for example `/opt/REAPER`, created by
Cockos' own `install-reaper.sh`), the script **updates it in place** with `sudo`
rather than creating a second copy. Cockos installs like that keep their
configuration in `~/.config/REAPER`, and SWS, ReaPack and the licence go there
too. Pass `--prefix` to override the choice.

Version detection:

- REAPER: the official download page (`reaper.fm/download.php`).
- SWS: the GitHub releases API (`reaper-oss/sws`), with a page scrape fallback.
- ReaPack: the Codeberg releases API (`cfillion/reapack`), with a GitHub fallback.

Lookups are cached for six hours in `~/.cache/reaper-suite/`, so a machine that
is briefly offline still reports the last known versions.

## The licence

REAPER does not ship a licence file; you copy yours in yourself. The script
looks for `reaper-license.txt` (a file that starts with `:REAPER LICENSE` and
ends with `:END`) in this order:

1. `$REAPER_LICENSE` or `$REAPER_LICENSE_FILE`, if set.
2. `~/.config/reaper-suite/reaper-license.txt`: the drop-box for machines
   without Nextcloud. Copy your licence here once.
3. `~/Nextcloud/Licenser-koder/Reaper/reaper-license.txt`: synced machines.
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

## Shared setup and machine profiles

Close REAPER before saving or applying profiles. A shared profile contains the
selected theme, shortcuts, menus, mouse settings, selected layout/workflow and
home-relative project paths. It never transfers audio-device settings. A machine
profile contains audio and MIDI device settings and channel aliases. It can only
be applied on the computer whose hostname matches the source. Neither profile
installs plugins, restores projects, or transfers arbitrary scripts and templates.

For example, use the synced folder of your choice:

```sh
reaper-suite --shared-save ~/Nextcloud/Backup/REAPER-shared/setup.json
reaper-suite --machine-save ~/Nextcloud/Backup/othala/audio.json
reaper-suite --profile-preview ~/Nextcloud/Backup/REAPER-shared/setup.json
reaper-suite --profile-apply ~/Nextcloud/Backup/REAPER-shared/setup.json
```

Saving refuses to overwrite an existing profile. Applying asks for confirmation;
automation may use `--yes` after reviewing `--profile-preview`. Each apply makes
a private rollback copy under `~/.local/state/reaper-suite/profile-rollbacks/`.
Missing keys are left untouched and an unavailable sound device is not replaced
with a different device. Audio profiles include REAPER's device selection and
MIDI mappings, not external PipeWire configuration, plugin state or project
routing. Keep the existing full backups for disaster recovery.

## Plugins

A curated set of free, well-regarded Linux plugins is built in. Availability
depends on the distro, and the tool always prefers a distro package:

| Plugin | Kind | Arch/Omarchy | Debian | Void |
| --- | --- | --- | --- | --- |
| Surge XT | synth | package | upstream release | upstream release |
| Cardinal | modular rack | package | upstream release | upstream release |
| Dexed | FM synth | package | upstream release | upstream release |
| Helm | synth | package | no | no |
| LSP Plugins | studio effects | package | package | upstream release |
| Calf Studio Gear | effects | package | no | no |
| ZamPlugins | amp sims | package | package | no |
| x42 Plugins | drums/meters | package | package | no |
| Dragonfly Reverb | reverb | package | package | no |

Upstream releases install into `~/.local/lib/{vst3,lv2,clap}`, which REAPER
scans automatically. Nothing is installed unless you ask for it.

```sh
reaper-suite --plugins              # everything available
reaper-suite --plugins surge-xt,lsp # just these
reaper-suite --plugins-list         # what would happen where
```

Vital is not included: it is distributed only through vital.audio with a
per-download token, so it cannot be fetched reliably. Install it by hand if you
want it.

## Windows plugins (yabridge)

Windows VST2, VST3 and CLAP plugins can run inside native REAPER through
[yabridge](https://github.com/robbert-vdh/yabridge), which the tool installs
from its prebuilt release (nothing is compiled) alongside Wine.

```sh
reaper-suite --windows-vst          # Wine + yabridge + configure + sync
reaper-suite --windows-vst-status   # what is set up
```

The setup adds the usual Wine plugin folders to `yabridgectl` and runs
`yabridgectl sync`, which writes the bridge files REAPER then picks up. The
routine afterwards is the normal yabridge one:

1. Run a plugin's Windows installer with Wine.
2. Run `yabridgectl sync`.
3. Start REAPER: the plugin appears under VST or VST3.

On Arch all of this comes from packages (`wine`, `yabridge`, `yabridgectl`). On
Debian and Void, Wine comes from the package manager and yabridge from its
release.

## Audio optimisation and realtime

`reaper-suite --audio` (or `--tune-status`) checks everything that decides
whether a recording runs glitch-free, and `reaper-suite --tune` applies the
fixes. `--audio-optimize`, the menu and `--setup` do the same after asking.
Every system file it changes gets a `.bak` first, and a second run changes
nothing: the tuning is idempotent.

It checks and, where it can, fixes:

| Check | What it does |
| --- | --- |
| Realtime group | adds you to `audio` (and `realtime` where it exists; on Arch it installs `realtime-privileges`, which creates it) |
| rtprio / memlock / nice | writes `99-reaper-suite.conf` under `limits.d` (rtprio 95, memlock unlimited, nice -19 for `@audio` and `@realtime`) unless a rule for your groups already grants them |
| pam_limits at login | checks that the login services (greetd, login, lightdm, sddm, following their includes) run `pam_limits`, without which the limits do nothing; PAM is reported, never changed |
| Duplicate limits | reports overlapping rules so you can tidy them |
| rtkit | installs RealtimeKit when it is missing: PipeWire's fallback for realtime without limits |
| PipeWire realtime thread | whether PipeWire's data loop really runs with realtime priority now |
| PipeWire profile | writes `~/.config/pipewire/pipewire.conf.d/99-reaper-daw.conf` when you have no profile of your own: 48 kHz, 44.1 to 96 kHz allowed, minimum quantum 32, default quantum 1024 (see below) |
| CPU governor | left to power-profiles-daemon or tuned when installed (NIRUWM's studio mode selects `performance` while it is on); otherwise a small service sets `performance` only while REAPER runs and puts the previous governor back. An existing governor service is left alone |
| vm.swappiness | sets 10 so the system is less eager to swap |
| USB audio awake | a udev rule keeps USB audio interfaces (USB audio class) out of autosuspend, and the ones plugged in now are switched at once |
| threadirqs, preempt=full | kernel cmdline options, only with `--kernel` or after you say yes in a terminal (see below) |
| Realtime usable now | the summary: does this session get realtime scheduling right now? |

"Realtime usable now" looks at what REAPER really gets: the `RLIMIT_RTPRIO`
and `RLIMIT_MEMLOCK` of your session (a program started from the launcher has
the same), whether rtkit runs, and whether PipeWire's data thread runs with
`SCHED_FIFO`. With rtkit alone PipeWire gets realtime but REAPER's own audio
threads (ALSA, or its JACK threads) do not, so the limits are what counts.

The PipeWire profile keeps PipeWire's own default quantum (1024) so a machine
that is not recording keeps its battery life and wakes up less. The small
buffer is only forced while you work: NIRUWM's studio mode sets
`clock.force-quantum` (256 by default) while it is on and puts it back
afterwards, and REAPER in JACK mode asks for its own buffer size. The profile
that reaper-suite 1.0 wrote (quantum 256 all the time) is replaced; a profile
of your own is never touched.

### Unattended: `--tune --yes`

```sh
reaper-suite --tune                 # in a terminal: shows the plan, asks for sudo
reaper-suite --tune --yes           # no questions, never touches the bootloader
reaper-suite --tune --yes --kernel  # no questions, kernel options included
reaper-suite --tune --yes --json    # the result as JSON (exit 1 when something failed)
reaper-suite --tune-status --json   # the status, offline, for NIRUSETTINGS and NIRUX
```

With `--yes` nothing is asked. Root work uses `sudo -A` when `SUDO_ASKPASS`
is set (that is how NIRUX hands over the password it already holds, so the
password is never in an argument or a log), otherwise only `sudo -n`. Whether
sudo works is checked once before any change, so a missing password costs one
attempt and not one per file. When it fails nothing is changed and the run
reports it (exit 1). `reaper-suite --check --json` carries the same status
under `tuning`. A successful run is recorded in
`~/.local/state/reaper-suite/tuning.json` with its `tuning_version`; NIRUX runs
the tuning again only when that version grows.

### The kernel options

`threadirqs` and `preempt=full` go into the bootloader configuration (GRUB's
`/etc/default/grub` plus `update-grub`, or systemd-boot's entries and
`/etc/kernel/cmdline`). Both are plain kernel parameters that a kernel without
the feature ignores, and `preempt=full` is only offered on a kernel built with
dynamic preemption. The file is backed up first, and when `update-grub` fails
the old file is put back, so the boot menu is never left half written. Another
bootloader (Limine, rEFInd, an EFI stub) is reported, never changed.
They are added only with `--kernel`, after a yes in a terminal, or by the
interactive `--audio-optimize`; `--tune --yes` alone (what NIRUX runs during
an update) never touches the bootloader.

### What needs a log out or a restart

- Group and limits changes: log out and back in once (pam_limits applies them
  at login, and PipeWire then starts with realtime rights).
- A new PipeWire profile: log out and in, or restart PipeWire.
- Kernel options: a restart.
- A new runit service on Void (the governor service, only without
  power-profiles-daemon): runsvdir picks it up within seconds, at the latest
  after a restart.

`--tune-status` says which of these is pending (`needs_relogin`,
`needs_reboot` in the JSON).

### Per distro

| | Arch / Omarchy | Debian 13 | Void |
| --- | --- | --- | --- |
| Group | `realtime` (from `realtime-privileges`) and `audio` | `audio` | `audio` (there is no `realtime` group) |
| Limits | `limits.d` via pam_limits (`system-auth`) | `limits.d` via pam_limits (`login`, which greetd includes) | `limits.d` via pam_limits (`system-auth`, through `system-login`) |
| rtkit | `rtkit` package | `rtkit` package | `rtkit` package (D-Bus activated) |
| Governor | power-profiles-daemon, else a systemd service | power-profiles-daemon, else a systemd service | power-profiles-daemon, else a runit service |
| Bootloader | GRUB or systemd-boot | GRUB | GRUB |

## Backup and restore

Your REAPER setup can be archived and moved between machines. Backups are
organised **per machine**, so a restore always knows which computer a backup
came from and which theme was active on it:

```
~/Nextcloud/Backup/
├── othala/
│   ├── reaper-settings-2026-10-16.zip          settings, scripts, assets
│   └── theme-Reapertips_Theme-2026-10-16.zip   the theme in use there
└── studio/
    ├── reaper-settings-2026-10-16.zip
    └── theme-Nirucon_1.2.4-only-darker-buttons-2026-10-16.zip
```

Each run writes up to two plain **`.zip`** archives, easy to open in any file
manager, no special tooling:

- **`reaper-settings-<date>.zip`**: preferences, key maps, presets, FX chains,
  OSC, templates, menus, `Scripts/` and your personal assets under `Data/`.
- **`theme-<name>-<date>.zip`**: only the colour theme REAPER is currently
  using, named after it (read from `reaper.ini`).

Both carry a `manifest.json` recording the date, host, REAPER version and which
sections the archive holds. The newest 10 of each are kept; older ones are
pruned. Where they go:

1. `~/Nextcloud/<Backup>/<host>/` when a Nextcloud folder exists, so backups
   travel between your machines on their own;
2. otherwise `~/.local/state/reaper-suite/backups/<host>/`.

Two things happen automatically, so you rarely need to think about it:

- **Before every update** the script snapshots the settings (once a day), so a
  bad update can always be undone.
- **A safety zip of the current settings is taken before any restore.**

### Restoring

From the menu (**Backups → Restore from a backup**), or:

```sh
reaper-suite --restore latest                          # newest for this machine
reaper-suite --restore latest --restore-sections settings
reaper-suite --restore ~/Nextcloud/Backup/othala/theme-Reapertips_Theme-2026-10-16.zip
```

When the archive comes from a **different machine**, you are told so and asked to
confirm, because its settings may name another audio device or file paths. A
theme restore drops the file into `ColorThemes/`; pick it in
**Options → Themes** in REAPER.

### Choosing what is backed up

| Section | Contents |
| --- | --- |
| `settings` | `reaper.ini` (incl. audio device), key maps, presets, FX chains, OSC, templates, menus |
| `scripts` | `Scripts/` (ReaScript, JSFX and the like) |
| `custom` | Track icons and other personal resources under `Data/` |

Themes are handled by their own archive rather than a section. Things REAPER
rebuilds for you are left out on purpose: `UserPlugins` (SWS and ReaPack are
reinstalled by this tool), the ReaPack package index, and the 40 MB
`Data/toolbar_icons` that ship with REAPER.

```sh
reaper-suite --backup                              # settings + active theme
reaper-suite --backup --no-theme                   # settings only
reaper-suite --backup --backup-sections settings,scripts
reaper-suite --backup-theme                        # active theme only
reaper-suite --list-backups                        # grouped per machine
```

## Themes (Niru Noir)

A dark, stripped-down theme that stays readable: near-black, one restrained
accent, and text contrast that is measured rather than eyeballed. Two variants
share one palette:

| Variant | Built on | Best for |
| --- | --- | --- |
| `noir` | the Reapertips theme | the sharper, HiDPI version |
| `noir-default` | REAPER's stock Default 7.0 | no extra theme needed |
| `auto` | Reapertips if present, else Default | the safe default |

```sh
reaper-suite --theme auto           # pick the base automatically
reaper-suite --theme noir           # build on Reapertips
reaper-suite --theme noir-default   # build on the stock theme
reaper-suite --themes               # list what is installed
```

The generator lives in [nirureaper-noir](https://github.com/nirucon/nirureaper-noir)
and is fetched at build time. It reads a theme you already have and writes a new
one; no theme artwork is redistributed. You are offered the switch to it at the
end, and it is captured by `--backup` like any other theme.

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

- Python 3.10 or newer. Standard library only, nothing to `pip install`.
- No `curl` or `wget`; downloads use Python's own HTTP client.
- `sudo` or `doas` only when a package manager needs it, or when updating an
  existing system-wide install. Plain per-user tarball installs need neither.
  Set `SUDO_ASKPASS` for unattended runs where sudo would otherwise prompt.

## Notes on audio setup

`reaper-suite --audio` and `--tune-status` report, but never change, the audio
environment. By hand, the core of the realtime fix is:

```
# realtime priority for your audio group
sudo usermod -aG audio "$USER"          # then log out and back in

# /etc/security/limits.d/99-reaper-suite.conf
@audio - rtprio 95
@audio - memlock unlimited
```

## Uninstall

`./uninstall.sh` (or `nirux extras uninstall reaper-suite`) removes the command, its
modules, the menu entry and the daily check; `--purge` also removes
reaper-suite's own settings, state and cache. By hand:

```sh
reaper-suite --disable-autoupdate
rm -rf ~/.local/share/reaper-suite ~/.local/bin/reaper-suite \
       ~/.local/share/applications/reaper-suite.desktop \
       ~/.config/reaper-suite ~/.local/state/reaper-suite ~/.cache/reaper-suite
```

The system tuning stays until you remove it: `sudo rm
/etc/security/limits.d/99-reaper-suite.conf /etc/sysctl.d/99-reaper-suite.conf
/etc/udev/rules.d/90-reaper-suite-usb-audio.rules`, plus
`reaper-performance.service` (systemd) or `/etc/sv/reaper-governor` and its
`/var/service` link (Void) with `/usr/local/libexec/reaper-suite-governor`
when the governor service was installed, and the two kernel options in
`/etc/default/grub` (a `.bak` of the original is next to it).

A tarball install is removed with `rm -rf ~/.local/opt/reaper`. A package
install is removed with your package manager (`pacman -Rns reaper sws reapack`).
Backups are yours to keep or remove from `~/Nextcloud/Backup/`.

## Licence

MIT. Do what you like with it.

REAPER is commercial software by Cockos Incorporated. SWS and ReaPack are
community projects. This tool only downloads and installs their official
releases; it does not include or redistribute them.
