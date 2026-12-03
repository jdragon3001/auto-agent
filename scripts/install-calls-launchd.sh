#!/bin/zsh
# Start aa-calls at login so calls on this Mac are recorded and transcribed automatically.
#
# Permissions: a launchd job is its own app to macOS. After installing, the first call will
# prompt for Microphone and "Screen & System Audio Recording" for aa-calls; allow both
# (System Settings → Privacy & Security). Logs: ~/.autoagent/aa-calls.log
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
(cd "$ROOT/mac-capture" && swift build -c release >/dev/null)
BIN="$ROOT/mac-capture/.build/release/aa-calls"
PLIST="$HOME/Library/LaunchAgents/com.autoagent.calls.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.autoagent"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.autoagent.calls</string>
  <key>ProgramArguments</key><array><string>$BIN</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/.autoagent/aa-calls.log</string>
  <key>StandardErrorPath</key><string>$HOME/.autoagent/aa-calls.log</string>
</dict></plist>
PL
launchctl bootout "gui/$UID/com.autoagent.calls" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$PLIST"
echo "installed $PLIST   (stop: launchctl bootout gui/$UID/com.autoagent.calls)"
