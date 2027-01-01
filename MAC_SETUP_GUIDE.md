# Mac Setup Guide

This guide walks you through setting up TalkTouch (formerly Audio to Braille) on a Mac. No programming experience is needed.

## Everyday use: no typing needed

Once TalkTouch is set up, two files in the project folder do the work for you. Double-click them in Finder, or select one and press Command+Down Arrow with VoiceOver.

- **Start TalkTouch.command** starts TalkTouch and opens it in your browser. To stop TalkTouch, close the Terminal window it opens. (If macOS asks whether to end the running process, choose Terminate.)
- **Update TalkTouch.command** downloads the latest version from GitHub and installs any new packages. Your settings file is never changed.

You can drag either file to the Dock or the Desktop for quick access (hold Command+Option while dragging to make an alias).

If you downloaded TalkTouch with `git clone` (Step 5), the launchers open straight away. If you downloaded it as a ZIP file instead, recent versions of macOS (Sequoia and later) block them the first time, and right-clicking no longer gets past the warning. To allow a launcher:

1. Double-click it once and dismiss the warning.
2. Open System Settings, then Privacy & Security.
3. Near the bottom, under Security, choose Open Anyway next to the launcher's name, then confirm. You may be asked for your Mac password.

You only need to do this once for each launcher.

## One-time setup

### Step 1: Open Terminal

Terminal is a built-in Mac application. Press Command+Space, type "Terminal", and press Return.

### Step 2: Check Python

Type this command and press Return:

```
python3 --version
```

You need Python 3.10 or later. If you see an older version or an error, install Python from [python.org downloads](https://www.python.org/downloads/).

### Step 3: Install Homebrew (if not already installed)

Homebrew is a package manager for the Mac. Check whether it is installed:

```
brew --version
```

If you get "command not found", install it:

```
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Follow the on-screen instructions. You may need to enter your Mac password.

### Step 4: Install liblouis

liblouis is the braille translation library. Its Python bindings come with it.

```
brew install liblouis
```

### Step 5: Download the project

```
git clone https://github.com/mikepaciello/audio-to-braille.git
cd audio-to-braille
```

### Step 6: Create the private Python environment and install packages

Newer versions of macOS and Homebrew block installing packages into the system's Python (you would see "externally-managed-environment"). TalkTouch therefore uses its own private environment, in a hidden `.venv` folder inside the project:

```
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`--system-site-packages` lets the environment use the liblouis bindings installed by Homebrew. After `source .venv/bin/activate`, the Terminal line starts with `(.venv)`.

### Step 7: Set your API key

TalkTouch needs an Anthropic API key for Claude summaries. Create one in the [Claude Console API keys page](https://console.anthropic.com/settings/keys): choose Create key, and if the dialog offers other ways to connect, choose "Somewhere else" or "Continue with an API key". The Console shows the full key only once, so save it in your password manager.

To put the key in without typing it or showing it on screen:

1. In Terminal, in the TalkTouch folder, run:
   ```
   python3 set_api_key.py
   ```
2. It asks you to paste the key. Copy your key (it starts with `sk-ant-`), return to Terminal, and press Command+V. Nothing appears on screen; that is deliberate.
3. Press Return. It replies "Saved." and shows the key's last four characters. Compare those with the key in the Claude Console.

If `.env` doesn't exist yet, the script creates it from `.env.example`. If what you pasted doesn't look like an Anthropic key, it changes nothing and says so.

The same steps replace an old key with a new one.

### When your API key is about to expire

Anthropic emails you before a key expires. Create a new key in the Claude Console, put it in `.env` with the steps above, run `python3 demo.py` to confirm it works, then delete the old key in the Console. Only open the Console directly, never through a link in an email.

Never paste the key itself into Terminal, a chat, or an email. The `.env` file stays on your Mac; Git is set never to upload it.

### Step 8: Run the demo

```
python3 demo.py
```

The first line says "TalkTouch Demo", and braille files appear in the `demo_output` folder. If it says "No API key set", it uses a sample summary instead; check Step 7.

### Step 9: Run the web application

Double-click **Start TalkTouch.command**, or in Terminal:

```
python3 app.py
```

Then open your web browser at [http://localhost:8000](http://localhost:8000).

## Command cheat sheet

You only need these when working in Terminal. Run the first two lines each time you open a new Terminal window for TalkTouch.

| Command | What it does |
| --- | --- |
| `cd ~/audio-to-braille` | Go to the TalkTouch folder |
| `source .venv/bin/activate` | Switch on TalkTouch's private Python environment |
| `python3 app.py` | Start the web app (stop it with Control+C) |
| `python3 demo.py` | Run a quick test conversion |
| `git pull` | Download the latest version from GitHub |
| `pip install -r requirements.txt` | Install any new packages after an update |
| Control+C | Stop whatever is running, or cancel a half-typed command |

If Terminal seems to ignore you, or the line starts with `>`, it is waiting for the end of a command (often a missing quotation mark). Press Control+C to start again.

## Sharing with testers (optional)

**Caution:** TalkTouch does not yet have sign-in or a usage limit. Anyone with the link can run conversions on your API account. Share a link only with people you trust, only while testing, and turn it off afterwards.

To let someone else reach the app from their device, use ngrok:

```
brew install ngrok
ngrok http 127.0.0.1:8000
```

ngrok displays a public https address. Share that address with your tester. The tunnel stays open only while ngrok runs; press Control+C to close it.

For live Zoom sessions, put the ngrok https address in `BASE_URL` in your `.env` file, then restart TalkTouch.

## Troubleshooting

**"externally-managed-environment"**: You ran `pip3 install` outside the private environment. Run `source .venv/bin/activate` first (Step 6).

**"No module named louis"**: Install liblouis with Homebrew (Step 4) and make sure the environment was created with `--system-site-packages`. Do not run `pip install louis`: the package of that name on PyPI is an empty placeholder, not the braille library.

Homebrew installs the braille library for its own Python version. If your `python3` is a different version, the library is not found. To fix it, delete the `.venv` folder and create it again with Homebrew's Python, for example `$(brew --prefix python)/bin/python3 -m venv --system-site-packages .venv`, then repeat Step 6. The same fix applies if braille stops working after a Homebrew upgrade.

**"No API key set"**: The `.env` file is missing or has no key. See Step 7.

**Port 8000 already in use**: TalkTouch may already be running. Start TalkTouch.command detects this and opens it in your browser. Otherwise, stop the other program or run `uvicorn app:app --port 8001`.

**VoiceOver not reading the live braille output**: In VoiceOver Utility, go to Web and check that "Automatically read web content" is turned on.
