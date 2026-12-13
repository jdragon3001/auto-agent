#!/bin/zsh
# Build AutoAgent.app (menu bar + dashboard window) into ~/Applications.
# Opening the app starts the hub and the Mac recorder; quitting it stops them. No login items.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/Applications/AutoAgent.app"
IDENTITY="${AA_SIGN_IDENTITY:-Apple Development}"   # a stable identity keeps macOS permissions across rebuilds

(cd "$ROOT/mac-capture" && swift build -c release --product AutoAgentApp && swift build -c release --product aa-calls \
  && swift build -c release --product aa-diarize)
(cd "$ROOT/hub" && uv sync -q)

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/mac-capture/.build/release/AutoAgentApp" "$APP/Contents/MacOS/AutoAgent"
cp "$ROOT/mac-capture/.build/release/aa-calls" "$APP/Contents/MacOS/aa-calls"
cp "$ROOT/mac-capture/.build/release/aa-diarize" "$APP/Contents/MacOS/aa-diarize"

ICONSET="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$ICONSET"
for px in 16 32 128 256 512; do
  rsvg-convert -w $px -h $px "$ROOT/mac-capture/AppIcon.svg" -o "$ICONSET/icon_${px}x${px}.png"
  rsvg-convert -w $((px*2)) -h $((px*2)) "$ROOT/mac-capture/AppIcon.svg" -o "$ICONSET/icon_${px}x${px}@2x.png"
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>com.jdragon3001.autoagent.mac</string>
  <key>CFBundleName</key><string>AutoAgent</string>
  <key>CFBundleDisplayName</key><string>AutoAgent</string>
  <key>CFBundleExecutable</key><string>AutoAgent</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>26.0</string>
  <key>NSMicrophoneUsageDescription</key><string>AutoAgent transcribes the room and your calls on this Mac to notice tasks. Audio stays on this Mac and is deleted once voices are told apart.</string>
  <key>NSAudioCaptureUsageDescription</key><string>AutoAgent records the other side of calls to transcribe them. Audio stays on this Mac and is deleted once voices are told apart.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST

codesign --force --sign "$IDENTITY" "$APP/Contents/MacOS/aa-calls"
codesign --force --sign "$IDENTITY" "$APP/Contents/MacOS/aa-diarize"
codesign --force --sign "$IDENTITY" "$APP"

# Where the app finds the hub, and a PATH that reaches the claude CLI (GUI apps get a bare PATH).
CLAUDE_DIR="$(dirname "$(whence -p claude 2>/dev/null || echo "$HOME/.local/bin/claude")")"
python3 - "$ROOT" "$CLAUDE_DIR" <<'PY'
import json, os, sys
root, claude_dir = sys.argv[1], sys.argv[2]
path = ":".join(dict.fromkeys([claude_dir, os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]))
f = os.path.expanduser("~/.autoagent/app.json")
json.dump({"repo": root, "path": path}, open(f, "w"), indent=2)
os.chmod(f, 0o600)
PY
# Speaker models (~21 MB): downloaded once here; aa-diarize runs with the network disabled afterwards.
"$APP/Contents/MacOS/aa-diarize" --prepare >/dev/null 2>&1 || echo "warning: speaker models not downloaded (aa-diarize --prepare)"
echo "Built $APP"
