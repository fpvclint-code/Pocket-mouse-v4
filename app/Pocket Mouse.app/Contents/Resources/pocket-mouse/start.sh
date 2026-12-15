#!/bin/bash
# Runs inside Terminal (started by "Start Pocket Mouse.command").
# Does first-run setup, prints diagnostics, then runs Pocket Mouse.

SRC="${PM_SRC:-$(cd "$(dirname "$0")" && pwd)}"
SUPPORT="$HOME/Library/Application Support/Pocket Mouse"
VENV="$SUPPORT/venv"
CONFIG="$SUPPORT/config.json"
LOG="$HOME/Library/Logs/Pocket Mouse.log"
LOCK="$SUPPORT/lock"
LAUNCHING="$SUPPORT/launching"

mkdir -p "$SUPPORT" "$HOME/Library/Logs"
printf '\033]0;Pocket Mouse\007'
# log everything shown in the window too
exec > >(tee -a "$LOG") 2>&1

# single copy
if ! mkdir "$LOCK" 2>/dev/null; then
  OLD="$(cat "$LOCK/pid" 2>/dev/null)"
  if [ -n "$OLD" ] && [ "$OLD" != "$$" ] && kill -0 "$OLD" 2>/dev/null; then
    echo "Pocket Mouse is already running in another Terminal window."
    exit 0
  fi
  rm -rf "$LOCK"; mkdir "$LOCK" 2>/dev/null
fi
echo $$ > "$LOCK/pid"
rm -f "$LAUNCHING" "$SUPPORT/port"

PY_PID=""
cleanup() {
  [ -n "$PY_PID" ] && kill "$PY_PID" 2>/dev/null
  if [ "$(cat "$LOCK/pid" 2>/dev/null)" = "$$" ]; then rm -rf "$LOCK"; fi
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] Pocket Mouse stopped."
}
trap 'exit 0' TERM INT HUP
trap cleanup EXIT

echo "======================================================"
echo " Pocket Mouse is running."
echo " Close this window or press Ctrl+C to quit."
echo " Your settings page opens in your browser."
echo "======================================================"
echo

pick_python() {
  local c
  for c in /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/bin/python3; do
    [ -x "$c" ] || continue
    if [ "$c" = "/usr/bin/python3" ] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then continue; fi
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
      echo "$c"; return 0
    fi
  done
  return 1
}

venv_ok() { [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c "import hid, pynput" >/dev/null 2>&1; }

if ! venv_ok; then
  echo "First-time setup: installing Pocket Mouse's parts (needs internet, about a minute)."
  PYBIN="$(pick_python)" || { echo "Python 3 is missing. Install it from https://www.python.org/downloads/macos/ and open Pocket Mouse again."; read -r -p "Press Return to close."; exit 1; }
  echo "Using Python: $PYBIN"
  rm -rf "$VENV"
  "$PYBIN" -m venv "$VENV" || { echo "Could not create the Python environment."; read -r -p "Press Return to close."; exit 1; }
  "$VENV/bin/python" -m pip install --upgrade pip >/dev/null 2>&1
  if ! "$VENV/bin/python" -m pip install -r "$SRC/requirements.txt"; then
    rm -rf "$VENV"
    echo; echo "Setup failed. Check your internet connection, close this window and open Pocket Mouse again."
    read -r -p "Press Return to close."; exit 1
  fi
  "$VENV/bin/python" -m pip install "pygame>=2.1" >/dev/null 2>&1 || echo "(optional pygame not installed - fine)"
  if ! venv_ok; then
    rm -rf "$VENV"
    echo "Setup finished but Pocket Mouse's parts won't load. Close this window and try again."
    read -r -p "Press Return to close."; exit 1
  fi
  echo "Setup done."
  echo
fi

if [ ! -f "$CONFIG" ]; then
  cp "$SRC/config.json" "$CONFIG"
  echo "Created settings file: $CONFIG"
fi

echo "--- Check ---"
"$VENV/bin/python" "$SRC/diagnose.py" "$CONFIG"
echo "--------------"
echo

"$VENV/bin/python" -u "$SRC/pocket_mouse.py" --config "$CONFIG" --ui --port-file "$SUPPORT/port" &
PY_PID=$!
wait "$PY_PID"
code=$?
PY_PID=""
echo
if [ $code -ne 0 ] && [ $code -ne 130 ] && [ $code -ne 143 ]; then
  echo "Pocket Mouse stopped with an error (code $code). Log: ~/Library/Logs/Pocket Mouse.log"
  read -r -p "Press Return to close."
else
  echo "Pocket Mouse stopped. You can close this window."
fi
exit 0
