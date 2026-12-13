#!/bin/bash
# Trader-Log for Mac: double-click this file in Finder.
#
# A Terminal window opens (keep it open while you use the app; close it to quit)
# and your browser opens on the app. This is the Mac version of TraderLog.exe.
#
# The first start makes a private Python folder called "venv" next to this file
# and installs what the app needs (a few minutes, once). After that it starts in
# a few seconds.
#
# Your data lives in ~/Library/Application Support/TradingJournal, outside this
# folder, so updating the code (git pull) never touches it.
#
# Want an app icon for the Dock or Launchpad? Run tools/make_mac_app.sh once.

cd "$(dirname "$0")" || exit 1
printf '\033]0;Trader-Log - close this window to quit\007'

fail() {
    echo
    echo "$1"
    echo
    read -r -p "Press Enter to close this window..." _
    exit 1
}

# ---- 1. Find Python 3.11 or newer -------------------------------------------
PY=""
if [ -x "venv/bin/python" ]; then
    PY="venv/bin/python"
elif [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
fi

if [ -z "$PY" ]; then
    BASEPY=""
    for cand in python3.12 python3.13 python3.11 python3 \
                /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.11 \
                /usr/local/bin/python3.12 /usr/local/bin/python3.13 /usr/local/bin/python3.11 \
                /Library/Frameworks/Python.framework/Versions/3.12/bin/python3; do
        if command -v "$cand" >/dev/null 2>&1 &&
           "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
            BASEPY="$cand"
            break
        fi
    done
    if [ -z "$BASEPY" ]; then
        fail "Python 3.11 or newer is not installed on this Mac.
  1. Go to https://www.python.org/downloads/macos/ and download Python 3.12
     (or, with Homebrew:  brew install python@3.12).
  2. Run the installer.
  3. Double-click TraderLog.command again."
    fi
    echo "Setting up a private Python folder (venv). This happens once..."
    "$BASEPY" -m venv venv || fail "Could not make the venv folder."
    PY="venv/bin/python"
fi

# ---- 2. Install what the app needs (only when requirements.txt changes) ------
if ! cmp -s requirements.txt venv/requirements.installed 2>/dev/null; then
    echo "Installing what the app needs. The first time takes a few minutes..."
    "$PY" -m pip install --disable-pip-version-check -q -r requirements.txt \
        || fail "Installing failed. Take a screenshot of this window and send it to Claude."
    [ -d venv ] && cp requirements.txt venv/requirements.installed
fi

# ---- 3. Start the app ---------------------------------------------------------
export TRADING_JOURNAL_DESKTOP=1
# The update banner points at the Windows zip; on a Mac, update with git pull.
export UPDATE_CHECK="${UPDATE_CHECK:-0}"
echo
echo "Starting Trader-Log. Your browser opens in a moment."
echo "Leave this window open while you use the app. Close it to quit."
echo
"$PY" launcher.py "$@" || fail "Something went wrong. Take a screenshot of this window and send it to Claude."
