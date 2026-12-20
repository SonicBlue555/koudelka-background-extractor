#!/bin/sh
# Linux launcher: run from a terminal (./"Extract Koudelka Backgrounds.sh") or
# mark executable and use "Run as Program" in the file manager.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 was not found. Install python3, python3-tk, numpy and Pillow,"
    echo "then run: python3 -m pip install numpy pillow"
    exit 1
fi
exec python3 extract_backgrounds.py "$@"
