#!/bin/sh
# macOS launcher: double-click (or drag disc image(s) onto it) to run the extractor.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 was not found. Install it from https://www.python.org/downloads/"
    echo "then run: python3 -m pip install numpy pillow"
    printf "Press Enter to close..."
    read _
    exit 1
fi
exec python3 extract_backgrounds.py "$@"
