#!/bin/bash
# Create a clickable Trinity Fleet Command.app on the Desktop.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Desktop/Trinity Fleet Command.app"
MACOS="$APP/Contents/MacOS"
RES="$APP/Contents/Resources"
mkdir -p "$MACOS" "$RES"
cp "$ROOT/assets/trinity-sailboat-logo.icns" "$RES/AppIcon.icns" 2>/dev/null || cp "$ROOT/assets/trinity-sailboat-logo.png" "$RES/AppIcon.png"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Trinity Fleet Command</string>
  <key>CFBundleDisplayName</key><string>Trinity Fleet Command</string>
  <key>CFBundleIdentifier</key><string>xyz.trinitytrading.fleetcommand</string>
  <key>CFBundleVersion</key><string>2.0.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>launch</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
</dict>
</plist>
EOF
cat > "$MACOS/launch" <<EOF
#!/bin/bash
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
[ -x "\$PY" ] || PY="python3"
"\$PY" "$ROOT/desktop/launch_fleet_command.py"
EOF
chmod +x "$MACOS/launch" "$ROOT/desktop/install_macos.command"
echo "Created $APP"
echo "Double-click Trinity Fleet Command to start http://127.0.0.1:8787"
