#!/usr/bin/env bash
# Remove reaper-suite from this user's home: the command, its modules, the menu
# entry and the daily update check. REAPER itself, your REAPER configuration,
# your backups and the system tuning stay; --purge also removes reaper-suite's
# own settings, state and cache (never REAPER's configuration or backups).
set -euo pipefail

purge=0
for arg in "$@"; do
  case "$arg" in
    --purge) purge=1 ;;
    *) echo "usage: ./uninstall.sh [--purge]" >&2; exit 2 ;;
  esac
done

if [[ -x "${HOME}/.local/bin/reaper-suite" ]]; then
  "${HOME}/.local/bin/reaper-suite" --disable-autoupdate >/dev/null 2>&1 || true
fi
rm -f "${HOME}/.local/bin/reaper-suite" "${HOME}/.local/share/applications/reaper-suite.desktop"
rm -rf "${HOME}/.local/share/reaper-suite"
if [[ ${purge} -eq 1 ]]; then
  rm -rf "${HOME}/.config/reaper-suite" "${HOME}/.local/state/reaper-suite" "${HOME}/.cache/reaper-suite"
fi

printf '  reaper-suite removed%s.\n' "$([[ ${purge} -eq 1 ]] && echo ' with its settings and state')"
printf '  REAPER, its configuration and your backups are kept.\n'
printf '  The system tuning stays; the README lists its files if you want it gone.\n'
