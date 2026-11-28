#!/bin/bash
set -u

target="gui/$(id -u)/local.youtube-transcript-extractor"
job=$(launchctl print "$target" 2>/dev/null) || {
  echo "Server is stopped."
  exit 1
}
pid=$(awk '$1 == "pid" && $2 == "=" { print $3; exit }' <<< "$job")
if [[ -n "$pid" ]] &&
   lsof -nP -a -p "$pid" -iTCP@127.0.0.1:8765 -sTCP:LISTEN -t >/dev/null &&
   [[ $(curl -fsS --max-time 1 http://127.0.0.1:8765/health 2>/dev/null) == '{"status":"ok"}' ]]; then
  echo "Server is running at http://127.0.0.1:8765/ (PID $pid)."
  exit 0
fi

echo "Server service is loaded but not healthy."
exit 2
