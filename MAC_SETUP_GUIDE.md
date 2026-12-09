# Mac Setup Guide

This guide walks you through setting up TalkTouch (formerly Audio to Braille) on a Mac. No programming experience is needed.

## Step 1: Open Terminal

Terminal is a built-in Mac application. You can find it by pressing Command+Space, typing "Terminal", and pressing Enter.

## Step 2: Check Python

macOS comes with Python, but you may need a newer version. Type this command and press Enter:

```
python3 --version
```

You need Python 3.10 or later. If you see an older version or an error, install Python from https://www.python.org/downloads/

## Step 3: Install Homebrew (if not already installed)

Homebrew is a package manager for Mac. Check if it is installed:

```
brew --version
```

If you get "command not found", install it:

```
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Follow the on-screen instructions. You may need to enter your Mac password.

## Step 4: Install liblouis

liblouis is the braille translation library. Install it with:

```
brew install liblouis
```

## Step 5: Download the Project

```
git clone https://github.com/mikepaciello/audio-to-braille.git
cd audio-to-braille
```

## Step 6: Install Python Dependencies

```
pip3 install -r requirements.txt
```

## Step 7: Set Your API Key

You need an Anthropic API key for Claude summarization. Once you have one:

```
export ANTHROPIC_API_KEY=your-key-here
```

To make this permanent, add it to your shell profile:

```
echo 'export ANTHROPIC_API_KEY=your-key-here' >> ~/.zshrc
```

## Step 8: Run the Demo

Test that everything works:

```
python3 demo.py
```

You should see braille output in the demo_output folder.

## Step 9: Run the Web Application

```
python3 app.py
```

Open your web browser and go to http://localhost:8000

The web interface is fully accessible with VoiceOver. Press Command+F5 to enable VoiceOver if it is not already running.

## Step 10: Share with Testers (Optional)

To let someone else access the app from their device, use ngrok:

```
brew install ngrok
ngrok http 8000
```

ngrok will display a public URL (like https://abc123.ngrok.io). Share that URL with your tester. The ngrok tunnel must stay open while they are using it.

For live Zoom sessions with ngrok, set the BASE_URL environment variable to the ngrok URL before starting the app:

```
export BASE_URL=https://abc123.ngrok.io
python3 app.py
```

## Troubleshooting

**"No module named louis"** — Make sure liblouis is installed (Step 4) and that the Python bindings match your Python version. Try: `pip3 install louis`

**"ANTHROPIC_API_KEY not set"** — Run the export command from Step 7 in the same Terminal window where you run the app.

**Port 8000 already in use** — Another application is using that port. Either stop it or run TalkTouch on a different port: `uvicorn app:app --port 8001`

**VoiceOver not reading the live braille output** — Make sure VoiceOver is set to read live regions. In VoiceOver Utility, go to Web and check that "Automatically read web content" is enabled.
