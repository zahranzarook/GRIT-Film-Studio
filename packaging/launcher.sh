#!/bin/bash
# GRIT Film Studio: what the app icon runs.
# Finds a Python 3.9+ (or downloads a private one, once), then starts the studio in the background
# and opens its window. If the studio is already running, it just opens the window.
APP="$(cd "$(dirname "$0")/../.." && pwd)"
SRC="$APP/Contents/Resources/studio"
export FILM_STUDIO_BUNDLE="$APP"   # where the app is, so the studio can update it in place
DATA="$HOME/.grit-film-studio"
mkdir -p "$DATA"
LOG="$DATA/launcher.log"
xattr -dr com.apple.quarantine "$APP" 2>/dev/null

# One launch at a time: extra clicks while it's starting are ignored (a stale lock older than 2 minutes is cleared).
LOCK="$DATA/.launching"
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -z "$(find "$LOCK" -maxdepth 0 -mmin +2 2>/dev/null)" ]; then exit 0; fi
  rmdir "$LOCK" 2>/dev/null; mkdir "$LOCK" 2>/dev/null
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

# Something visible right away, while the studio starts in the background.
if ! curl -s -m 1 "http://127.0.0.1:${FILM_STUDIO_PORT:-8795}/api/ping" | grep -q grit-film-studio; then
  osascript -e 'display notification "Opening… this takes a few seconds." with title "GRIT Film Studio"' >/dev/null 2>&1 &
fi

ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; }

PY=""
for c in "$DATA/tools/python/bin/python3" /opt/homebrew/bin/python3 /usr/local/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  if [ -x "$c" ] && ok "$c"; then PY="$c"; break; fi
done
# Apple's own python3 only when the developer tools are installed (otherwise macOS asks to install them).
if [ -z "$PY" ] && xcode-select -p >/dev/null 2>&1 && ok /usr/bin/python3; then PY=/usr/bin/python3; fi

if [ -z "$PY" ]; then
  osascript -e 'display notification "Getting ready for the first time. This takes about a minute." with title "GRIT Film Studio"'
  if [ "$(uname -m)" = "arm64" ]; then T=aarch64-apple-darwin; else T=x86_64-apple-darwin; fi
  URL="https://github.com/astral-sh/python-build-standalone/releases/download/20241206/cpython-3.12.8%2B20241206-$T-install_only.tar.gz"
  mkdir -p "$DATA/tools"
  if curl -fsSL --retry 3 "$URL" -o "$DATA/tools/python.tgz" >>"$LOG" 2>&1; then
    rm -rf "$DATA/tools/python" && tar -xzf "$DATA/tools/python.tgz" -C "$DATA/tools" && rm -f "$DATA/tools/python.tgz"
  fi
  PY="$DATA/tools/python/bin/python3"
  if ! ok "$PY"; then
    osascript -e 'display alert "GRIT Film Studio couldn'"'"'t get ready" message "Check your internet connection, then open the app again."'
    exit 1
  fi
fi

echo "$(date) starting with $PY" >>"$LOG"
"$PY" "$SRC/app.py" --launch >>"$LOG" 2>&1
