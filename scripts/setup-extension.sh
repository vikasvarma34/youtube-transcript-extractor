#!/bin/bash
set -eu

if [[ $# -ne 1 || ! "$1" =~ ^[a-p]{32}$ ]]; then
  echo "Usage: $0 <32-character Chrome extension ID (a–p)>" >&2
  exit 1
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
python="$root/.venv/bin/python"
launcher="$root/scripts/native-host.sh"
for executable in "$python" "$launcher"; do
  if [[ ! -f "$executable" || ! -x "$executable" ]]; then
    echo "Missing or non-executable: $executable" >&2
    exit 1
  fi
done

"$python" - "$launcher" "$1" <<'PY'
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

launcher, extension_id = sys.argv[1:]
name = "com.youtube_transcript_extractor.host"
directory = Path.home() / "Library/Application Support/Google/Chrome/NativeMessagingHosts"
directory.mkdir(parents=True, exist_ok=True)
destination = directory / f"{name}.json"
manifest = {
    "name": name,
    "description": "YouTube Transcript Extractor native host",
    "path": launcher,
    "type": "stdio",
    "allowed_origins": [f"chrome-extension://{extension_id}/"],
}
contents = json.dumps(manifest, indent=2) + "\n"
if not destination.is_file() or destination.read_text() != contents:
    with NamedTemporaryFile(mode="w", dir=directory, delete=False, encoding="utf-8") as output:
        temporary = Path(output.name)
        try:
            output.write(contents)
            output.close()
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
print(f"Native host registered at {destination}")
PY
