#!/bin/bash
# Update TalkTouch
# ================
# Double-click this file in Finder (or press Command+Down Arrow on it with
# VoiceOver). It downloads the latest version from GitHub and installs any
# new packages. Your .env settings file is never changed.

pause_and_exit() {
    echo
    read -r -p "Press Return to close this window. "
    exit "${1:-1}"
}

cd "$(dirname "$0")" || { echo "Could not open the TalkTouch folder."; pause_and_exit 1; }

echo "Updating TalkTouch..."
echo

if ! git pull --ff-only; then
    echo
    echo "The update could not be downloaded."
    echo "If the message above mentions local changes, nothing was changed."
    echo "Ask for help before trying again."
    pause_and_exit 1
fi

if [ ! -d .venv ]; then
    echo "Creating the private Python environment..."
    python3 -m venv --system-site-packages .venv \
        || { echo "Could not create the Python environment."; pause_and_exit 1; }
fi

echo
echo "Installing any new packages..."
if ! .venv/bin/python -m pip install --quiet -r requirements.txt; then
    echo "Some packages could not be installed. See MAC_SETUP_GUIDE.md."
    pause_and_exit 1
fi

echo
echo "TalkTouch is up to date."
pause_and_exit 0
