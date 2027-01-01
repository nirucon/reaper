#!/usr/bin/env bash
# Installer for reaper-suite: puts the tool in ~/.local/bin so the menu, the
# CLI flags and the autoupdate timer all use the same copy.
set -euo pipefail

SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
SHARE_DIR="${HOME}/.local/share/reaper-suite"
APPLICATIONS="${HOME}/.local/share/applications"

if [[ ${EUID} -eq 0 ]]; then
  echo "Run this as your normal user, not with sudo." >&2
  echo "It installs into your home directory and needs no root rights." >&2
  exit 1
fi

command -v python3 >/dev/null || { echo "python3 is missing." >&2; exit 1; }

major="$(python3 -c 'import sys; print(sys.version_info.major)')"
minor="$(python3 -c 'import sys; print(sys.version_info.minor if sys.version_info.major == 3 else 0)')"
if [[ ${major} -ne 3 || ${minor} -lt 10 ]]; then
  echo "Python 3.10 or newer is required (found ${major}.${minor})." >&2
  exit 1
fi

mkdir -p "${BIN_DIR}" "${SHARE_DIR}" "${APPLICATIONS}"

for m in reaperlib reaperprofiles reapertui reaperstudio reaperkeys reaperalsa reapernanok2 reapervault reaperdevice; do
  install -m 0644 "${SOURCE_DIR}/scripts/${m}.py" "${SHARE_DIR}/${m}.py"
done
install -m 0755 "${SOURCE_DIR}/scripts/reaper-suite.py" "${SHARE_DIR}/reaper-suite.py"
mkdir -p "${SHARE_DIR}/lua"
for f in "${SOURCE_DIR}"/scripts/lua/*.lua; do
  install -m 0644 "${f}" "${SHARE_DIR}/lua/$(basename -- "${f}")"
done

# The launcher is a thin wrapper: it finds the modules next to itself.
cat > "${BIN_DIR}/reaper-suite" <<EOF
#!/usr/bin/env bash
exec python3 "${SHARE_DIR}/reaper-suite.py" "\$@"
EOF
chmod 0755 "${BIN_DIR}/reaper-suite"

cat > "${APPLICATIONS}/reaper-suite.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=REAPER Suite
Comment=Install and update REAPER, SWS and ReaPack
Exec=${BIN_DIR}/reaper-suite
Terminal=true
Icon=reaper
Categories=System;PackageManager;Audio;
Keywords=reaper;sws;reapack;daw;install;update;
EOF
chmod 0644 "${APPLICATIONS}/reaper-suite.desktop"

# An installed NIRUX Auto Color gets the new scripts too; nothing is added to
# a REAPER that does not have it yet (that is `reaper-suite --defaults`).
python3 "${SHARE_DIR}/reaper-suite.py" --autocolor-refresh </dev/null >/dev/null 2>&1 || true

# NIRUVAULT: the script goes in only where niruvault is installed (and was
# not turned off with --vault off); an installed one is kept current.
python3 "${SHARE_DIR}/reaper-suite.py" --vault auto </dev/null >/dev/null 2>&1 || true

# REAPER's audio device: the launcher (reaper-daw, or reaper-suite's own)
# switches REAPER to JACK when its ALSA device is gone. Honours --audio-device off.
python3 "${SHARE_DIR}/reaper-suite.py" --audio-device auto </dev/null >/dev/null 2>&1 || true

if command -v update-desktop-database >/dev/null; then
  update-desktop-database "${APPLICATIONS}" 2>/dev/null || true
fi

version="?"
if [[ -f "${SOURCE_DIR}/scripts/reaper-suite.py" ]]; then
  version="$(grep -m1 '^VERSION = ' "${SOURCE_DIR}/scripts/reaper-suite.py" \
    | sed -E 's/.*"([^"]+)".*/\1/')"
fi

printf '\n  ✓ reaper-suite %s installed\n\n' "${version}"
printf '    Command:    %s/reaper-suite\n' "${BIN_DIR}"
printf '    Modules:    %s\n' "${SHARE_DIR}"
printf '    Menu entry: %s/reaper-suite.desktop\n\n' "${APPLICATIONS}"

case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *) printf '    Note: %s is not on your PATH.\n' "${BIN_DIR}"
     printf '          Add: export PATH="%s:$PATH"\n\n' "${BIN_DIR}" ;;
esac

printf '    Start with:  reaper-suite\n'
printf '    Check only:  reaper-suite --check\n\n'
