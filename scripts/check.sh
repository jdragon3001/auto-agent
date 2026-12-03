#!/bin/zsh
# Run every fast check: hub tests, Swift tests, app typecheck, shared-code sync.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
print -P "%F{cyan}== hub (pytest)%f";        (cd "$ROOT/hub" && uv run pytest -q)
print -P "%F{cyan}== mac-capture (swift)%f"; (cd "$ROOT/mac-capture" && swift build -c release >/dev/null && swift test 2>&1 | tail -1)
print -P "%F{cyan}== app (tsc)%f";           (cd "$ROOT/app" && npx tsc --noEmit)
print -P "%F{cyan}== shared transcriber in sync%f"
cmp "$ROOT/mac-capture/Sources/TranscriptionKit/LiveTranscriber.swift" "$ROOT/app/modules/capture/ios/LiveTranscriber.swift" \
  || { echo "LiveTranscriber.swift differs: edit mac-capture's copy and cp it into app/modules/capture/ios/"; exit 1; }
print -P "%F{green}all checks passed%f"
