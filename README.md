# TalkTouch

**Talks you can touch.** Convert audio, text, and live talks into braille-ready files for refreshable braille displays and embossers.

TalkTouch was previously called Audio to Braille. The repository keeps its original name, `audio-to-braille`.

## What It Does

TalkTouch is an open-source tool that converts spoken and recorded content into braille. It serves blind and deaf-blind individuals who use refreshable braille displays or braille embossers to read.

The tool supports two modes:

**Batch conversion** takes an audio recording or text transcript, generates a braille-optimized summary using Claude, and produces .BRL files (for refreshable displays) and .BRF files (for embossers, formatted at 40 cells per line, 25 lines per page).

**Live sessions** deliver real-time braille summaries during live Zoom talks. A meeting bot joins automatically and reads the meeting's closed captions. Braille summaries arrive every 2-3 minutes and are announced by the user's screen reader. (JW Conf support is planned; it needs a companion capture page that is not built yet.)

## How It Works

```
Audio file or live speech
    → Whisper (transcription)
    → Claude (braille-optimized summarization)
    → liblouis (UEB Grade 1 or Grade 2 braille translation)
    → .BRL / .BRF output
```

Braille output example:

```
Grade 1:   ,the technology exists and the need is urgent4
Grade 2:   ,! te*nology exi/s & ! ne$ is urg5t4
                                        (22% shorter)
```

## Project Structure

```
audio-to-braille/
├── app.py                  # FastAPI web application (batch + live)
├── pipeline.py             # Core pipeline (transcribe, summarize, convert)
├── chunk_accumulator.py    # Live session text buffering and segmentation
├── live_session.py         # Live session lifecycle management
├── cli.py                  # Command-line interface
├── demo.py                 # Demo with sample data (no API key needed)
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template
├── LICENSE                 # MIT License
├── MAC_SETUP_GUIDE.md      # Step-by-step Mac setup for non-developers
├── static/
│   ├── index.html          # Batch conversion web interface
│   ├── live.html           # Live session web interface
│   ├── help.html           # Help and documentation page
│   ├── styles.css          # Accessible stylesheet
│   ├── app.js              # Batch conversion client logic
│   └── live.js             # Live session client logic
├── uploads/                # Temporary upload storage (auto-created)
└── jobs/                   # Processing job output (auto-created)
```

## Quick Start

### Prerequisites

- Python 3.10 or later
- liblouis (braille translation library)
- An Anthropic API key (for Claude summarization)
- For live Zoom sessions: a Recall.ai API key

### Install

```bash
# Clone the repository
git clone https://github.com/mikepaciello/audio-to-braille.git
cd audio-to-braille

# Install liblouis
# macOS:
brew install liblouis
# Ubuntu/Debian:
sudo apt install liblouis-dev python3-louis

# Install Python dependencies
pip install -r requirements.txt

# Set your API key
export ANTHROPIC_API_KEY=your-key-here

# Run the demo (works without API key too)
python demo.py
```

### Run the Web Application

```bash
python app.py
# Open http://localhost:8000 in your browser
```

TalkTouch listens only on your own computer. To let other devices on your network reach it, set `BRAILLE_HOST=0.0.0.0` in `.env`; do this only on a network you trust, because TalkTouch has no sign-in yet.

### Run from the Command Line

```bash
# Convert an audio file
python cli.py audio recording.mp3 --style detailed --table ueb_grade2

# Convert a text file
python cli.py text transcript.txt --style brief

# Paste text directly
python cli.py text --paste --style extended
```

## Live Sessions

### Zoom (Automatic)

Live Zoom sessions use [Recall.ai](https://www.recall.ai/) meeting bots.

1. In the Recall.ai dashboard for your region, create an API key and a workspace verification secret.
2. Put the settings in a `.env` file next to `app.py` (see `.env.example`):
   - `RECALL_API_KEY` and `RECALL_REGION` (for example `us-west-2`)
   - `RECALL_WORKSPACE_VERIFICATION_SECRET` (starts with `whsec_`)
   - `BASE_URL`, your public **https** address
3. If running locally, start ngrok (`ngrok http 127.0.0.1:8000`) and use its https address as `BASE_URL`.
4. Ask the meeting host to allow closed captions (Zoom: Host caption control, "Allow Closed Captioning", and automated captions turned on).
5. Start the web app: `python app.py`, then open http://localhost:8000/live
6. Paste the Zoom meeting link and choose Start Live Session.
7. A bot named "Braille Transcriber" joins the meeting. Braille summaries appear every 2-3 minutes.
8. Choose End Session when the talk ends. The bot leaves the meeting.

Each session gets its own private webhook address, and every webhook request is checked against the Recall.ai signature when the verification secret is set. Transcript text for one session can never be delivered to another.

### JW Conf

Not available yet. JW Conf on iPhone and iPad needs a companion Mac or PC to capture the meeting audio, and that capture page is still to be built. The option is hidden until then.

## Accessibility

The web interface follows a native-first accessibility strategy:

- Native HTML elements are used wherever they provide the needed behavior. ARIA is reserved for patterns where no native HTML equivalent exists.
- All interactive elements meet the 44x44px minimum touch target size.
- Focus outlines are 3px solid on all interactive elements.
- The live braille output uses an `<output>` element with `aria-live="polite"` so screen readers announce each new segment without interrupting reading.
- Status messages use `role="alert"` for immediate announcement.
- Full keyboard navigation including Ctrl+Shift+L to jump to the latest live segment.
- WCAG 2.2 AA compliant.

## Braille Output Formats

**.BRL** — Raw braille Unicode. Open with a screen reader and refreshable braille display, or in any Unicode-capable text editor to see braille dot patterns.

**.BRF** — Braille Ready Format. ASCII braille formatted at 40 cells per line, 25 lines per page with form-feed page breaks. Standard format for braille embossers.

## Cost

The Claude API costs for this tool are minimal:

| Operation | Estimated Cost |
|---|---|
| Batch conversion (one recording) | $0.02 - $0.10 |
| Live session, 45-minute talk | $0.05 - $0.15 |
| Recall.ai bot (live Zoom) | $0.38 per 45 min |
| liblouis braille translation | Free (local) |

Even heavy usage (multiple talks per week, year-round) stays under $200/year in API costs.

## Technology

- **faster-whisper** — Local audio transcription
- **Anthropic Claude API** — Braille-optimized summarization
- **liblouis** — Industry-standard braille translation (used by NVDA, Orca, and professional services)
- **FastAPI** — Async web backend with Server-Sent Events
- **Recall.ai** — Meeting bot service for live Zoom transcript capture

## License

MIT License. See [LICENSE](LICENSE) for details.

## Contributing

Contributions are welcome. Please ensure any changes maintain WCAG 2.2 AA compliance and follow the native-first accessibility approach described above.
