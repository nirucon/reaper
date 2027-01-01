# Changelog

## 1.9.0 (2027-01-01)

- New: when REAPER uses ALSA (`linux_audio_mode=1`) and the card named in
  `alsa_indev`/`alsa_outdev` is gone (an interface moved to another
  computer, as the UMC1820 from othala to studio), reaper-suite switches
  REAPER to JACK before it starts: `linux_audio_mode=0`, and
  `linux_audio_nch_in`/`nch_out` set to the connected interface's channel
  counts (from `/proc/asound/cardN/stream0`), with a timestamped backup
  `reaper.ini.before-jack-...` and a one-line notice (terminal and desktop
  notification). Before, REAPER started silently without sound. Never while
  REAPER runs, never while a named device is there, never for names such
  as `default`; the ALSA keys stay so REAPER can switch back.
- `reaper-suite --audio-device [status|apply|off|on]` (`status --json` for
  programs); `launch` is what the REAPER launcher runs. install.sh puts a
  marked block before the final `exec` of `~/.local/bin/reaper-daw` (with a
  backup) and of reaper-suite's own `reaper` launcher; uninstall.sh takes it
  out. `off` (or REAPER_SUITE_NO_JACK_FALLBACK=1) turns it off.
- Tested against a fake `/proc/asound` (othala's cards: a webcam, a MIDI
  keyboard, a USB microphone and a Scarlett 4i4), fake reaper.ini files and
  fake launchers run in a real shell (`tests/test_device.py`).

## 1.8.0

- New: NIRUVAULT, the NIRUX program that keeps DAW projects the same on
  several computers, in REAPER. `nirux_vault.lua`, started from its own
  block in `Scripts/__startup.lua`, looks at the project tabs twice a
  second and runs `niruvault open` (when a project is opened), `saved`
  (after a save) and `close` (a tab closed, REAPER quits) in the
  background through REAPER's `ExecProcess` without waiting. When the vault
  fetched a newer version and the project is unchanged, it is opened again
  without a prompt; the vault's warnings ("Open on niruxwork in NIRUDAW
  since 19:10", conflicts) are desktop notifications, never dialogs.
- `reaper-suite --vault [status|apply|off]` (`status --json` for programs).
  install.sh runs `--vault auto`: the script goes in only where niruvault
  is installed and was not turned off, and an installed one is kept
  current. uninstall.sh removes it. No REAPER configuration file changes,
  so it works with REAPER running (from its next start). Without niruvault
  the script returns at once.
- Tested with a fake REAPER in Lua, against temporary resource folders in
  Python, and in REAPER 7.82 itself with a temporary resource folder and a
  fake `niruvault`.

## 1.7.0

- New: KORG nanoKONTROL2 support for NIRUX (NIRUNANOK2), the REAPER side
  of the `nirunanok2d` service, which forwards the box on MIDI channel 16
  through the ALSA sequencer client "NIRUX nanoKONTROL2" while REAPER has
  the focus. Part of the studio keys (keys version 2), so `--keys`,
  `--defaults` and NIRUX's `nirux extras update` write it once per version
  with REAPER closed, merged, never clobbered, with backups.
- The layout as REAPER's own MIDI shortcuts: faders and knobs on track 1 to 8
  volume and pan, S/M/R on solo, mute and record arm of track 1 to 8, PLAY,
  STOP, REW/FF (about 3 seconds), REC, CYCLE (repeat), TRACK < >, MARKER SET
  and MARKER < >. Each button runs a one-line script in relative mode, so
  the CC 0 that follows every press does nothing.
- The feedback for the lights: `nirux_nanok2.lua`, started from its own block
  in `Scripts/__startup.lua`, writes `$XDG_RUNTIME_DIR/nirunanok2/reaper-state`
  (transport and track 1 to 8 volume, pan, solo, mute, arm, as the CC values
  the controls would send) only when something changed, atomically, and only
  while the service's directory exists.
- The MIDI input: once REAPER has seen "Midi-Bridge:NIRUX nanoKONTROL2
  (capture)" in its device cache, "Enable input" and "Enable input for
  control messages" are turned on for that input only (`midiins` and
  `midiins_cs` in `reaper.ini`, bit N, or N - 2 from input 64 up), with a
  backup; `off` clears exactly those bits.
- `reaper-suite --nanok2 [status|apply|off]`, `status --json` for programs;
  `--keys status` shows a nanoKONTROL2 line and `--keys status --json` a
  `nanok2` summary per configuration.
- Every command ID, the volume and pan curves and the `midiins` bit layout
  were checked in REAPER 7.82, end to end on PipeWire's JACK with a test
  client sending the service's messages (see the README).
- `install.sh` and `--self-update` install the new module and script; a
  self-update from 1.6.x that has not fetched them yet skips the
  nanoKONTROL2 step instead of failing.

## 1.6.1

- `reaper-suite --keys status`: the key table's columns are as wide as
  their longest entry, so the Ctrl+Alt+C row lines up with the others
  (its long key pushed the action and status columns out).

## 1.6.0

- New: studio keys, a versioned set of REAPER shortcuts written into
  `reaper-kb.ini` once per keys version (`reaper-suite --keys`, also from
  `--defaults` and from NIRUX on install and `nirux extras update`): E
  delete the take and record again, Alt+E stop and save, Shift+E save and
  record again at once (new custom action 40667, 1013), C metronome, Shift+C
  count-in before recording, Ctrl+Alt+C pre-roll before recording, R arm the
  selected tracks, I input monitoring on/off, N a new track named with an
  Auto Color prefix (`v Lead` becomes `V: Lead`), Alt+M Send to MASTERLAB,
  F3 panic. E and Alt+E keep the IDs of the existing custom actions, so a
  configuration that has them gets no duplicate.
- Written only while REAPER is closed (exit 75 otherwise, applied next
  time), merged and never clobbered: a key you bound to another action keeps
  your binding and is reported as skipped. A timestamped backup of
  `reaper-kb.ini` comes first; `--keys off` removes exactly the added lines,
  `--keys on` puts them back, `--keys status [--json]` lists every key.
- New: the FCB1010 pedal layout. `reaper-suite --pedal learn [0|1|exp]`
  walks two banks of ten switches (Record, Tracks) and the two expression
  pedals (master volume, metronome volume) and learns what the board sends
  (Program Change, CC or note, any channel, any firmware) through the ALSA
  sequencer. The mapping is written as REAPER's own MIDI shortcuts and kept
  in `reaper-suite-pedal.json` in the REAPER folder, which survives REAPER
  updates and moves with shared profiles. `--pedal show`, `--pedal reset`
  (puts back bindings of yours it replaced), `--pedal apply`. Expression
  pedals glide at 30 dB per second, so the level cannot jump. A printable
  cheat sheet is in `docs/fcb1010-cheatsheet.svg`.
- Studio defaults version 3: pre-roll before recording on (2 measures),
  pre-roll before playback off. Configurations with version 2 get only this,
  once, while REAPER is closed.
- Every command ID, default key, `reaper-kb.ini` encoding and `reaper.ini`
  key was checked against REAPER 7.82 in a private, temporary REAPER (see
  the README).
- `install.sh` and `--self-update` install the new modules and scripts.

## 1.5.0

- New: the action "NIRUX - Send to MASTERLAB", installed with NIRUX Auto
  Color into `Scripts/NIRUX/`. It renders the project's premasters (one
  24-bit WAV per region in timeline order, or the whole project) into
  `~/Music/Masters/<Album>/Premasters/`, writes
  `~/Music/Masters/<Album>/send-to-masterlab.txt` and starts
  `nirumasterlab --send` with it in the background. Needs NIRUMASTERLAB
  0.14.0 or newer (nirux-audio); without it the files are still made.
- Limiters, maximizers, clippers and loudness tools on the master are
  bypassed for the render and turned on again afterwards. The project's own
  render settings are saved before and restored after, also when a render
  fails. Nothing is written into `reaper.ini` or `reaper-kb.ini`: Auto Color
  registers the new action through REAPER when REAPER starts.
- An installed Auto Color gets the action with the update (`install.sh`,
  `--self-update`, `--autocolor-refresh`); `--autocolor-remove` removes it.

## 1.4.0

- New: the NIRUX status lamp, `Scripts/NIRUX/nirux_status.lua`, started from
  the same marked block in `Scripts/__startup.lua` as NIRUX Auto Color. It
  writes one line to `$XDG_RUNTIME_DIR/nirux-reaper-UID.state` when REAPER
  starts or stops recording or arming tracks (`recording`, `armed` or
  `idle`, with REAPER's pid), and `idle` when REAPER exits. NIRUX 0.12.412
  shows it as a recording lamp on a Keychron keyboard. It checks the play
  state on each background pass and the armed tracks a few times a second,
  and writes only on a change.
- An installed Auto Color gets the lamp with the update (`install.sh`,
  `--self-update`, `--autocolor-refresh`): the startup block is replaced in
  place, once, and the rest of `__startup.lua` stays as it is.
  `--autocolor-remove` removes the lamp too.
- A script file that is missing from a half-done self-update is skipped
  instead of stopping the install.

## 1.3.0

- Fixed, serious: in 1.2.0, `--defaults` could destroy REAPER's settings.
  It looked for the main section of `reaper.ini` as `[REAPER]` with exactly
  that case, but the portable Linux install writes it as `[reaper]`. Not
  finding it, 1.2.0 added a second main section at the end of the file;
  REAPER then used that one in place of the first and, on its next save,
  wrote a `reaper.ini` without the audio device, MIDI inputs, paths, peak
  settings and the rest. If that happened to you, your settings are in
  `reaper.ini.reaper-suite-defaults-v1.bak` next to `reaper.ini` (copy it back
  with REAPER closed). 1.3.0 matches section and key names without regard to
  case, as REAPER does, never adds a section, and refuses to run on a
  `reaper.ini` without a main section.
- New: a guard before every write of `reaper.ini` and `sws-autocoloricon.ini`.
  The new file must have the same sections in the same number, no section or
  key twice, and every line of the old file except the keys being changed.
  Otherwise nothing is written, the configuration is not marked as done,
  `--defaults` exits with 1 and says why, and `--defaults-status --json`
  shows the reason as `error` per configuration (and `errors` overall).
- Fixed: 1.2.0 replaced a recording path of your own (for example `Audio`)
  with `Media`, although it was meant to leave it alone.
- New: studio defaults version 2, a project folder layout under
  `~/Music/Reaper-projects`: Save As proposes that folder and makes a folder
  per song, recordings and imported files go to `Audio`, renders to
  `Renders`, timestamped `.rpp-bak` files and auto-saves to `Backups` (no more
  `AutoSaves`), peak files to `_Peaks`, recordings of unsaved projects to
  `_Unsaved`. `_Peaks` and `_Unsaved` are created. Each key was found and
  checked in an isolated REAPER 7.86; see the README.
- Changed: every default is part of version 2, including those of version 1
  (no looping of new MIDI and imported items, timestamped backups, auto-save
  every 5 minutes, 24-bit WAV, SWS track colour off), so every configuration
  gets the full, correct set once, also where version 1 was applied. The
  backup before writing is `reaper.ini.reaper-suite-defaults-v2.bak`.

## 1.2.0

- New: `reaper-suite --defaults` writes a few studio defaults into REAPER's
  `reaper.ini`, once per defaults version and only while REAPER is closed:
  no looping of new MIDI and imported items, timestamped `.rpp-bak` backups,
  auto-save every 5 minutes to timestamped files, recordings into the
  project's `Media` folder as 24-bit WAV. (This version has a serious bug that
  can wipe REAPER's settings; see 1.3.0.) Only the named keys and bits change
  and `reaper.ini` is backed up first. A setting you change afterwards stays
  yours: a defaults version is never applied twice.
- New: SWS's track auto colour is turned off by the same defaults (markers
  and regions keep using SWS; your SWS rules stay).
- New: NIRUX Auto Color, a ReaScript that colours tracks by a name prefix
  (`D: Kick`, `S Lead`, `FX-Delay`), with a shade per track inside a group,
  folder inheritance, hand-set colours left alone and no undo points from the
  automatic colouring. Rules in `Scripts/NIRUX/nirux-autocolor.ini`, written
  once and never overwritten. Actions "NIRUX - Auto Color (toggle)" and
  "NIRUX - Recolour all tracks now"; it starts with REAPER from a marked
  block in `Scripts/__startup.lua`.
- New: `--defaults --yes` for unattended runs (NIRUX), exit 75 while REAPER
  runs and 76 before REAPER has a configuration, both without writing
  anything; `--defaults-status [--json]` with the offered `defaults_version`.
  `--check --json` carries the same status under `studio_defaults`.
- New: `--autocolor`, `--autocolor-remove`; `install.sh` and `--self-update`
  refresh an installed Auto Color; `uninstall.sh` removes it (track colours
  and the studio defaults stay).
- The status screen shows the studio defaults, the menu and `--setup` offer
  them.

## 1.1.0

- `--tune`, `--tune --yes` and `--tune-status --json`: the realtime tuning,
  idempotent and unattended for NIRUX.

Older versions: see the git history.
