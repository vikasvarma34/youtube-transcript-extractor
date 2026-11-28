#!/bin/bash
set -eu

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
exec "$PWD/.venv/bin/python" -m app.native_host
