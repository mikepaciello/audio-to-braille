#!/bin/bash
# Start TalkTouch
# ===============
# Double-click this file in Finder (or press Command+Down Arrow on it with
# VoiceOver). It opens Terminal, starts TalkTouch, and opens it in your
# browser. To stop TalkTouch, close the Terminal window.

PORT=8000
URL="http://localhost:${PORT}"

pause_and_exit() {
    echo
    read -r -p "Press Return to close this window. "
    exit "${1:-1}"
}

# Work in the folder this file lives in (the project folder).
cd "$(dirname "$0")" || { echo "Could not open the TalkTouch folder."; pause_and_exit 1; }

echo "TalkTouch: Talks you can touch."
echo

# If TalkTouch is already running, just open it.
if lsof -nP -iTCP:${PORT} -sTCP:LISTEN >/dev/null 2>&1; then
    echo "TalkTouch is already running. Opening it in your browser."
    open "$URL"
    pause_and_exit 0
fi

# First run: create the private Python environment.
if [ ! -d .venv ]; then
    echo "Setting up TalkTouch for the first time. This takes a minute."
    python3 -m venv --system-site-packages .venv \
        || { echo "Could not create the Python environment. See MAC_SETUP_GUIDE.md."; pause_and_exit 1; }
    .venv/bin/python -m pip install --quiet -r requirements.txt \
        || { echo "Could not install the required packages. See MAC_SETUP_GUIDE.md."; pause_and_exit 1; }
fi

# shellcheck disable=SC1091
source .venv/bin/activate

if [ ! -f .env ]; then
    echo "Note: there is no .env settings file yet, so summaries will not work."
    echo "See \"Set your API key\" in MAC_SETUP_GUIDE.md."
    echo
fi

# Open the browser as soon as TalkTouch answers (up to 60 seconds).
(
    for _ in $(seq 1 60); do
        if curl -s -o /dev/null "$URL"; then
            open "$URL"
            exit 0
        fi
        sleep 1
    done
) &

echo "Starting TalkTouch at ${URL}"
echo "Your browser will open when it is ready."
echo "To stop TalkTouch, close this window."
echo

python3 app.py
status=$?

echo
echo "TalkTouch has stopped."
pause_and_exit "$status"
