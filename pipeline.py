#!/usr/bin/env python3
"""
Audio-to-Braille Pipeline
==========================
Core processing pipeline with three stages:
  1. Transcription  — faster-whisper (local, offline)
  2. Summarization   — Claude API (braille-optimized prompts)
  3. Braille output   — liblouis (UEB Grade 1 & 2)

All public functions are pure or clearly side-effecting,
making them easy to call from the CLI, web app, or live session.
"""

import json
import os
import re
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Optional

# ── Braille constants ──

BRF_LINE_LENGTH = 40   # cells per line (standard for 40-cell displays)
BRF_PAGE_LENGTH = 25   # lines per page (standard embosser page)

BRAILLE_TABLES = {
    "ueb_grade1": "en-ueb-g1.ctb",
    "ueb_grade2": "en-ueb-g2.ctb",
}

# ── Summarization prompts ──

SUMMARY_SYSTEM_PROMPT = """\
You are an expert summarizer preparing content for blind and deaf-blind
readers who will read your output on a refreshable braille display or
embossed braille paper.

Rules for braille-optimized summaries:
- Use short paragraphs (2-4 sentences each).
- Use simple, direct sentence structure.
- No headers, bullets, bold, italic, or any markdown formatting.
- No visual descriptions ("as shown in the diagram").
- Spell out abbreviations on first use.
- Use numerals for numbers (42, not forty-two).
- Start each paragraph with a clear topic sentence.
- End with a complete sentence, never a fragment.
- Do not include any special characters that don't translate well
  to braille (em dashes, smart quotes, etc.). Use plain hyphens
  and straight quotes only.
"""

SUMMARY_STYLES = {
    "brief": "Summarize in approximately 150 words.",
    "detailed": "Summarize in approximately 400 words.",
    "extended": "Summarize in approximately 800 words, preserving key details and examples.",
}

LIVE_SEGMENT_PROMPT = """\
You are summarizing one segment of an ongoing live talk
for a braille reader who is following along in real time.

Rules:
- Write 2-4 sentences that capture the key points of this segment.
- Use plain text. No headers, bullets, bold, or markdown.
- Spell out abbreviations on first use within this segment.
- Do not repeat information from the context summary.
- If this segment is a question from the audience, format
  it as: "Question: [paraphrase]. Answer: [key points]."
- End with a complete sentence, not a fragment.
- Use plain hyphens and straight quotes only.
"""


# ── Stage 1: Transcription ──

def transcribe_audio(
    audio_path: str,
    model_size: str = "base",
    language: Optional[str] = None,
) -> dict:
    """
    Transcribe an audio file using faster-whisper.

    Returns dict with keys: text, segments, language, duration.
    """
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, compute_type="int8")
    segments_iter, info = model.transcribe(
        audio_path,
        language=language,
        beam_size=5,
        vad_filter=True,
    )

    segments = []
    full_text_parts = []
    for seg in segments_iter:
        segments.append({
            "start": seg.start,
            "end": seg.end,
            "text": seg.text.strip(),
        })
        full_text_parts.append(seg.text.strip())

    return {
        "text": " ".join(full_text_parts),
        "segments": segments,
        "language": info.language,
        "duration": info.duration,
    }


# ── Stage 2: Summarization ──

def summarize_with_claude(
    transcript: str,
    style: str = "detailed",
    model: str = "claude-haiku-4-5-20251001",
) -> str:
    """
    Summarize a transcript using Claude, optimized for braille reading.
    """
    import anthropic

    client = anthropic.Anthropic()

    style_instruction = SUMMARY_STYLES.get(style, SUMMARY_STYLES["detailed"])

    response = client.messages.create(
        model=model,
        max_tokens=2048,
        system=SUMMARY_SYSTEM_PROMPT,
        messages=[
            {
                "role": "user",
                "content": f"{style_instruction}\n\nTranscript:\n\n{transcript}",
            }
        ],
    )

    return response.content[0].text.strip()


def summarize_live_segment(
    segment_text: str,
    segment_number: int,
    rolling_context: str = "",
    model: str = "claude-haiku-4-5-20251001",
) -> str:
    """
    Summarize a single live segment with rolling context.
    Used by the live session pipeline.
    """
    import anthropic

    client = anthropic.Anthropic()

    user_message = f"""\
Context from previous segments of this talk:
{rolling_context if rolling_context else "(This is the first segment.)"}

Segment {segment_number} transcript:
{segment_text}

Summarize this segment for braille reading."""

    response = client.messages.create(
        model=model,
        max_tokens=512,
        system=LIVE_SEGMENT_PROMPT,
        messages=[
            {"role": "user", "content": user_message}
        ],
    )

    return response.content[0].text.strip()


# ── Stage 3: Braille translation ──

def text_to_braille(
    text: str,
    table: str = "ueb_grade2",
) -> dict:
    """
    Translate plain text to braille using liblouis.

    Returns dict with keys: braille_unicode, braille_ascii, table_used.
    """
    import louis

    table_file = BRAILLE_TABLES.get(table, BRAILLE_TABLES["ueb_grade2"])

    braille_unicode = louis.translateString([table_file], text)

    ascii_map = _build_unicode_to_ascii_map()
    braille_ascii = "".join(
        ascii_map.get(ch, ch) for ch in braille_unicode
    )

    return {
        "braille_unicode": braille_unicode,
        "braille_ascii": braille_ascii,
        "table_used": table_file,
    }


def _build_unicode_to_ascii_map() -> dict:
    """Map braille Unicode (U+2800–U+283F) to North American ASCII braille."""
    dot_to_ascii = {
        0x00: " ",
        0x01: "a", 0x02: "1", 0x03: "b", 0x04: "'",
        0x05: "k", 0x06: "2", 0x07: "l",
        0x08: "@", 0x09: "c", 0x0A: "i", 0x0B: "f",
        0x0C: "/", 0x0D: "m", 0x0E: "s", 0x0F: "p",
        0x10: "\"", 0x11: "e", 0x12: "3", 0x13: "h",
        0x14: "9", 0x15: "o", 0x16: "6", 0x17: "r",
        0x18: "^", 0x19: "d", 0x1A: "j", 0x1B: "g",
        0x1C: ">", 0x1D: "n", 0x1E: "t", 0x1F: "q",
        0x20: ",", 0x21: "*", 0x22: "5", 0x23: "<",
        0x24: "-", 0x25: "u", 0x26: "8", 0x27: "v",
        0x28: ".", 0x29: "%", 0x2A: "[", 0x2B: "$",
        0x2C: "+", 0x2D: "x", 0x2E: "!", 0x2F: "&",
        0x30: ";", 0x31: ":", 0x32: "4", 0x33: "\\",
        0x34: "0", 0x35: "z", 0x36: "7", 0x37: "(",
        0x38: "_", 0x39: "?", 0x3A: "w", 0x3B: "]",
        0x3C: "#", 0x3D: "y", 0x3E: ")", 0x3F: "=",
    }
    return {chr(0x2800 + k): v for k, v in dot_to_ascii.items()}


# ── Stage 4: Export formatting ──

def format_brf(braille_ascii: str) -> str:
    """
    Format ASCII braille into BRF (Braille Ready Format):
    40 cells per line, 25 lines per page, form-feed page breaks.
    """
    lines = []
    for paragraph in braille_ascii.split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            lines.append("")
            continue
        wrapped = textwrap.wrap(
            paragraph,
            width=BRF_LINE_LENGTH,
            break_long_words=True,
            break_on_hyphens=False,
        )
        lines.extend(wrapped)
        lines.append("")  # blank line between paragraphs

    # Paginate
    pages = []
    current_page = []
    for line in lines:
        current_page.append(line)
        if len(current_page) >= BRF_PAGE_LENGTH:
            pages.append("\n".join(current_page))
            current_page = []
    if current_page:
        pages.append("\n".join(current_page))

    return "\f".join(pages)


def export_brl(braille_unicode: str, output_path: str):
    """Export raw braille Unicode to a .BRL file."""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(braille_unicode)


def export_brf(brf_text: str, output_path: str):
    """Export formatted ASCII braille to a .BRF file."""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="ascii", errors="replace") as f:
        f.write(brf_text)


def export_metadata(metadata: dict, output_path: str):
    """Export processing metadata as JSON."""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
