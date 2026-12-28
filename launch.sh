#!/bin/sh
set -e
cd "$(dirname "$0")"
python3 -m pip install --break-system-packages --prefer-binary -r requirements.txt
exec python3 app.py --port 9997 "$@"
