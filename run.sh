#!/usr/bin/env bash
# Starts the app and opens it in the browser.
set -euo pipefail
cd "$(dirname "$0")"
unset PYTHONPATH  # ROS puts packages for another Python version there
[ -d .venv ] || uv sync --python 3.12 --no-dev
exec .venv/bin/python -m app.server --open "$@"
