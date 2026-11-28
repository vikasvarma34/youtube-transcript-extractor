#!/bin/bash
set -eu
umask 077

root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
runtime="$root/.runtime"
label=local.youtube-transcript-extractor
[[ -x "$root/.venv/bin/python" ]] || { echo "Missing $root/.venv/bin/python" >&2; exit 1; }
mkdir -p "$runtime"

# Generate outside LaunchAgents so the service is never loaded automatically at login.
plist=$(mktemp "$runtime/service.XXXXXX")
trap 'rm -f "$plist"' EXIT
root_xml=$(printf '%s' "$root" | sed 's/\&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g')
cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>RunAtLoad</key><true/>
  <key>ProgramArguments</key>
  <array>
    <string>$root_xml/.venv/bin/python</string>
    <string>-m</string><string>uvicorn</string><string>app.main:app</string>
    <string>--host</string><string>127.0.0.1</string>
    <string>--port</string><string>8765</string>
    <string>--workers</string><string>1</string>
  </array>
  <key>WorkingDirectory</key><string>$root_xml</string>
  <key>StandardOutPath</key><string>$root_xml/.runtime/server.log</string>
  <key>StandardErrorPath</key><string>$root_xml/.runtime/server.log</string>
  <key>ExitTimeOut</key><integer>30</integer>
</dict>
</plist>
PLIST
plutil -lint "$plist" >/dev/null
mv -f "$plist" "$runtime/$label.plist"
if [[ ${1:-} == --service-only ]]; then exit 0; fi

cat > "$runtime/chrome-bookmarks.html" <<'BOOKMARKS'
<!DOCTYPE NETSCAPE-Bookmark-file-1>
<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">
<TITLE>Bookmarks</TITLE>
<H1>Bookmarks</H1>
<DL><p>
  <DT><H3>YouTube Transcript</H3>
  <DL><p>
    <DT><A HREF="shortcuts://run-shortcut?name=YouTube%20Transcript%20-%20Start%20Server">Start Server</A>
    <DT><A HREF="shortcuts://run-shortcut?name=YouTube%20Transcript%20-%20Stop%20Server">Stop Server</A>
    <DT><A HREF="http://127.0.0.1:8765/">Open Transcript Extractor</A>
  </DL><p>
</DL><p>
BOOKMARKS
printf 'Chrome bookmark import file: %s\n' "$runtime/chrome-bookmarks.html"
printf 'YouTube Transcript - Start Server: /bin/bash "%s/scripts/start-server.sh"\n' "$root"
printf 'YouTube Transcript - Stop Server: /bin/bash "%s/scripts/stop-server.sh"\n' "$root"
