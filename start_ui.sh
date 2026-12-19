#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ -x ".venv/bin/python" ]]; then
    PYTHON_EXE=".venv/bin/python"
else
    PYTHON_EXE="python3"
fi

echo "============================================================"
echo "  KHỞI CHẠY GIAO DIỆN WEB - TIKTOK CHILL LYRIC STUDIO"
echo "============================================================"
echo ""

exec "$PYTHON_EXE" web/server.py --open-browser "$@"
