#!/bin/bash
# Pocket Mouse - double-click to start. Installs itself the first time.

TOP="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$TOP" || exit 1
APP="$TOP/Other files"

pause_close() {
  echo
  read -r -p "Press Return to close."
}

fail() {
  echo
  echo "$1"
  pause_close
  exit 1
}

# Remove the "downloaded from the internet" flag so macOS doesn't block the files.
xattr -dr com.apple.quarantine "$TOP" 2>/dev/null

echo "=== Pocket Mouse ==="

if [ ! -f "$APP/pocket_mouse.py" ]; then
  fail "Some files are missing. Please unzip the download again and keep all the files together."
fi

VENV="$TOP/.venv"
PY="$VENV/bin/python"

installed() {
  [ -x "$PY" ] && "$PY" -c "import pygame, pynput, hid" >/dev/null 2>&1
}

if ! installed; then
  echo "First-time setup. This takes a minute and needs the internet."
  echo

  if ! command -v python3 >/dev/null 2>&1; then
    fail "Python 3 is not installed. Install it from https://www.python.org/downloads/ and then double-click 'Start Pocket Mouse' again."
  fi
  if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
    # macOS shows an install pop-up for its own Python if the developer tools are missing.
    fail "Python 3 is missing or too old. If a pop-up asks to install 'command line developer tools', click Install, wait for it to finish, and double-click 'Start Pocket Mouse' again. Otherwise install Python from https://www.python.org/downloads/."
  fi

  if [ ! -x "$PY" ]; then
    echo "Preparing..."
    rm -rf "$VENV"
    if ! python3 -m venv "$VENV"; then
      fail "Couldn't prepare Python. Please try again."
    fi
  fi

  # Upgrade pip first: the old pip that comes with macOS can't install some packages.
  echo "Updating the installer..."
  "$PY" -m pip install --upgrade pip >/dev/null 2>&1 || echo "(Couldn't update the installer - carrying on.)"

  echo "Installing the parts Pocket Mouse needs..."
  if ! "$PY" -m pip install "pygame>=2.1" "pynput>=1.7" "hidapi>=0.14"; then
    echo
    echo "Trying once more..."
    "$PY" -m pip install --upgrade pip >/dev/null 2>&1
    if ! "$PY" -m pip install "pygame>=2.1" "pynput>=1.7" "hidapi>=0.14"; then
      fail "Install failed. Check your internet connection and double-click 'Start Pocket Mouse' again."
    fi
  fi

  if ! installed; then
    fail "Something went wrong during setup. Please double-click 'Start Pocket Mouse' again."
  fi
  echo "Setup finished."
  echo
fi

chmod +x "$TOP"/*.command 2>/dev/null

if pgrep -f "pocket_mouse.py" >/dev/null 2>&1; then
  echo "Note: Pocket Mouse may already be running in another window. If so, close that one first."
  echo
fi

if [ "$(uname)" = "Darwin" ]; then
  IS_SHOW=0
  for arg in "$@"; do
    [ "$arg" = "--show" ] && IS_SHOW=1
    [ "$arg" = "--list" ] && IS_SHOW=1
  done
  "$PY" "$APP/pocket_mouse.py" --check-input || { pause_close; exit 1; }
  if [ $IS_SHOW -eq 0 ]; then
    "$PY" "$APP/pocket_mouse.py" --check-accessibility || { pause_close; exit 1; }
  fi
fi

echo "Starting... Press Control-C in this window to stop."
echo
"$PY" "$APP/pocket_mouse.py" "$@"
status=$?
if [ $status -ne 0 ]; then
  pause_close
fi
exit $status
