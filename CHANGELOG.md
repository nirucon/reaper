# Changelog

## 1.2.0

- New: `reaper-suite --defaults` writes a few studio defaults into REAPER's
  `reaper.ini`, once per defaults version and only while REAPER is closed:
  no looping of new MIDI and imported items, timestamped `.rpp-bak` backups,
  auto-save every 5 minutes to timestamped files, recordings into the
  project's `Media` folder as 24-bit WAV. Only the named keys and bits change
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
