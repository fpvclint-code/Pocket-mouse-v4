#!/bin/bash
# Pocket Mouse - show live stick and switch numbers.
TOP="$(cd "$(dirname "$0")" && pwd)" || exit 1
if [ ! -f "$TOP/Start Pocket Mouse.command" ]; then
  echo "Can't find 'Start Pocket Mouse.command'. Please keep all the files together."
  read -r -p "Press Return to close."
  exit 1
fi
echo "Test My Radio: move one stick or flip one switch at a time and watch the numbers."
echo "Press Control-C to stop."
echo
exec /bin/bash "$TOP/Start Pocket Mouse.command" --show
