#!/bin/bash
set -u

scripts=$(cd -- "$(dirname -- "$0")" && pwd -P)
domain="gui/$(id -u)"
label=local.youtube-transcript-extractor
target="$domain/$label"
runtime="$scripts/../.runtime"

if status=$("$scripts/server-status.sh"); then
  echo "$status"
  exit 0
fi
if ! launchctl print "$target" >/dev/null 2>&1; then
  if lsof -nP -iTCP:8765 -sTCP:LISTEN -t >/dev/null; then
    echo "Port 8765 is already in use. No process was stopped." >&2
    exit 1
  fi
  "$scripts/setup-macos.sh" --service-only || exit 1
  if ! launchctl bootstrap "$domain" "$runtime/$label.plist"; then
    launchctl print "$target" >/dev/null 2>&1 || exit 1
  fi
fi

deadline=$((SECONDS + 15))
while (( SECONDS < deadline )); do
  if status=$("$scripts/server-status.sh"); then
    echo "$status"
    osascript -e 'display notification "Server is running on port 8765." with title "YouTube Transcript"' >/dev/null 2>&1 || true
    exit 0
  fi
  sleep 0.25
done
echo "Server did not become ready. See $runtime/server.log" >&2
exit 1
