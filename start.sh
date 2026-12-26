#!/usr/bin/env bash
# Start NEX on Linux and macOS.
#
# The first run creates an isolated virtual environment and installs the
# dependencies listed in requirements.txt. Extra arguments are passed to app.py
# (for example: ./start.sh --port 9000).

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_DIR="${VENV_DIR:-$SCRIPT_DIR/.venv}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "Error: $PYTHON_BIN was not found. Install Python 3.11+ or set PYTHON_BIN." >&2
    exit 1
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    echo "Creating Python environment in $VENV_DIR"
    "$PYTHON_BIN" -m venv "$VENV_DIR" || {
        echo "Error: unable to create a virtual environment. Install your distro's python3-venv package." >&2
        exit 1
    }
fi

echo "Checking Python dependencies..."
"$VENV_DIR/bin/python" -m pip install --disable-pip-version-check -r requirements.txt

# NEX_PORT sets the default; an explicit --port argument can override it.
exec "$VENV_DIR/bin/python" app.py --port "${NEX_PORT:-9997}" "$@"
