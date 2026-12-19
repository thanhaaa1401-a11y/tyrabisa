#!/bin/bash
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [ -f "$PROJECT_DIR/.venv/bin/python3" ]; then
    PYTHON_CMD="$PROJECT_DIR/.venv/bin/python3"
elif [ -f "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3" ]; then
    PYTHON_CMD="/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
else
    PYTHON_CMD="python3"
fi

echo "=========================================================="
echo "    CHẠY TRỰC TIẾP TRỢ LÝ ĐĂNG BÀI BĐS (CLI)              "
echo "=========================================================="
"$PYTHON_CMD" run_now.py
