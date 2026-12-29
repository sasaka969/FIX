#!/bin/sh
cd "$(dirname "$0")" || exit 1
# Let the launcher select or repair its private .venv; do not reuse stale venv folders.
exec python3 mangatool.py "$@"
