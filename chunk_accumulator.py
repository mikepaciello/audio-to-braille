#!/usr/bin/env python3
"""
Chunk Accumulator
==================
Buffers incoming real-time transcript text and emits coherent
segments for summarization. Uses three signals to decide when
to cut a segment:

  1. Word count threshold (~400 words, configurable)
  2. Speech pause detection (5+ seconds of silence)
  3. Speaker change (when diarization is available)

Each emitted segment triggers the on_segment_ready callback,
which the LiveSession wires to the summarization pipeline.
"""

import asyncio
import time
from typing import Callable, Optional, Awaitable


class ChunkAccumulator:
    """
    Accumulates transcript text and emits segments when boundaries
    are detected.
    """

    WORD_THRESHOLD = 400
    MIN_WORDS = 100
    PAUSE_SECONDS = 5.0

    def __init__(
        self,
        on_segment_ready: Optional[Callable[..., Awaitable]] = None,
        word_threshold: int = 400,
        min_words: int = 100,
        pause_seconds: float = 5.0,
    ):
        self.on_segment_ready = on_segment_ready

        self.WORD_THRESHOLD = word_threshold
        self.MIN_WORDS = min_words
        self.PAUSE_SECONDS = pause_seconds

        # Buffer state
        self.current_buffer: list[str] = []
        self.word_count: int = 0
        self.last_text_time: float = time.time()
        self.current_speaker: Optional[str] = None
        self.segment_number: int = 0
        self.rolling_context: str = ""
        self.all_segments: list[dict] = []

        # Full transcript accumulation (for final pass)
        self.full_transcript_parts: list[str] = []

        self._lock = asyncio.Lock()

    async def add_text(
        self,
        text: str,
        speaker: Optional[str] = None,
        timestamp: float = 0.0,
    ):
        """
        Add a chunk of transcript text to the buffer.
        May trigger segment emission if a boundary is detected.
        """
        async with self._lock:
            # Check for speaker change
            if speaker and speaker != self.current_speaker:
                if self.word_count >= self.MIN_WORDS:
                    await self._emit_segment()
                self.current_speaker = speaker

            # Add text to buffer
            text = text.strip()
            if not text:
                return

            self.current_buffer.append(text)
            self.full_transcript_parts.append(text)
            self.word_count += len(text.split())
            self.last_text_time = time.time()

            # Check word threshold
            if self.word_count >= self.WORD_THRESHOLD:
                await self._emit_segment()

    async def check_pause(self):
        """
        Called periodically by a background timer.
        Emits a segment if enough time has passed since last text.
        """
        async with self._lock:
            if self.word_count < self.MIN_WORDS:
                return
            elapsed = time.time() - self.last_text_time
            if elapsed >= self.PAUSE_SECONDS:
                await self._emit_segment()

    async def flush(self):
        """
        Force-emit whatever is in the buffer (used at end of session).
        """
        async with self._lock:
            if self.word_count > 0:
                await self._emit_segment()

    async def _emit_segment(self):
        """
        Emit the current buffer as a completed segment.
        """
        if not self.current_buffer:
            return

        segment_text = " ".join(self.current_buffer)
        self.segment_number += 1

        segment = {
            "number": self.segment_number,
            "text": segment_text,
            "word_count": self.word_count,
            "speaker": self.current_speaker,
        }
        self.all_segments.append(segment)

        # Trigger the callback
        if self.on_segment_ready:
            await self.on_segment_ready(
                segment_text=segment_text,
                segment_number=self.segment_number,
                rolling_context=self.rolling_context,
            )

        # Reset buffer
        self.current_buffer = []
        self.word_count = 0

    def get_full_transcript(self) -> str:
        """Return the complete accumulated transcript."""
        return " ".join(self.full_transcript_parts)

    def update_rolling_context(self, new_context: str):
        """Update the rolling context after a segment is summarized."""
        self.rolling_context = new_context
