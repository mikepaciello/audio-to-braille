#!/usr/bin/env python3
"""
Live Session Manager
=====================
Manages the lifecycle of a live braille session:
  - Creates and tracks sessions
  - Wires the chunk accumulator to the summarization pipeline
  - Pushes braille segments to SSE listeners
  - Handles end-of-session final pass
  - Builds progressive BRF file during session

Supports two input modes:
  - Zoom: transcript arrives via Recall.ai webhook
  - JW Conf: transcript arrives via companion device audio capture
    (hidden until a companion capture page exists)

Incoming transcript text is queued and processed in order by one worker
task, so webhook requests are acknowledged at once even while a segment
is being summarized.
"""

import asyncio
import json
import logging
import secrets
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from chunk_accumulator import ChunkAccumulator
from pipeline import (
    summarize_live_segment,
    summarize_with_claude,
    text_to_braille,
    format_brf,
    export_brl,
    export_brf,
    export_metadata,
)

JOBS_DIR = Path(__file__).parent / "jobs"

logger = logging.getLogger("audio_to_braille.live")

# How long End Session waits for queued transcript text to be processed.
INGEST_DRAIN_TIMEOUT_SECONDS = 60


class LiveSession:
    """
    A single live braille session.
    """

    def __init__(
        self,
        session_id: str,
        source: str,
        meeting_url: str = "",
        braille_table: str = "ueb_grade2",
    ):
        self.id = session_id
        self.source = source  # "zoom" or "jwconf"
        self.meeting_url = meeting_url
        self.braille_table = braille_table
        self.bot_id: Optional[str] = None
        # Secret included in this session's webhook address, so requests
        # for one session can never be routed to another.
        self.webhook_token = secrets.token_urlsafe(24)
        self.created_at = datetime.now().isoformat()
        self.active = True
        self._end_result: Optional[dict] = None

        # Output directory
        self.output_dir = JOBS_DIR / f"live_{session_id}"
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Progressive BRF file
        self.brf_path = self.output_dir / "live_session.brf"
        self.brf_parts: list[str] = []

        # Segment summaries
        self.segment_summaries: list[dict] = []

        # SSE listeners
        self._listeners: list[asyncio.Queue] = []

        # Status messages
        self._status_messages: list[str] = []

        # Chunk accumulator — wired to our segment handler
        self.accumulator = ChunkAccumulator(
            on_segment_ready=self._on_segment_ready,
        )

        # Background tasks: pause detection and ordered text ingestion
        self._pause_timer_task: Optional[asyncio.Task] = None
        self._ingest_queue: asyncio.Queue = asyncio.Queue()
        self._ingest_task: Optional[asyncio.Task] = None

    def start(self):
        """Start the background pause timer and the ingestion worker."""
        self._pause_timer_task = asyncio.create_task(self._pause_timer_loop())
        self._ingest_task = asyncio.create_task(self._ingest_loop())

    # Kept for compatibility with earlier callers.
    start_pause_timer = start

    def enqueue_text(self, text: str, speaker: Optional[str] = None, timestamp: float = 0.0):
        """Queue transcript text for ordered processing. Never blocks."""
        if self.active and text and text.strip():
            self._ingest_queue.put_nowait((text, speaker, timestamp))

    async def _ingest_loop(self):
        """Feed queued text to the accumulator, one item at a time, in order."""
        while True:
            text, speaker, timestamp = await self._ingest_queue.get()
            try:
                await self.accumulator.add_text(text, speaker, timestamp)
            except Exception:
                logger.exception("Session %s: could not add transcript text", self.id)
            finally:
                self._ingest_queue.task_done()

    async def _pause_timer_loop(self):
        """Check for speech pauses every 2 seconds."""
        while self.active:
            await asyncio.sleep(2)
            try:
                await self.accumulator.check_pause()
            except Exception:
                logger.exception("Session %s: pause check failed", self.id)

    def add_listener(self, queue: asyncio.Queue):
        self._listeners.append(queue)
        # Send any existing status messages
        for entry in self._status_messages:
            queue.put_nowait({"event": "status", "data": entry})

    def remove_listener(self, queue: asyncio.Queue):
        if queue in self._listeners:
            self._listeners.remove(queue)

    def add_status_message(self, message: str, level: str = "info"):
        """Send a status message. level is "info" or "error"."""
        entry = {"message": message, "level": level, "timestamp": datetime.now().isoformat()}
        self._status_messages.append(entry)
        self._broadcast({"event": "status", "data": entry})

    def _broadcast(self, event: dict):
        for queue in self._listeners:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def _on_segment_ready(
        self,
        segment_text: str,
        segment_number: int,
        rolling_context: str,
    ):
        """
        Called by the accumulator when a segment is ready.
        Runs summarization, braille translation, and pushes output.
        """
        try:
            # Summarize with Claude
            summary = await asyncio.to_thread(
                summarize_live_segment,
                segment_text=segment_text,
                segment_number=segment_number,
                rolling_context=rolling_context,
            )

            # Translate to braille
            braille = await asyncio.to_thread(
                text_to_braille, summary, self.braille_table
            )

            # Store segment
            segment_data = {
                "segment_number": segment_number,
                "summary_text": summary,
                "braille_unicode": braille["braille_unicode"],
                "braille_ascii": braille["braille_ascii"],
                "timestamp": datetime.now().isoformat(),
            }
            self.segment_summaries.append(segment_data)

            # Append to progressive BRF
            self.brf_parts.append(braille["braille_ascii"])
            brf_content = format_brf("\n\n".join(self.brf_parts))
            with open(self.brf_path, "w", encoding="ascii", errors="replace") as f:
                f.write(brf_content)

            # Update rolling context (simple concatenation + truncation)
            all_summaries = " ".join(
                s["summary_text"] for s in self.segment_summaries
            )
            words = all_summaries.split()
            if len(words) > 500:
                self.accumulator.update_rolling_context(
                    " ".join(words[-500:])
                )
            else:
                self.accumulator.update_rolling_context(all_summaries)

            # Push to SSE listeners
            self._broadcast({
                "event": "braille_segment",
                "data": segment_data,
            })

        except Exception:
            logger.exception("Session %s: segment %s failed", self.id, segment_number)
            self.add_status_message(
                f"Segment {segment_number} could not be summarized. "
                "The session continues, and the full transcript is still being recorded.",
                level="error",
            )

    async def end(
        self,
        do_final_pass: bool = True,
        summary_style: str = "detailed",
    ) -> dict:
        """
        End the session. Optionally run a final-pass summary.
        Calling end() again returns the first result.
        """
        if self._end_result is not None:
            return self._end_result
        self.active = False

        # Cancel pause timer
        if self._pause_timer_task:
            self._pause_timer_task.cancel()

        # Let queued transcript text finish, then stop the worker.
        try:
            await asyncio.wait_for(self._ingest_queue.join(), INGEST_DRAIN_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            logger.warning("Session %s: ingest queue did not drain in time", self.id)
        if self._ingest_task:
            self._ingest_task.cancel()

        # Flush any remaining buffer
        await self.accumulator.flush()

        result = {
            "session_id": self.id,
            "segments_processed": len(self.segment_summaries),
            "files": {},
        }

        # Final pass summary
        if do_final_pass and self.accumulator.get_full_transcript().strip():
            try:
                self.add_status_message("Generating final summary...")

                full_transcript = self.accumulator.get_full_transcript()
                final_summary = await asyncio.to_thread(
                    summarize_with_claude,
                    full_transcript,
                    summary_style,
                )

                final_braille = await asyncio.to_thread(
                    text_to_braille, final_summary, self.braille_table
                )

                final_brf = format_brf(final_braille["braille_ascii"])

                # Save files
                export_brl(
                    final_braille["braille_unicode"],
                    str(self.output_dir / "final_summary.brl"),
                )
                export_brf(
                    final_brf,
                    str(self.output_dir / "final_summary.brf"),
                )

                # Save full transcript
                with open(self.output_dir / "full_transcript.txt", "w", encoding="utf-8") as f:
                    f.write(full_transcript)

                # Save summary text
                with open(self.output_dir / "final_summary.txt", "w", encoding="utf-8") as f:
                    f.write(final_summary)

                result["files"] = {
                    "final_brl": "final_summary.brl",
                    "final_brf": "final_summary.brf",
                    "live_brf": "live_session.brf",
                    "transcript": "full_transcript.txt",
                    "summary": "final_summary.txt",
                }

                self._broadcast({
                    "event": "final_summary",
                    "data": {
                        "summary_text": final_summary,
                        "braille_unicode": final_braille["braille_unicode"],
                        "braille_ascii": final_braille["braille_ascii"],
                        "files": result["files"],
                    },
                })

            except Exception:
                logger.exception("Session %s: final summary failed", self.id)
                message = "The final summary could not be created."
                if self.brf_path.exists():
                    message += " The live braille file is still available to download."
                self.add_status_message(message, level="error")

        if not result["files"] and self.brf_path.exists():
            result["files"] = {"live_brf": "live_session.brf"}

        self.add_status_message("Session ended.")
        self._broadcast({"event": "session_ended", "data": {}})

        self._end_result = result
        return result


class LiveSessionManager:
    """
    Manages all active live sessions.
    """

    def __init__(self):
        self._sessions: dict[str, LiveSession] = {}

    def create_session(
        self,
        source: str,
        meeting_url: str = "",
        braille_table: str = "ueb_grade2",
    ) -> LiveSession:
        session_id = uuid.uuid4().hex
        session = LiveSession(
            session_id=session_id,
            source=source,
            meeting_url=meeting_url,
            braille_table=braille_table,
        )
        self._sessions[session_id] = session
        return session

    def get_session(self, session_id: str) -> Optional[LiveSession]:
        return self._sessions.get(session_id)

    def discard(self, session_id: str):
        """Forget a session that never started (for example, the bot failed to join)."""
        session = self._sessions.pop(session_id, None)
        if session:
            session.active = False

    def find_session_by_bot(self, bot_id: str) -> Optional[LiveSession]:
        """
        Find the active session that owns a Recall.ai bot.
        There is no fallback: unmatched transcripts are dropped, so one
        person's talk can never appear in another person's session.
        """
        if not bot_id:
            return None
        for session in self._sessions.values():
            if session.bot_id == bot_id and session.active:
                return session
        return None
