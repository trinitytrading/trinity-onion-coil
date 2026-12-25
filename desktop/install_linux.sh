#!/usr/bin/env bash
# Install a clickable Trinity Fleet Command desktop entry with the custom sailboat icon.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APPDIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKDIR="${XDG_DESKTOP_DIR:-$HOME/Desktop}"
mkdir -p "$APPDIR" "$DESKDIR"
ICON="$ROOT/assets/trinity-sailboat-logo.png"
PY="$ROOT/.venv/bin/python"
[[ -x "$PY" ]] || PY="python3"
DESKTOP_FILE="$APPDIR/trinity-fleet-command.desktop"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Trinity Fleet Command
Comment=Local Solana Sailors Command Center (dry-run default)
Exec=$PY $ROOT/desktop/launch_fleet_command.py
Icon=$ICON
Terminal=false
Categories=Office;Finance;
StartupNotify=true
EOF
chmod +x "$DESKTOP_FILE" "$ROOT/desktop/install_linux.sh" "$ROOT/desktop/launch_fleet_command.py"
cp "$DESKTOP_FILE" "$DESKDIR/Trinity Fleet Command.desktop" 2>/dev/null || true
chmod +x "$DESKDIR/Trinity Fleet Command.desktop" 2>/dev/null || true
echo "Installed $DESKTOP_FILE"
echo "Double-click Trinity Fleet Command to start http://127.0.0.1:8787"
