# Audio to Braille

**AI-powered pipeline that converts audio talks and lectures into braille-ready files for refreshable braille displays and embossers.**

Upload a lecture recording, a video file, or paste a transcript. The pipeline transcribes the audio, generates a braille-optimized summary using Claude, and outputs .BRL and .BRF files ready for any refreshable braille display or embosser.

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                    Web Interface (WCAG 2.2 AA)               │
│       Native HTML semantics · Keyboard navigable · Screen    │
│       reader accessible · High contrast · Skip links         │
└────────────────────────────┬─────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────┐
│                   FastAPI Backend (async)                     │
│        Batch processing · SSE progress · File management     │
└──┬───────────────┬─────────────────┬────────────────────┬────┘
   │               │                 │                    │
   ▼               ▼                 ▼                    ▼
┌────────┐   ┌──────────┐   ┌──────────────┐   ┌──────────────┐
│Whisper │   │  Claude   │   │   liblouis   │   │    Export     │
│(local) │   │  (API)    │   │ (open source)│   │  .BRL .BRF   │
│        │   │           │   │              │   │  .TXT .JSON   │
│ Audio  │──▶│ Transcript│──▶│   Summary    │──▶│  .ZIP         │
│ → Text │   │ → Summary │   │  → Braille   │   │              │
└────────┘   └──────────┘   └──────────────┘   └──────────────┘
  Stage 1       Stage 2        Stage 3            Stage 4
```

## Features

**Pipeline**
- Audio transcription via faster-whisper (runs locally, 99+ languages)
- AI summarization via Claude, optimized for linear braille reading
- Braille translation via liblouis (UEB Grade 1 and 2, 150+ language tables)
- Output in .BRL (raw braille), .BRF (page-formatted), and plain text

**Supported Input Formats**
- Audio: MP3, WAV, M4A, OGG, FLAC, WMA, AAC, OPUS, WebM
- Video: MP4, MOV, MKV (audio track is extracted automatically)
- Text: TXT, MD, SRT, VTT
- Paste: Direct transcript paste via the web interface

**Web Interface**
- Batch upload: process multiple files in one go
- Paste transcript mode: skip audio, summarize text directly
- Real-time progress via Server-Sent Events
- Download individual files or everything as a ZIP

**Accessibility (WCAG 2.2 AA)**
- Native HTML semantics first, ARIA only where no native equivalent exists
- Full keyboard navigation with visible focus indicators
- Skip links to main content, form, and results
- Screen reader announcements for all state changes
- Minimum 44px touch targets
- Color contrast ratios 7:1+ (AAA) for body text
- prefers-reduced-motion and prefers-contrast: more supported

## Quick Start

### Prerequisites

- Python 3.10+
- liblouis (system package)
- An Anthropic API key

### Mac Users

A detailed step-by-step Mac setup guide is included for non-developers. See **MAC_SETUP_GUIDE.md** for instructions that walk through every step from opening Terminal to running your first conversion.

### Install

```bash
# Clone the repository
git clone https://github.com/your-org/audio-to-braille.git
cd audio-to-braille

# Install system dependency (liblouis)
# Ubuntu/Debian:
sudo apt install liblouis-dev liblouis-bin python3-louis
# macOS:
brew install liblouis && pip3 install louis
# Fedora:
sudo dnf install liblouis liblouis-utils python3-louis

# Install Python dependencies
pip install -r requirements.txt

# Set your Anthropic API key
export ANTHROPIC_API_KEY="sk-ant-..."
```

### Run

```bash
# Start the web server
python app.py

# Open http://localhost:8000
```

Or use the command-line interface:

```bash
# From audio
python cli.py --audio lecture.mp3

# From transcript
python cli.py --transcript notes.txt --style brief

# Run the demo (no API key needed)
python demo.py
```

## Using the Output Files

### Refreshable Braille Displays

Load the .BRL or .BRF file onto your display:

| Device | Method |
|--------|--------|
| BrailleNote Touch | Transfer via USB/Bluetooth, open in KeyWord |
| Humanware Brailliant | Load via BrailleTerminal or connected screen reader |
| Freedom Scientific Focus | Open through JAWS or other screen reader |
| APH Mantis/Chameleon | Transfer via USB, open in file manager |
| Orbit Reader 20 | Copy to SD card, open in file manager |

### Embossers

Send the .BRF file directly to your embosser. Standard formatting:
40 cells per line, 25 lines per page, form feed page breaks (all configurable).

### Screen Readers

The .TXT summary works with JAWS, NVDA, VoiceOver, Orca, and TalkBack.

## Configuration

### Summary Styles

| Style | Length | Best For |
|-------|--------|----------|
| brief | ~150 words | Quick review, key points only |
| detailed | ~400 words | Standard study notes |
| extended | ~800 words | Comprehensive reference material |

### Braille Tables

| Table | Description |
|-------|-------------|
| ueb_g2 | UEB Grade 2 — contracted, standard for most use (default) |
| ueb_g1 | UEB Grade 1 — uncontracted, letter-by-letter |
| us_comp8 | US Computer Braille — 8-dot, for technical/code content |

### Whisper Models

| Model | Size | Use Case |
|-------|------|----------|
| tiny | 75 MB | Quick results, clear audio |
| base | 142 MB | Balanced speed and accuracy (default) |
| small | 466 MB | Better accuracy, slower |
| medium | 1.5 GB | High accuracy |
| large-v3 | 3 GB | Best accuracy, requires significant resources |

## Python API

```python
from pipeline import run_pipeline

# Full pipeline from audio
result = run_pipeline(
    audio_path="lecture.mp3",
    summary_style="detailed",
    braille_table="ueb_g2",
    output_dir="./output",
)

# From text
result = run_pipeline(
    transcript_text="Today we discussed...",
    summary_style="brief",
)

print(result["files"]["brf"])  # Path to braille-ready file
```

## How Braille Translation Works

Grade 2 braille uses contractions to shorten text for faster reading:

```
Original:  "The technology exists and the need is urgent."
Grade 1:   ,the technology exists and the need is urgent4
Grade 2:   ,! te*nology exi/s & ! ne$ is urg5t4
                                        (22% shorter)
```

The pipeline uses liblouis, the industry-standard open-source braille
translator used by NVDA, Orca, and professional transcription services.

Claude is instructed to generate summaries specifically optimized for
braille reading: short paragraphs, simple sentence structure, no visual
formatting, spelled-out abbreviations, and clear topic sentences.

## Project Structure

```
audio-to-braille/
├── app.py               # FastAPI web application
├── pipeline.py          # Core pipeline (transcribe, summarize, convert)
├── cli.py               # Command-line interface
├── demo.py              # Demo with sample data (no API key needed)
├── requirements.txt     # Python dependencies
├── README.md            # Technical documentation (this file)
├── MAC_SETUP_GUIDE.md   # Step-by-step Mac setup for non-developers
├── LICENSE              # MIT open source license
├── static/
│   ├── index.html       # WCAG 2.2 AA compliant frontend
│   ├── styles.css       # Accessible stylesheet
│   └── app.js           # Client-side logic
├── uploads/             # Temporary upload storage (created automatically)
└── jobs/                # Processing job output (created automatically)
```

## Accessibility Approach

The web interface follows a native-first accessibility strategy: use semantic HTML elements wherever they provide the needed behavior, and reserve ARIA for patterns where no native HTML equivalent exists.

### Native HTML (no ARIA needed)

The interface uses native elements for built-in semantics and keyboard behavior:

| Pattern | Implementation |
|---------|---------------|
| Page landmarks | `<header>`, `<main>`, `<footer>` without redundant ARIA roles |
| File upload trigger | Native `<label for="file-input">` activates file picker on click without JavaScript or role="button" |
| File list | Native `<ul>` and `<li>` elements instead of div with role="list" |
| Section landmarks | `<section>` with `aria-labelledby` pointing to heading |
| Job status | Native `<output>` element carries implicit status role |
| Collapsible options | Native `<details>` and `<summary>` elements |
| Form controls | Native `<select>`, `<textarea>`, `<button>` with `<label>` associations |
| Heading hierarchy | Proper `<h1>` through `<h2>` nesting |

### ARIA (no native equivalent)

ARIA is used only for interaction patterns with no HTML equivalent:

| Pattern | Justification |
|---------|--------------|
| `role="tablist"`, `role="tab"`, `role="tabpanel"` | No native HTML tab element exists |
| `role="progressbar"` with aria-valuenow | Native `<progress>` cannot be reliably custom-styled cross-browser |
| `role="alert"` on error banner | No native element provides assertive live region behavior |
| `aria-live="polite"` on results | No native element announces dynamic content additions to screen readers |
| `aria-selected`, `aria-controls` on tabs | Required by the ARIA tabs pattern for screen reader navigation |
| `aria-describedby` on form inputs | Links inputs to their help text for additional context |

### WCAG 2.2 Level AA Compliance

| Criterion | Implementation |
|-----------|---------------|
| 1.3.1 Info and Relationships | Native semantic HTML elements, proper heading hierarchy, labeled form controls |
| 1.4.3 Contrast (Minimum) | 7:1+ body text, 4.5:1+ large text (exceeds AA, meets AAA) |
| 1.4.10 Reflow | Responsive layout, no horizontal scroll at 320px |
| 1.4.12 Text Spacing | CSS tolerates user text spacing overrides |
| 2.1.1 Keyboard | All functionality keyboard accessible, arrow keys navigate tabs |
| 2.4.1 Bypass Blocks | Skip links to main content, form, and results |
| 2.4.7 Focus Visible | 3px accent-colored outline on all interactive elements |
| 2.4.11 Focus Not Obscured | No overlays or sticky elements that hide focus |
| 2.5.8 Target Size | Minimum 44x44px for all interactive elements |
| 3.3.1 Error Identification | Errors announced via role="alert" with aria-live="assertive" |
| 4.1.2 Name, Role, Value | Native elements provide name and role; ARIA supplements only where needed |
| 4.1.3 Status Messages | Native `<output>` and aria-live regions announce progress and completion |

The stylesheet supports `prefers-reduced-motion` (disables all animations) and `prefers-contrast: more` (increases borders, contrast, and focus indicator width).

## Contributing

Contributions are welcome, especially in these areas:

- Additional braille language tables and localization
- Improved Claude summarization prompts for specific domains (medical, legal, STEM)
- Alternative transcription backends (local Whisper variants, cloud APIs)
- User accounts and persistent job history (database integration)
- Embosser-specific output formatting
- Mobile responsive improvements
- Automated WCAG testing integration (axe-core, pa11y)

### Development

```bash
# Install dev dependencies
pip install -r requirements.txt

# Run the server with auto-reload
uvicorn app:app --reload --host 0.0.0.0 --port 8000
```

### Accessibility Testing

Recommended tools for verifying accessibility:

- VoiceOver (macOS): Command + F5 to toggle, test keyboard navigation and announcements
- axe DevTools (browser extension): Automated WCAG checking
- WAVE (browser extension): Visual accessibility evaluation
- Keyboard only: Tab through the entire interface without a mouse

## License

MIT License. See LICENSE for details.

## Acknowledgments

- [Claude](https://anthropic.com) by Anthropic — AI summarization
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) — Audio transcription
- [liblouis](https://liblouis.io) — Braille translation (open source, used by NVDA and Orca)
- [Atkinson Hyperlegible](https://brailleinstitute.org/freefont) — Font designed by the Braille Institute for low-vision readability
