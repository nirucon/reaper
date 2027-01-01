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
- Sets a few studio defaults in REAPER once: a project folder layout under
  `~/Music/Reaper-projects` (one folder per song with `Audio`, `Renders` and
  `Backups`), no looping of new MIDI and imported items, auto-save every 5
  minutes, recordings as 24-bit WAV. It also installs NIRUX Auto Color, which
  colours tracks by a short name prefix (`--defaults`, see below).
- Optionally checks for updates once a day, on its own.

## Install

On NIRUX: `nirux extras install reaper-suite` (NIRUX then runs the realtime
tuning once per tuning version, and the studio defaults once per defaults
version, during its updates). Anywhere else:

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
| `reaper-suite --defaults` | Apply the REAPER studio defaults and install NIRUX Auto Color (`--yes`: no questions) |
| `reaper-suite --defaults-status` | Which studio defaults are applied, offline (`--json` for programs) |
| `reaper-suite --keys` | Write the studio keys into `reaper-kb.ini` (once per keys version) |
| `reaper-suite --keys status` | Which studio keys are set or skipped, offline (`--json` for programs) |
| `reaper-suite --keys off` / `on` | Remove exactly the lines the studio keys added / put them back |
| `reaper-suite --pedal learn [0\|1\|exp]` | Learn the FCB1010 layout from the board, switch by switch |
| `reaper-suite --pedal show` | The learned FCB1010 layout and its state in REAPER |
| `reaper-suite --pedal reset` | Remove the learned pedal bindings (yours come back) |
| `reaper-suite --nanok2` | The KORG nanoKONTROL2 layout and MIDI input, offline (`--json` for programs) |
| `reaper-suite --nanok2 apply` / `off` | Write the nanoKONTROL2 layout now / remove exactly what it added |
| `reaper-suite --vault` | The NIRUVAULT script: installed or not, niruvault found or not (`--json` for programs) |
| `reaper-suite --vault apply` / `off` | Install the NIRUVAULT script now / remove it and keep it out |
| `reaper-suite --audio-device` | REAPER's ALSA device: there, gone (switches to JACK at the next start) or not ALSA; the connected interface's channels (`--json` for programs) |
| `reaper-suite --audio-device apply` / `off` / `on` | Put the check in the REAPER launcher and switch a gone ALSA device to JACK now / never switch / switch again |
| `reaper-suite --autocolor` | Install or update NIRUX Auto Color only |
| `reaper-suite --autocolor-remove` | Remove NIRUX Auto Color (the colours on your tracks stay) |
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

## Studio defaults and NIRUX Auto Color

```sh
reaper-suite --defaults                   # in a terminal: shows every change, then asks
reaper-suite --defaults --yes             # no questions (what NIRUX runs)
reaper-suite --defaults-status --json     # applied version, what is pending, REAPER running
```

`--defaults` does two things in every REAPER configuration it finds
(`~/.config/REAPER` for packages and `/opt` installs, `~/.local/opt/reaper`
for the portable tarball install, both when both have a `reaper.ini`):

1. It writes the studio defaults into `reaper.ini`, once per defaults version.
2. It installs NIRUX Auto Color into `Scripts/NIRUX/` and starts it with REAPER.

### The defaults (version 3)

REAPER rewrites `reaper.ini` when it exits, so the defaults are only written
while REAPER is closed. With REAPER running, `--defaults --yes` writes nothing
at all and exits with **75**, so a program can try again later; with no
`reaper.ini` yet (REAPER never started) it exits with **76**. 0 means applied
(or nothing left to do), 1 that something failed: for example a `reaper.ini`
without a main section, which is then left completely alone.

The project folder layout:

```
~/Music/Reaper-projects/          where REAPER proposes to save a new project
├── SONG/                         one folder per song, made when you save
│   ├── SONG.RPP
│   ├── Audio/                    recordings, and imported files are copied here
│   ├── Renders/                  rendered mixes
│   └── Backups/                  timestamped .rpp-bak files and auto-saves
├── _Peaks/                       waveform cache (peak files) of all projects
└── _Unsaved/                     recordings made before a project is saved
```

`--defaults` creates `_Peaks` and `_Unsaved` when they are missing. `~` is
your home directory, written out in full into `reaper.ini`.

| Setting | `reaper.ini` key | Change |
| --- | --- | --- |
| Default path to save new projects | `defsavepath` | `~/Music/Reaper-projects` |
| "Create subdirectory for project" ticked in Save As | `saveFlags` | set bit 1 |
| Recordings into the project's `Audio` folder | `projdefrecpath` | `Audio` |
| Imported media copied into that folder | `copyimpmedia` | set bit 1 (REAPER's default) |
| Renders into the project's `Renders` folder | `defrenderpath` | `Renders` |
| Timestamped `.rpp-bak` backups | `saveopts` | set bits 1 and 16 |
| ... in the project's `Backups` folder | `saveopts` | set bit 4096 |
| ... instead of one large `.rpp-bak` with every version | `saveundostatesproj` | clear bit 512 |
| Auto-save to a timestamped file in an extra folder | `saveopts` | set bit 8 |
| ... which is `Backups` in the project folder | `autosavedir` | `Backups` |
| No second auto-save into `AutoSaves/` | `saveopts` | clear bits 4 and 8192 |
| Auto-save every 5 minutes | `autosaveint` | `5` |
| Peak files in one folder | `altpeaks`, `altpeakspath` | set bit 1, `~/Music/Reaper-projects/_Peaks` |
| Recording path while a project is unsaved | `defrecpath` | `~/Music/Reaper-projects/_Unsaved` |
| Loop source off for new MIDI items | `loopnewitems` | clear bit 2 |
| Loop source off for new imported items | `loopnewitems` | clear bit 4 |
| Recording format WAV 24-bit, nothing else | `reccfg` (and `reccfg_sz`) | `65766177180001CC` (and `7`) |
| SWS auto colour for tracks off | `AutoColorEnable` in `sws-autocoloricon.ini` | `0` |
| Pre-roll before recording on (version 3) | `preroll` | set bit 2 |
| Pre-roll before playback stays off (version 3) | `preroll` | clear bit 1 |
| Pre-roll length 2 measures (version 3) | `prerollmeas` | `2` (REAPER's default; absent counts as 2) |

Bit fields change bit by bit: the other bits of `loopnewitems`, `saveopts`,
`altpeaks`, `copyimpmedia` and `saveFlags` stay. A key with a value (a path,
`autosaveint`) gets the value in the table, also when you had another one
(this is the layout the defaults are for); it is written once per defaults
version, so a later change of yours stays. REAPER leaves out keys that have
their default value, so a missing key counts as REAPER's own default
(`loopnewitems` 14, `saveopts` 12977, `autosaveint` 15, `projdefrecpath`
`Media`, `copyimpmedia` 1, `altpeaks` 4, `saveFlags` 0, `reccfg` WAV 24-bit).
The media path and the recording format are project settings: they apply to
new projects, and an existing project keeps its own. The SWS edit leaves the
marker and region auto colouring and all your SWS rules alone.

**How `reaper.ini` is kept safe.** Before anything is written, `reaper.ini` is
copied to `reaper.ini.reaper-suite-defaults-v3.bak` (and
`sws-autocoloricon.ini` the same way). Section names are matched the way
REAPER matches them, without regard to case: the portable tarball writes
`[reaper]`, packages write `[REAPER]`, and both are the main section. No
section is ever added. The new file is then checked against the old one: the
same sections in the same number, no section or key twice, and every line of
the old file still there except the keys in the table. If any check fails,
nothing is written, the configuration is not marked as done, and the reason
is shown (also as `error` in `--defaults-status --json`).

How the keys were found: in an isolated REAPER 7.86 (portable, fresh
`reaper.ini`, a fake home directory, no personal configuration), each
preference was changed in REAPER's own Preferences window and Save As dialog
and the resulting `reaper.ini` diffed. Then the defaults were written by
reaper-suite and checked by what REAPER does: Save As opens in
`~/Music/Reaper-projects` with "Create subdirectory for project" ticked and
makes `SONG/SONG.RPP`; an imported WAV is copied to `SONG/Audio/`, a
recording lands there too; a render with the default settings lands in
`SONG/Renders/`; the timestamped `.rpp-bak` files and the auto-save land in
`SONG/Backups/` (a relative `autosavedir` is relative to the project folder),
with no `AutoSaves/` folder; peak files go to `_Peaks`, and a recording in a
project that was never saved goes to `_Unsaved`. Last, a `reaper.ini`
that REAPER itself wrote (lowercase `[reaper]`, with an audio device, a MIDI
input, `linux_audio_*` settings and paths) went through `--defaults --yes`
and a REAPER start and clean quit: every one of those settings was still
there, and REAPER reported the new values.

**Once means once.** The applied version is recorded per configuration in
`~/.local/state/reaper-suite/studio-defaults.json`. When you change one of
these settings in REAPER afterwards, no later run puts it back. A later
defaults version only applies the keys that are new in it. Version 1 (1.2.0)
could damage `reaper.ini` (see the changelog), so every setting is new in
version 2 and a configuration that had version 1 gets the full set once.
Version 3 (1.6.0) only adds the pre-roll, so a configuration with version 2
gets just that.

**Pre-roll and count-in are not the same.** Pre-roll starts playback a little
before the record position (2 measures here): you hear the song run in and
play along, and REAPER starts writing the take where the record position is.
Count-in plays only metronome clicks (2 measures by default) before
recording starts, with the rest of the project silent. Version 3 turns
pre-roll before recording on and leaves playback pre-roll off; count-in stays
a separate switch (Shift+C, see Studio keys), so you choose per take. How the
keys were found: REAPER 7.82's Metronome/pre-roll settings window, with
`get_config_var_string` read before and after each click and `reaper.ini`
diffed after a clean quit: "Pre-roll before recording" is bit 2 of
`preroll`, "Pre-roll before playback" bit 1, and "Pre-roll measures" is
`prerollmeas` (REAPER leaves it out at 2). The action "Pre-roll: Toggle
pre-roll on record" (41819) flips bit 2.

### NIRUX Auto Color

A ReaScript that colours tracks by a short prefix in the track name: a letter
(or a few) at the start, then `:`, `-` or a space. `D: Snare`, `D Tom`,
`D-hihat` and `d: kick` are drums; `Drone` and `Delay` are not.

| Prefix | Group | Colour |
| --- | --- | --- |
| `D` | Drums | warm gold `#C49A3C` |
| `P` | Percussion | straw `#CCC882` |
| `S` | Synths | muted purple `#8063A8` |
| `B` | Bass | brown `#8F5E3E` |
| `G` | Guitars | muted red `#AC4A40` |
| `V` | Vocals | steel blue `#4F75A6` |
| `K` | Keys | muted green `#5F8F5A` |
| `F`, `FX` | FX and returns | slate grey `#737D87` |

- Every track of a group gets its own shade of the colour (small lightness
  steps, by track order in the group), so Kick, Snare and Tom are told apart
  but belong together.
- A track without a prefix of its own inside a folder with a prefix (`D:
  Drums`) belongs to that folder's group (the nearest prefixed folder above).
- A colour you set by hand is never changed. The script only colours tracks
  that have no colour of their own, or whose colour is still the one it set
  itself (it remembers that in the track). Renaming `D: x` to `S: x`
  recolours the track; removing the prefix takes the colour away again, but
  only when it is still the script's colour.
- It runs in the background and does nothing until the project changes (or
  you switch project tabs). Automatic colouring makes no undo points, so
  your undo history stays yours.

Two actions appear in the action list:

- **Script: NIRUX - Auto Color (toggle).lua**: turns the automatic colouring
  on or off. The choice is remembered, and the action shows as on or off
  (on a toolbar button too).
- **Script: NIRUX - Recolour all tracks now.lua**: colours every track at
  once, as a single undo point, also while the automatic colouring is off.

The rules are in `Scripts/NIRUX/nirux-autocolor.ini` in the REAPER resource
folder, one line per group:

```ini
D = #C49A3C  Drums
F, FX = #737D87  FX and returns
```

The file is written once and is yours: reaper-suite never overwrites it, and
changes apply within a few seconds. Auto Color starts with REAPER from a
clearly marked block at the end of `Scripts/__startup.lua`; anything else in
that file stays as it is. Updates of reaper-suite (`install.sh`,
`--self-update`) bring an installed Auto Color up to date.

### NIRUX status lamp

Since 1.4.0 the same startup block also starts `Scripts/NIRUX/nirux_status.lua`.
It tells NIRUX whether REAPER is recording or has a track armed, so a Keychron
keyboard can show a recording lamp (`nirux keyboard`, NIRUX 0.12.412 and
later). It looks at the play state on every pass of REAPER's background loop
and at the armed tracks a few times a second, and only when that changes it
writes one line, `recording PID`, `armed PID` or `idle PID`, to
`$XDG_RUNTIME_DIR/nirux-reaper-UID.state` (or `/tmp` without a runtime
folder). When REAPER exits it writes `idle`; after a crash NIRUX sees that the
process is gone. It writes nothing else: not your projects, not `reaper.ini`.
Without NIRUX the file is simply never read. It is installed, updated and
removed together with Auto Color; a REAPER that is open during the update
starts it the next time.

### Send to MASTERLAB

Since 1.5.0 a third action comes with Auto Color:
**Script: NIRUX - Send to MASTERLAB.lua**. It renders premasters of the open
project and hands them to NIRUMASTERLAB as an album. It needs
**NIRUMASTERLAB 0.14.0 or newer**, from the NIRUX extra nirux-audio.

The album is named after the project file (`Night Songs.rpp` gives
`Night Songs`); an unsaved project asks for a name. Everything goes into
`~/Music/Masters/<Album>/`:

```
~/Music/Masters/Night Songs/
├── Premasters/
│   ├── Intro.wav                 one file per region, named after it
│   └── Second Song.wav
├── send-to-masterlab.txt         the list NIRUMASTERLAB reads
└── Night Songs.nmlab             the NIRUMASTERLAB project (made by the app)
```

- Each region of the project becomes one premaster, in timeline order. A
  project without regions becomes one file named after the album. A `/` in
  a name becomes `-`, and a second region with the same name gets ` (2)`.
- The premasters are 24-bit WAV at the project's sample rate, the stereo
  master mix, with no dither and no normalisation. Earlier premasters of the
  same album are replaced.
- Limiters, maximizers, clippers and loudness tools on the master (ReaLimit,
  Pro-L, Ozone, L1/L2/L3, LoudMax, NIRUMASTER and the like) are bypassed for
  the render and turned on again afterwards. The list notes what was
  bypassed, and also a plugin that would not bypass.
- The premasters should peak around -3 dBFS with no master limiter. Where
  REAPER can measure the files, the list notes the ones that peak above
  -1 dBFS.
- Your render settings (file name, folder, format, bounds and the rest) are
  saved first and put back exactly afterwards, also when a render fails.
  They belong to the project; `reaper.ini` is not touched.

The list is plain UTF-8 text, one tab separated entry per line:

```
nirumasterlab-send 1
project	/home/you/Music/Masters/Night Songs/Night Songs.nmlab
album	Night Songs
artist	Niru
rate	48000
track	Intro	/home/you/Music/Masters/Night Songs/Premasters/Intro.wav
note	Master FX bypassed for the render: VST: ReaLimit (Cockos)
```

The `artist` line is there when the project has an author (File > Project
settings > Notes, or the render metadata). The action then starts
`nirumasterlab --send` with the list in the background, so REAPER stays
free. NIRUMASTERLAB creates the album project, or updates it: a track with
the same title gets the new mix and keeps its settings, new titles are added
at the end. When NIRUMASTERLAB is missing or older than 0.14.0, a message
says so and the premasters and the list stay where they are. All went well:
one line in REAPER's console. Something went wrong: a message box.

The action is registered in REAPER's action list by Auto Color when REAPER
starts (REAPER writes `reaper-kb.ini` itself); after an update, restart
REAPER once to see it. Give it a key or a toolbar button like any action.

SWS has its own track auto colour, which would fight this one, so the
defaults turn SWS's track colouring off (markers and regions keep using SWS).

`reaper-suite --autocolor-remove` (also run by `./uninstall.sh`) removes the
scripts, the block in `__startup.lua` and the NIRUX actions; a rules file you
edited stays. **The colours already on your tracks stay, and so do the studio
defaults in `reaper.ini`.**

## Studio keys and the FCB1010 pedal board

```sh
reaper-suite --keys                 # write the studio keys (REAPER closed), once per keys version
reaper-suite --keys status          # every key: set, skipped (yours kept) or not set
reaper-suite --keys off             # remove exactly the lines reaper-suite added
reaper-suite --keys on              # put them back
reaper-suite --pedal learn          # learn the FCB1010 layout, switch by switch
reaper-suite --pedal learn 1        # only bank 1 (or 0, or exp for the expression pedals)
reaper-suite --pedal show           # the layout, what each control sends, its state in REAPER
reaper-suite --pedal reset          # remove the learned pedal bindings
```

### The keys (version 1)

| Key | What it does | REAPER command | Note |
| --- | --- | --- | --- |
| E | Delete the take and record again | custom action `4fbf38c97317e54060e57b70707b278a` "REC: DEL & REC AGAIN" = 40668, 1013 | OVERRIDE DEFAULT (Item: Open item inline editors) |
| Alt+E | Stop and save the take | custom action `18d2208583d720ce9c5fa55c7a010d56` "REC: STOP & SAVE" = 40667 | |
| Shift+E | Save the take and record again at once | custom action "REC: SAVE & REC AGAIN" = 40667, 1013 | OVERRIDE DEFAULT (Item: Show FX chain for item take) |
| C | Metronome on/off | 40364 Options: Toggle metronome | |
| Shift+C | Count-in before recording on/off | script NIRUX - Toggle count-in | OVERRIDE DEFAULT (insert tempo marker) |
| Ctrl+Alt+C | Pre-roll before recording on/off | 41819 Pre-roll: Toggle pre-roll on record | |
| R | Arm/disarm the selected tracks | 9 Track: Toggle record arm for selected tracks | OVERRIDE DEFAULT (Transport: Toggle repeat) |
| I | Input monitoring on/off for the selected tracks | script NIRUX - Toggle input monitoring | |
| N | New track with an Auto Color prefix | script NIRUX - New track (named) | OVERRIDE DEFAULT (Item edit: Toggle nudge/Set dialog) |
| Alt+M | NIRUX Send to MASTERLAB | script NIRUX - Send to MASTERLAB | OVERRIDE DEFAULT (toggle items/tracks mute) |
| F3 | Panic: all notes and sounds off | 40345 Send all-notes-off and all-sounds-off | REAPER's own default key, written out |

The custom actions: 40668 is "Transport: Stop (DELETE all recorded media)",
40667 "Transport: Stop (save all recorded media)" and 1013 "Transport:
Record". E and Alt+E keep the IDs of the custom actions you already had, so a
configuration that has them gets no second copy. **N** asks for the type and
name in one line: `v Lead` makes `V: Lead`, `g` makes `G: Guitars`, `Pad`
stays `Pad`. The letters are those of your Auto Color rules (V vocals, G
guitars, D drums, B bass, K keys, S synths, P percussion, F/FX effects), so
the track has its colour at once. **I** turns monitoring on for all selected
tracks when any of them has it off, and off when all have it on.

**Pre-roll and count-in.** Pre-roll (on by default since defaults version 3,
2 measures) plays the song from a little before the record position so you
can play into the take. Count-in (Shift+C) plays only metronome clicks
before recording, with the project silent. Ctrl+Alt+C turns pre-roll on and
off; both can be on at once.

### How the keys are written

- **Once per keys version**, like the studio defaults: by `reaper-suite
  --keys`, by `--defaults`, and by NIRUX on install and on `nirux extras
  update`. A key you remove in REAPER afterwards stays removed until a newer
  keys version (or `--keys on`).
- **Only while REAPER is closed**: REAPER rewrites `reaper-kb.ini` when it
  exits. With REAPER running nothing is written, the exit code is 75, and the
  next run (or the next `nirux extras update`) writes them.
- **Merge, never clobber.** Only ACT, SCR and KEY lines are added; a line that
  is already there (the same IDs) is not added again. When you bound a
  different action to one of these keys (or turned the key off), your binding
  stays and `--keys` and `--keys status` report the key as skipped. For
  example, if your `reaper-kb.ini` has R on "Transport: Toggle repeat", R
  stays that; remove it in REAPER's Actions window and run `reaper-suite
  --keys on` to get R for arming.
- **Backup** first: `reaper-kb.ini.reaper-suite-keys-YYYYMMDD-HHMMSS.bak`
  next to the file. The lines that were added are recorded in
  `~/.local/state/reaper-suite/studio-keys.json`, so `--keys off` removes
  those and nothing else (a custom action a learned pedal still uses stays).
- Keys version 2 adds the KORG nanoKONTROL2 layout (see below); the
  keyboard keys are the same as in version 1.
- Both `~/.config/REAPER` and the portable `~/.local/opt/reaper` get them
  when both have a `reaper.ini`.

How the IDs were checked: REAPER 7.82 ran from a copy with a temporary
resource folder, a fake home directory and Dummy Audio in a private X
display. A startup script listed the whole action list
(`kbd_enumerateActions`, `CountActionShortcuts`, `GetActionShortcutDesc`),
which gave every command ID above and every default key we override. Then
reaper-suite wrote the keys into that copy and REAPER read them back: each key
showed up on the right action ("Shift+E", "Ctrl+Alt+C", "F3" ...). The
recording actions were run while recording: Shift+E kept recording and saved
the first take, E kept recording and threw the new take away, Alt+E stopped
and saved. Count-in, input monitoring and the new-track dialog were run too
(`v Lead` became `V: Lead` and got the vocal colour).

### The FCB1010 layout

The Behringer FCB1010 has ten switches in each bank and two expression
pedals. reaper-suite's layout uses two banks:

| Switch | Bank 0 "Record" | Bank 1 "Tracks" |
| --- | --- | --- |
| 1 | Delete the take and record again (E) | Select the previous track (40286) |
| 2 | Stop and save (Alt+E) | Select the next track (40285) |
| 3 | Save and record again (Shift+E) | Arm/disarm (9) |
| 4 | Play/stop (40044) | Input monitoring on/off |
| 5 | Undo (40029) | Mute (6) |
| 6 | Metronome on/off (40364) | Solo (7) |
| 7 | Count-in on/off | Previous take (40126) |
| 8 | Previous marker, then project start (40172) | Next take (40125) |
| 9 | Loop (repeat) on/off (1068) | Send to MASTERLAB |
| 10 | Marker at the play position (40157) | Panic: all notes off (40345) |

| Pedal | What it does |
| --- | --- |
| Expression A | Master volume: heel down silent, toe down 0 dB (never louder), -60 dB just above the heel |
| Expression B | Metronome volume: -40 dB at the heel to 0 dB at the toe |

Both pedals are smoothed: the pedal only sets where the level should go, and
a small loop started with REAPER (`Scripts/__startup.lua`, next to Auto
Color) glides there at 30 dB per second, so a pedal can never make the level
jump. Without that loop each pedal message moves the level at most 1.5 dB.
Pre-roll has no switch: all twenty are in use (Ctrl+Alt+C on the keyboard).
A printable cheat sheet of both banks is in
[`docs/fcb1010-cheatsheet.svg`](docs/fcb1010-cheatsheet.svg).

### Learning the board

```sh
reaper-suite --pedal learn
```

1. Connect the FCB1010 through its MIDI interface (5-pin MIDI OUT to a USB
   MIDI interface).
2. Run `reaper-suite --pedal learn`. It listens to every MIDI source on the
   ALSA sequencer (`--pedal-port NAME` to listen to one).
3. Select bank 0 on the board and press each switch when asked, 1 to 10;
   then bank 1. Enter skips a switch, `q` stops (what was learned is kept).
4. Rock expression pedal A from heel to toe, then pedal B.
5. If a switch sends something that already runs another action in your
   `reaper-kb.ini`, you are asked whether to use it for the layout instead.
   Answering no (or running without a terminal) keeps yours.
6. In REAPER: Preferences > Audio > MIDI Inputs, right-click the board's MIDI
   input and choose "Enable input for control messages". `--pedal show`
   warns when no MIDI input has that on. The board does not need to be a
   recording input.

Any firmware and any MIDI channel work: a switch may send a Program Change, a
note or a CC; whatever comes first is learned. A second message within a
third of a second of a press (a doubled message, a CC release) is ignored, and
a message already used for another switch is refused. While REAPER runs, the
mapping is saved and written into REAPER when it is closed (`reaper-suite
--pedal apply`, `--keys`, or the next `nirux extras update`).

Why REAPER's own MIDI shortcuts: the learned messages become KEY lines in
`reaper-kb.ini`, the same lines REAPER's own "Add shortcut" MIDI learn
writes, so REAPER runs the actions natively with no script watching the MIDI
input. The mapping itself is kept in the REAPER resource folder as
`reaper-suite-pedal.json`: it survives REAPER updates, moves with
`--shared-save`/`--profile-apply` (with `reaper-kb.ini`), and `--pedal reset`
uses it to remove exactly the learned lines and put back any of yours they
replaced. How REAPER stores MIDI shortcuts, checked in REAPER 7.82 by feeding
messages into its control path (`StuffMIDIMessage`):

| Message | `KEY` line | Note |
| --- | --- | --- |
| Program Change P on channel C | `KEY 191+C 8192+P` | |
| Note N on channel C | `KEY 143+C 16256+N` | a note off does nothing |
| CC N, a switch | `KEY 175+C N+256` | relative mode: value 0 (the release) does not run the action |
| CC N, an expression pedal | `KEY 175+C N` | absolute mode: every value reaches the script |

So a switch that sends CC 127 on press and CC 0 on release runs its action
once per press. A switch set to toggle a CC (127, then 0 on the next press)
runs it on every second press: use Program Changes or momentary CCs.

### Programming the FCB1010 (stock firmware)

Nothing has to be programmed for the switches if the board still has its
factory presets: in stock firmware each preset sends one Program Change on
MIDI channel 1, preset number minus one, so the layout's two banks send:

| Switch | Bank 0 sends | Bank 1 sends |
| --- | --- | --- |
| 1 to 10 | Program Change 0 to 9 | Program Change 10 to 19 |

(The board's display counts from 1, REAPER and `--pedal show` from 0: preset
1 shows as "PC 0".) If you program the board yourself, keep one Program
Change per preset and no extra CC or note on the switches. For the expression
pedals, switch EXP A and EXP B on in every preset of banks 0 and 1 (in stock
firmware the expression pedals are set per preset), with one CC number for A
and another for B, for example CC 27 for A and CC 28 for B (both undefined in
the MIDI standard, so no synth reacts to them), range 0 to 127. Then run
`reaper-suite --pedal learn`: it records whatever the board actually sends.
Other firmware (for example UnO2) works the same way through the learn flow.

## KORG nanoKONTROL2 (NIRUNANOK2)

```sh
reaper-suite --nanok2               # status: the layout, the feedback script, the MIDI input
reaper-suite --nanok2 status --json # the same for programs (NIRUX's settings app)
reaper-suite --nanok2 apply         # write it all now (REAPER closed); turns it on after off
reaper-suite --nanok2 off           # remove exactly what it added, MIDI input bits included
```

On NIRUX the service `nirunanok2d` owns the nanoKONTROL2. While REAPER has
the focus it forwards the box through an ALSA sequencer client named
**NIRUX nanoKONTROL2**: everything on MIDI channel 16, the factory CC
numbers whatever the box itself is set to send, every button press as CC
127 followed at once by CC 0. REAPER on JACK (PipeWire's JACK) sees that
client as the MIDI input **Midi-Bridge:NIRUX nanoKONTROL2 (capture)**.

reaper-suite sets REAPER up for it as part of the studio keys (keys version
2), so every REAPER that NIRUX keeps up to date gets it, and gets it again
after reaper-suite updates. Like the keys it is written only while REAPER is
closed, merged and never clobbered, with backups; `--keys off` takes it out
together with the keys and `--keys on` brings it back.

### The layout

| Control | CC (channel 16) | What it does | REAPER |
| --- | --- | --- | --- |
| Fader 1 to 8 | 0 to 7 | Volume of track 1 to 8 | 20, 28 ... 76 "Track: Set volume for track 0N (MIDI CC/OSC only)" |
| Knob 1 to 8 | 16 to 23 | Pan of track 1 to 8 (64 is centre) | 21, 29 ... 77 "Track: Set pan for track 0N (MIDI CC/OSC only)" |
| S 1 to 8 | 32 to 39 | Solo track 1 to 8 on/off | as 23, 31 ... 79 "Track: Toggle solo for track 0N" |
| M 1 to 8 | 48 to 55 | Mute track 1 to 8 on/off | as 22, 30 ... 78 "Track: Toggle mute for track 0N" |
| R 1 to 8 | 64 to 71 | Record arm track 1 to 8 on/off | as 25, 33 ... 81 "Track: Toggle record arm for track 0N" |
| PLAY | 41 | Play | 1007 Transport: Play |
| STOP | 42 | Stop | 1016 Transport: Stop |
| REW | 43 | Back about 3 seconds | 40084 Transport: Rewind a little bit |
| FF | 44 | Forward about 3 seconds | 40085 Transport: Fast forward a little bit |
| REC | 45 | Record | 1013 Transport: Record |
| CYCLE | 46 | Repeat (loop) on/off | 1068 Transport: Toggle repeat |
| TRACK < / > | 58 / 59 | Select the previous / next track | 40286 / 40285 Track: Go to previous / next track |
| MARKER SET | 60 | Marker at the play position (the edit cursor when stopped) | 40157 Markers: Insert marker at current position |
| MARKER < / > | 61 / 62 | Go to the previous / next marker | 40172 / 40173 Markers: Go to previous marker/project start, next marker/project end |

**REW and FF** step about three seconds from the play position while REAPER
plays and from the edit cursor while it is stopped, like the transport
buttons of a tape machine. The measure actions ("Move edit cursor to start
of current/previous measure") were tried and left out: while REAPER plays
they jump from the edit cursor, not from where you hear the song, so REW
went back to the start of the song instead of one bar.

**CYCLE** is REAPER's repeat. With a time selection (or loop points) and
repeat on, playback loops there, and recording loops too: each pass becomes
a new take of the item (REAPER's default "new takes" record mode), so you
can play a part several times and pick the best take afterwards (Take:
previous/next, or the FCB1010 Tracks bank). With repeat off, recording runs
on past the loop end. **STOP** after recording asks what to do with the new
files as REAPER is set up to (Alt+E in the studio keys stops and saves
without asking).

**How the buttons run.** REAPER runs a native action for every MIDI message
of a binding, the release (CC 0) included, in every CC mode, so CC 127 + CC
0 would run a toggle twice. A ReaScript bound in relative mode (the `KEY`
key is the CC number + 256) is not run for the value 0, and REAPER runs one
script at most once per moment, so each button has its own one-line script
(`Scripts/NIRUX/NIRUX - nanoKONTROL2 S1 - Solo track 1.lua` and so on) that
calls `nirux_nanok2.lua`. Transport, track and marker buttons run the REAPER
action in the table. "Toggle solo/mute/record arm for track 0N" do nothing
when run from a script, so S, M and R toggle through REAPER's control surface
calls (`CSurf_OnSoloChange` and its siblings), the same calls a mixer
surface makes, with REAPER's own undo points and solo mode. Faders and knobs
are bound straight to REAPER's actions (absolute mode, every value counts).

### Lights: the feedback file

REAPER cannot be given a MIDI output for the lights without device numbers,
so a small loop started with REAPER (its own block in
`Scripts/__startup.lua`) writes the state into a file the service reads:

```
$XDG_RUNTIME_DIR/nirunanok2/reaper-state
v1
transport PLAY REC REPEAT
track N VOL PAN SOLO MUTE ARM
```

One `track` line for each of tracks 1 to 8 that exists. PLAY, REC, REPEAT,
SOLO, MUTE and ARM are 0 or 1 (paused counts as not playing). VOL and PAN
are the CC values the fader and knob would need for the track's current
volume and pan. The loop builds that short text on each pass and writes the
file only when it changed, atomically (`reaper-state.tmp`, then a rename),
and only when the directory `$XDG_RUNTIME_DIR/nirunanok2` exists. The
service makes that directory; the script never does, so without the service
nothing is written (it looks again every two seconds).

The curves, measured in REAPER 7.82 by sending every value 0 to 127:

- **Volume**: CC value v puts the volume slider at v/127 of its travel, that
  is `DB2SLIDER(dB) = v * 1000 / 127` exactly (0 is silence, 91 is +0.01
  dB, 127 is +12 dB). So VOL = `round(DB2SLIDER(dB) * 127 / 1000)`, using
  REAPER's own DB2SLIDER.
- **Pan**: CC value v gives pan `2v/127 - 1` (-1 is hard left), and values
  59 to 68 snap to centre. So PAN = 64 for centre, otherwise
  `round((pan + 1) * 63.5)`.

### The MIDI input

REAPER runs MIDI shortcuts only from inputs that have "Enable input for
control messages" on. Once REAPER has seen the NIRUX nanoKONTROL2 input
(it lists it in its MIDI device cache when it exits), the next
`reaper-suite --keys` or `nirux extras update` with REAPER closed turns on
"Enable input" and "Enable input for control messages" for that input, and
nothing else, with a backup of `reaper.ini` first. Until then `--nanok2
status` says: **not seen yet: start REAPER once with the service running,
then the next nirux update enables it.** By hand: Preferences > Audio > MIDI
Inputs, right-click "NIRUX nanoKONTROL2", Enable input, and Enable input for
control messages. If you turn the input off in REAPER afterwards, it stays
off (`--nanok2 apply` turns it on again); `--nanok2 off` clears exactly the
bits reaper-suite set.

How REAPER keeps this, checked in REAPER 7.82 on JACK by placing a test
client at chosen places in the device cache and watching which bits make
REAPER open it and run actions from it:

- The device list is `[mididevcache]` in `reaper-midihw-linux.ini` on JACK
  (`linux_audio_mode=0`) and in `reaper-midihw-alsa.ini` on ALSA; `inN=`
  are the inputs. Places 62 and 63 are never devices (62 is the Virtual MIDI
  Keyboard); new devices go to the first free place, from 64 up once the
  first 62 have been used.
- `reaper.ini` keeps one bit per input in four 32-bit words, `midiins`,
  `midiins_h`, `midiins_x`, `midiins_x_h` (bits 0-31, 32-63, 64-95,
  96-127, written as signed numbers). The bit of input N is N for N below
  62 and N - 2 from 64 up, so input 64 is `midiins_h` bit 30 and input 66
  `midiins_x` bit 0. `midiins` is "Enable input", `midiins_cs` the same
  layout for "Enable input for control messages" (on its own it makes a
  control-only input).
- REAPER reads `midiins_h` only when `midiins` itself is in the file, so a
  missing base key is added as 0 next to a bit reaper-suite sets.

**On REAPER's side only JACK works.** REAPER lists only *physical* JACK MIDI
ports as MIDI devices, and PipeWire marks an ALSA sequencer port physical
only when its port type says hardware (`SND_SEQ_PORT_TYPE_HARDWARE` or
`SND_SEQ_PORT_TYPE_PORT`), which the service sets. On ALSA, REAPER opens the
raw MIDI devices (`hw:...`) and does not see sequencer clients; `--nanok2
status` then says the input needs REAPER on JACK.

How it was checked, end to end: REAPER 7.82 ran from a copy with a
temporary resource folder and a fake home in a private X display, on
PipeWire's JACK with audio auto-connect off, next to a test client named
"NIRUX nanoKONTROL2" that sent the contract's messages (every press CC 127
then CC 0 at once). reaper-suite wrote the layout and turned the input on;
REAPER then showed the input as "Midi-Bridge:NIRUX nanoKONTROL2 (capture)"
and every control did its job once per press (fader 100 gave +3.2 dB, knob
0 hard left, S1 solo, M2 mute, R3 arm, CYCLE repeat, TRACK > and <, PLAY,
MARKER SET at 3.4 s while playing, REW 5.4 s to 2.4 s, FF 4.2 s to 7.2 s,
STOP, MARKER < and >, REC recording), and the feedback file followed every
change. `--nanok2 off` restored `reaper.ini` and `reaper-kb.ini` to their
state before.

## NIRUVAULT (NIRUX project sync)

```sh
reaper-suite --vault                # status: the script, its start block, the niruvault program
reaper-suite --vault status --json  # the same for programs
reaper-suite --vault apply          # install the script (works from REAPER's next start)
reaper-suite --vault off            # remove it; install.sh will not bring it back
reaper-suite --vault auto           # what install.sh runs: only where niruvault is installed
```

NIRUVAULT is the NIRUX program that keeps DAW projects the same on several
computers. reaper-suite's part is one script, `Scripts/NIRUX/nirux_vault.lua`,
started from its own marked block in `Scripts/__startup.lua`. Twice a second
it looks at REAPER's project tabs and, always in the background (REAPER
never waits for it):

- a project opened in a tab: `niruvault open PROJECT.RPP --app reaper --json`.
  When the vault fetched a newer version and the project is unchanged
  here (and REAPER is not playing or recording), the script opens it again without a prompt, so REAPER shows the
  newest. If you changed it already, a notification asks you to open it
  again instead;
- a save (the project goes from changed to saved): `niruvault saved`;
- a tab closed, or REAPER quits: `niruvault close`.

What the vault answers comes as a desktop notification (`notify-send`):
"Fetched the newest version from NIRUVAULT", "Open on niruxwork in NIRUDAW
since 19:10" (urgent: the project is open on another computer, save in one
place only) or "Changed here and elsewhere: both kept, choose in
NIRUVAULT". Never a dialog. Unsaved new projects are left alone.

Without `niruvault` the script stops as REAPER starts, and install.sh does
not install it at all. Nothing in `reaper.ini` or `reaper-kb.ini` changes,
so `--vault apply` and `off` work while REAPER runs; the change counts from
REAPER's next start. The background commands run through small scripts in
`$XDG_RUNTIME_DIR/niruvault-reaper/` that remove themselves. Checked in
REAPER 7.82 (Lua 5.4) with a temporary resource folder and a fake
`niruvault`: open, a fetched newer version opened again, save, quit.

## ALSA device gone: REAPER switches to JACK

REAPER on ALSA (`linux_audio_mode=1` in reaper.ini) opens the card named in
`alsa_indev` and `alsa_outdev` itself. When that card is gone (the interface
moved to another computer, is unplugged or was renamed), REAPER starts with
no sound and hardly says why. reaper-suite notices it before REAPER starts
and switches REAPER to JACK, which PipeWire serves with whatever interface
is connected:

```sh
reaper-suite --audio-device                # status: mode, devices, the interface, the launcher
reaper-suite --audio-device status --json  # the same for programs
reaper-suite --audio-device apply          # the launcher check, and switch now if a device is gone
reaper-suite --audio-device off            # never switch (REAPER_SUITE_NO_JACK_FALLBACK=1 too)
reaper-suite --audio-device on             # switch again
```

What a switch does, with REAPER closed only (REAPER writes reaper.ini when
it quits, so nothing happens while it runs):

- `linux_audio_mode=0` (JACK);
- `linux_audio_nch_in` and `linux_audio_nch_out` set to the connected
  interface's channel counts when they are known: the USB card with both
  inputs and outputs and the most channels, from
  `/proc/asound/cardN/stream0` (6 in and 4 out for a Scarlett 4i4, 18 and
  20 for a UMC1820; a webcam or a MIDI keyboard never counts, and two equal
  cards are not guessed);
- a backup next to it, `reaper.ini.before-jack-YYYYMMDD-HHMMSS`;
- one line that says so, in the terminal and as a desktop notification:
  `REAPER: the ALSA device hw:UMC1820 is gone, switched REAPER to JACK
  (PipeWire) with 6 in / 4 out (Scarlett 4i4 USB); backup
  reaper.ini.before-jack-20270101-120000`.

Nothing else in reaper.ini changes: `alsa_indev` and `alsa_outdev` stay, so
REAPER's Preferences can switch back. It never switches while a named
device is there, or for a name that is not one card (`default`,
`pipewire`), or when one of two named devices is still there.

When REAPER starts: install.sh (`--audio-device auto`) and `apply` put a
marked block before the final `exec` of the REAPER launcher
`~/.local/bin/reaper-daw` (the launcher NIRUX hosts use; a backup
`reaper-daw.before-reaper-suite` is kept once) and of reaper-suite's own
`~/.local/bin/reaper` launcher. The block runs `reaper-suite --audio-device
launch`, which takes about 0.1 s and always lets REAPER start, whatever
happens. A symlink (`reaper -> reaper-daw`) is left alone: its target has
the block. uninstall.sh takes the block out again.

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
modules, the menu entry, the daily check and NIRUX Auto Color (its scripts
and its block in `__startup.lua`; the colours on your tracks and the studio
defaults in `reaper.ini` stay, as REAPER settings of your own); `--purge` also removes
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
