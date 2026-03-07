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
"""

import asyncio
import json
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
        summary_model: str = "claude-haiku-4-5-20251001",
    ):
        self.id = session_id
        self.source = source  # "zoom" or "jwconf"
        self.meeting_url = meeting_url
        self.braille_table = braille_table
        self.summary_model = summary_model
        self.bot_id: Optional[str] = None
        self.created_at = datetime.now().isoformat()
        self.active = True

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

        # Pause detection timer task
        self._pause_timer_task: Optional[asyncio.Task] = None

    def start_pause_timer(self):
        """Start the background pause detection timer."""
        self._pause_timer_task = asyncio.create_task(self._pause_timer_loop())

    async def _pause_timer_loop(self):
        """Check for speech pauses every 2 seconds."""
        while self.active:
            await asyncio.sleep(2)
            try:
                await self.accumulator.check_pause()
            except Exception:
                pass

    def add_listener(self, queue: asyncio.Queue):
        self._listeners.append(queue)
        # Send any existing status messages
        for msg in self._status_messages:
            queue.put_nowait({
                "event": "status",
                "data": {"message": msg},
            })

    def remove_listener(self, queue: asyncio.Queue):
        if queue in self._listeners:
            self._listeners.remove(queue)

    def add_status_message(self, message: str):
        self._status_messages.append(message)
        self._broadcast({
            "event": "status",
            "data": {"message": message, "timestamp": datetime.now().isoformat()},
        })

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
                model=self.summary_model,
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

        except Exception as e:
            self.add_status_message(f"Error processing segment {segment_number}: {e}")

    async def end(
        self,
        do_final_pass: bool = True,
        summary_style: str = "detailed",
    ) -> dict:
        """
        End the session. Optionally run a final-pass summary.
        """
        self.active = False

        # Cancel pause timer
        if self._pause_timer_task:
            self._pause_timer_task.cancel()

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
                with open(self.output_dir / "full_transcript.txt", "w") as f:
                    f.write(full_transcript)

                # Save summary text
                with open(self.output_dir / "final_summary.txt", "w") as f:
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

            except Exception as e:
                self.add_status_message(f"Final pass error: {e}")

        self.add_status_message("Session ended.")
        self._broadcast({"event": "session_ended", "data": {}})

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
        summary_model: str = "claude-haiku-4-5-20251001",
    ) -> LiveSession:
        session_id = str(uuid.uuid4())[:12]
        session = LiveSession(
            session_id=session_id,
            source=source,
            meeting_url=meeting_url,
            braille_table=braille_table,
            summary_model=summary_model,
        )
        self._sessions[session_id] = session
        return session

    def get_session(self, session_id: str) -> Optional[LiveSession]:
        return self._sessions.get(session_id)

    def find_session_by_bot(self, bot_id: str) -> Optional[LiveSession]:
        """Find a session by its Recall.ai bot ID."""
        for session in self._sessions.values():
            if session.bot_id == bot_id and session.active:
                return session
        # Fallback: return the first active session (for single-session setups)
        for session in self._sessions.values():
            if session.active:
                return session
        return None
