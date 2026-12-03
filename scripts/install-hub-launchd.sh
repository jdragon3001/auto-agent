#!/bin/zsh
# Keep the autoagent hub running in the background (starts at login, restarts if it dies).
#
# iMessage needs Full Disk Access for the program that reads ~/Library/Messages/chat.db.
# A launchd job is not Terminal, so it does NOT inherit Terminal's access. After installing,
# open System Settings → Privacy & Security → Full Disk Access, click +, press ⌘⇧G and add
# the Python binary this script prints. Then: launchctl kickstart -k gui/$UID/com.autoagent.hub
set -euo pipefail
HUB="$(cd "$(dirname "$0")/../hub" && pwd)"
UV="$(command -v uv)"
PLIST="$HOME/Library/LaunchAgents/com.autoagent.hub.plist"
LOG="$HOME/.autoagent/hub.log"
mkdir -p "$HOME/.autoagent" "$HOME/Library/LaunchAgents"
(cd "$HUB" && "$UV" sync -q)
PY="$(cd "$HUB" && "$UV" run python -c 'import os,sys; print(os.path.realpath(sys.executable))')"

cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.autoagent.hub</string>
  <key>ProgramArguments</key><array>
    <string>$HUB/.venv/bin/autoagent</string><string>-v</string><string>serve</string>
  </array>
  <key>WorkingDirectory</key><string>$HUB</string>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
PL

launchctl bootout "gui/$UID/com.autoagent.hub" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$PLIST"
echo "installed $PLIST"
echo "Grant Full Disk Access to: $PY"
echo "Logs: $LOG    Stop: launchctl bootout gui/$UID/com.autoagent.hub"
