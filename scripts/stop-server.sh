#!/bin/bash
set -u

target="gui/$(id -u)/local.youtube-transcript-extractor"
if ! job=$(launchctl print "$target" 2>/dev/null); then
  echo "Server is already stopped."
  exit 0
fi
pid=$(awk '$1 == "pid" && $2 == "=" { print $3; exit }' <<< "$job")
if ! launchctl bootout "$target"; then
  if launchctl print "$target" >/dev/null 2>&1; then
    echo "Unable to unload the server service." >&2
    exit 1
  fi
fi

deadline=$((SECONDS + 35))
while launchctl print "$target" >/dev/null 2>&1 || { [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; }; do
  if (( SECONDS >= deadline )); then
    echo "Server did not stop within 35 seconds." >&2
    exit 1
  fi
  sleep 0.25
done
echo "Server stopped."
osascript -e 'display notification "Server stopped." with title "YouTube Transcript"' >/dev/null 2>&1 || true
