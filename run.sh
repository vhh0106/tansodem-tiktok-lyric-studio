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
echo "  HỆ THỐNG TẠO VIDEO TIKTOK LYRIC CHILL TỰ ĐỘNG (1-CLICK)"
echo "============================================================"
echo ""

exec "$PYTHON_EXE" run_auto.py "$@"
