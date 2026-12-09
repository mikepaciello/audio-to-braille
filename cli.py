#!/usr/bin/env python3
"""
TalkTouch — Command Line Interface
===========================================
Usage:
    python cli.py audio recording.mp3
    python cli.py audio recording.mp3 --style extended --table ueb_grade1
    python cli.py text transcript.txt --style brief
    python cli.py text --paste --style detailed
"""

import argparse
import os
import sys
from pathlib import Path

from pipeline import (
    transcribe_audio,
    summarize_with_claude,
    text_to_braille,
    format_brf,
    export_brl,
    export_brf,
    export_metadata,
    BRAILLE_TABLES,
    SUMMARY_STYLES,
)


def main():
    parser = argparse.ArgumentParser(
        description="TalkTouch: convert audio or text to braille-ready files."
    )
    subparsers = parser.add_subparsers(dest="mode", help="Input mode")

    # Audio subcommand
    audio_parser = subparsers.add_parser("audio", help="Transcribe and convert audio")
    audio_parser.add_argument("file", help="Path to audio file")
    audio_parser.add_argument("--model", default="base", help="Whisper model size (default: base)")
    audio_parser.add_argument("--language", default=None, help="Language code (auto-detect if omitted)")

    # Text subcommand
    text_parser = subparsers.add_parser("text", help="Convert text transcript")
    text_parser.add_argument("file", nargs="?", help="Path to text file")
    text_parser.add_argument("--paste", action="store_true", help="Read from stdin")

    # Shared options
    for p in [audio_parser, text_parser]:
        p.add_argument("--style", choices=list(SUMMARY_STYLES.keys()), default="detailed",
                        help="Summary style (default: detailed)")
        p.add_argument("--table", choices=list(BRAILLE_TABLES.keys()), default="ueb_grade2",
                        help="Braille table (default: ueb_grade2)")
        p.add_argument("--output-dir", "-o", default="output",
                        help="Output directory (default: output)")
        p.add_argument("--claude-model", default=None,
                        help="Claude model for summarization (default: BRAILLE_CLAUDE_MODEL "
                             "setting, or claude-haiku-5-5)")

    args = parser.parse_args()

    if not args.mode:
        parser.print_help()
        sys.exit(1)

    # Check API key
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("Error: ANTHROPIC_API_KEY environment variable is required.", file=sys.stderr)
        print("Set it with: export ANTHROPIC_API_KEY=your-key-here", file=sys.stderr)
        sys.exit(1)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Get transcript
        if args.mode == "audio":
            if not Path(args.file).exists():
                raise FileNotFoundError(f"Audio file not found: {args.file}")
            print(f"Transcribing {args.file}...")
            result = transcribe_audio(args.file, args.model, getattr(args, 'language', None))
            transcript = result["text"]
            stem = Path(args.file).stem
            print(f"Transcription complete ({len(transcript.split())} words, language: {result['language']})")

            # Save transcript
            with open(output_dir / f"{stem}_transcript.txt", "w") as f:
                f.write(transcript)

        elif args.mode == "text":
            if args.paste or not args.file:
                print("Paste your text (Ctrl+D when done):")
                transcript = sys.stdin.read()
                stem = "pasted_text"
            else:
                if not Path(args.file).exists():
                    raise FileNotFoundError(f"Text file not found: {args.file}")
                with open(args.file) as f:
                    transcript = f.read()
                stem = Path(args.file).stem

        # Summarize
        print(f"Summarizing ({args.style} style)...")
        summary = summarize_with_claude(transcript, args.style, args.claude_model)
        with open(output_dir / f"{stem}_summary.txt", "w") as f:
            f.write(summary)
        print(f"Summary: {len(summary.split())} words")

        # Convert to braille
        print(f"Converting to braille ({args.table})...")
        braille = text_to_braille(summary, args.table)
        brf = format_brf(braille["braille_ascii"])

        export_brl(braille["braille_unicode"], str(output_dir / f"{stem}.brl"))
        export_brf(brf, str(output_dir / f"{stem}.brf"))

        metadata = {
            "source": args.file if hasattr(args, 'file') and args.file else "stdin",
            "mode": args.mode,
            "summary_style": args.style,
            "braille_table": args.table,
        }
        export_metadata(metadata, str(output_dir / f"{stem}_metadata.json"))

        print(f"\nDone! Output files in: {output_dir}/")
        print(f"  {stem}.brl  — braille Unicode (for refreshable displays)")
        print(f"  {stem}.brf  — BRF formatted (for embossers, 40x25)")
        print(f"  {stem}_summary.txt — plain text summary")

    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
