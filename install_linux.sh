#!/bin/sh
# Set up MediaFlo on Linux. Uses Python 3.10 or newer if the system has it;
# otherwise installs Python 3.15 for your user only (no sudo) with uv.
set -eu

PROJECT=$(cd "$(dirname "$0")" && pwd)

find_python() {
    for candidate in python3 python3.15 python3.14 python3.13 python3.12 python3.11 python3.10; do
        if command -v "$candidate" >/dev/null 2>&1 &&
           "$candidate" -c 'import sys, venv; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
            command -v "$candidate"
            return 0
        fi
    done
    return 1
}

if PYTHON=$(find_python); then
    exec "$PYTHON" "$PROJECT/install_linux.py"
fi

echo "Python 3.10 or newer was not found. Installing Python 3.15 for your user..."
UV=$(command -v uv || true)
if [ -z "$UV" ]; then
    UV="$HOME/.local/bin/uv"
    if [ ! -x "$UV" ]; then
        if command -v curl >/dev/null 2>&1; then
            curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh
        elif command -v wget >/dev/null 2>&1; then
            wget -qO- https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh
        else
            echo "MediaFlo setup needs curl or wget to download Python. Install one and run this script again." >&2
            exit 1
        fi
    fi
fi

"$UV" python install 3.15
PYTHON=$("$UV" python find 3.15)
exec "$PYTHON" "$PROJECT/install_linux.py"
