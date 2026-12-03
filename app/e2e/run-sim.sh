#!/bin/zsh
# End-to-end test on a simulator against the live hub.
# usage: e2e/run-sim.sh <simulator-udid>   (app must be built: ios/build/sim/...)
set -euo pipefail
SIM="$1"
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HERE/../ios/build/sim/Build/Products/Release-iphonesimulator/autoagent.app"
BID=com.jdragon3001.autoagent
LINK="$(grep -o 'autoagent://pair?[^ ]*' ~/.autoagent/links.txt)"

step() { print -P "%F{cyan}== $1%f"; }
reset_app() {
  xcrun simctl terminate "$SIM" $BID 2>/dev/null || true
  xcrun simctl uninstall "$SIM" $BID 2>/dev/null || true
  xcrun simctl keychain "$SIM" reset           # iOS keeps Keychain items across uninstall
  xcrun simctl install "$SIM" "$APP"
}
open_link() { xcrun simctl openurl "$SIM" "$1"; sleep 4; }

step "foreign hub link asks for confirmation; Cancel keeps app unpaired"
reset_app
open_link "autoagent://pair?url=https%3A%2F%2Fattacker.example&token=x"
maestro --device "$SIM" test "$HERE/confirm-cancel.yaml"

step "plain-http link is rejected without a prompt"
open_link "autoagent://pair?url=http%3A%2F%2Fattacker.example&token=x"
maestro --device "$SIM" test "$HERE/assert-no-prompt.yaml"

step "real hub link: confirm, pair, send a note through the native uploader"
open_link "$LINK"
maestro --device "$SIM" test "$HERE/confirm-pair-and-note.yaml"
print -P "%F{green}all e2e flows passed%f"
