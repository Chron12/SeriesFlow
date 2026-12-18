#!/usr/bin/env bash
# Lint and test the project. Uses $PYTHON if set, otherwise python3.
# Exits non-zero if flake8 or pytest fails.
cd "$(dirname "$0")/.." || exit 1
PY="${PYTHON:-python3}"
status=0

"$PY" -m flake8 episeerr.py media_processor.py episeerr_utils.py sonarr_utils.py tests/ || status=1
"$PY" -m pytest -q tests || status=1

exit $status
