#!/usr/bin/env python3
"""
Audio-to-Braille Demo
======================
Demonstrates the braille conversion pipeline with a sample transcript.
Works in two modes:
  1. With ANTHROPIC_API_KEY set: uses Claude for real summarization
  2. Without API key: uses a pre-written demo summary

Run: python demo.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from pipeline import (
    text_to_braille,
    format_brf,
    export_brl,
    export_brf,
    export_metadata,
    BRAILLE_TABLES,
)
from pathlib import Path

SAMPLE_TRANSCRIPT = """\
Good morning everyone. Today I want to talk about something that sits at the \
intersection of two of my greatest passions: artificial intelligence and \
accessibility. For the roughly 2.2 billion people worldwide living with some \
form of visual impairment, the digital revolution has been both a blessing and \
a curse. On one hand, screen readers, voice assistants, and other assistive \
technologies have opened up incredible new avenues. On the other hand, the \
sheer volume of visual content being produced every day creates new barriers \
faster than we can tear them down.

Let me give you a concrete example. Consider a university lecture. A sighted \
student walks in, sits down, and absorbs information through slides, whiteboard \
diagrams, the professor's gestures, and the spoken words. A blind student using \
a braille display gets access to the captions or transcript, if one exists, but \
loses all that visual context. Most lectures don't even have real-time transcripts.

This is where AI can make a transformative difference. Modern speech recognition \
models like Whisper can transcribe audio with over 97 percent accuracy. Large \
language models can then take those raw transcripts and distill them into clean, \
structured summaries. And the final piece of the puzzle is automated braille \
translation using libraries like liblouis. The technology exists and the need \
is urgent.\
"""

DEMO_SUMMARY = """\
Artificial intelligence is creating new possibilities for accessibility, \
particularly for the 2.2 billion people worldwide with visual impairments. \
While screen readers and voice assistants have helped, the growing volume of \
visual content continues to create barriers.

A university lecture illustrates the gap clearly. Sighted students absorb \
information from slides, diagrams, and gestures alongside spoken words. Blind \
students using braille displays can only access transcripts when they exist, \
which is rare for live events.

AI tools can bridge this gap through a 3-stage pipeline. Speech recognition \
models like Whisper transcribe audio with over 97 percent accuracy. Large \
language models then convert messy transcripts into clean, structured summaries \
optimized for braille reading. Finally, libraries like liblouis handle the \
automated translation into Unified English Braille. The technology exists today \
and the need is urgent.\
"""


def main():
    output_dir = Path("demo_output")
    output_dir.mkdir(exist_ok=True)

    print("Audio-to-Braille Demo")
    print("=" * 40)
    print()

    # Try real summarization if API key is available
    if os.getenv("ANTHROPIC_API_KEY"):
        print("API key found. Using Claude for summarization...")
        try:
            from pipeline import summarize_with_claude
            summary = summarize_with_claude(SAMPLE_TRANSCRIPT, "detailed")
            print(f"Claude summary: {len(summary.split())} words")
        except Exception as e:
            print(f"Claude error ({e}), using demo summary instead.")
            summary = DEMO_SUMMARY
    else:
        print("No API key set. Using pre-written demo summary.")
        print("(Set ANTHROPIC_API_KEY to use real Claude summarization.)")
        summary = DEMO_SUMMARY

    print()
    print("Summary:")
    print("-" * 40)
    print(summary)
    print()

    # Convert to both Grade 1 and Grade 2
    for table_name, table_label in [("ueb_grade2", "Grade 2"), ("ueb_grade1", "Grade 1")]:
        print(f"Converting to {table_label}...")
        try:
            braille = text_to_braille(summary, table_name)
            brf = format_brf(braille["braille_ascii"])

            stem = f"demo_{table_name}"
            export_brl(braille["braille_unicode"], str(output_dir / f"{stem}.brl"))
            export_brf(brf, str(output_dir / f"{stem}.brf"))

            # Show a sample
            lines = braille["braille_ascii"].split("\n") if "\n" in braille["braille_ascii"] else [braille["braille_ascii"]]
            preview = lines[0][:60] if lines else ""
            print(f"  {table_label}: {preview}...")
            print(f"  Files: {stem}.brl, {stem}.brf")
            print()
        except Exception as e:
            print(f"  Error: {e}")
            print("  (Is liblouis installed? brew install liblouis)")
            print()

    print(f"Output files in: {output_dir}/")
    print("Done!")


if __name__ == "__main__":
    main()
