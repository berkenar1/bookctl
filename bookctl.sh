#!/bin/sh
# bookctl - thin sh wrapper
# Dispatches to the Python bookctl package.
# Install: pip install -e /path/to/bookctl[all]
# Or just run this script directly.

# Allow overriding Python interpreter
PYTHON="${BOOKCTL_PYTHON:-python3}"

# Resolve the directory this script lives in
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# If installed as a package, use the entry point directly
if command -v bookctl >/dev/null 2>&1; then
    exec bookctl "$@"
fi

# Otherwise, run as a module from the source tree
export PYTHONPATH="$SCRIPT_DIR:$PYTHONPATH"
exec "$PYTHON" -m bookctl "$@"
