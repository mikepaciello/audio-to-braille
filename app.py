#!/usr/bin/env python3
"""
Audio-to-Braille — Web Application
====================================
FastAPI backend with:
  - Batch processing: upload audio/text, get braille files
  - Live sessions: Zoom (Recall.ai webhook) and JW Conf (browser audio capture)
  - SSE streaming for real-time progress and braille output
  - Accessible static file serving
"""

import asyncio
import json
import os
import shutil
import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

import aiofiles
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles

from pipeline import (
    transcribe_audio,
    summarize_with_claude,
    summarize_live_segment,
    text_to_braille,
    format_brf,
    export_brl,
    export_brf,
    export_metadata,
    BRAILLE_TABLES,
    BRF_LINE_LENGTH,
    BRF_PAGE_LENGTH,
)

from chunk_accumulator import ChunkAccumulator
from live_session import LiveSession, LiveSessionManager

# ── Configuration ──

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
JOBS_DIR = BASE_DIR / "jobs"
STATIC_DIR = BASE_DIR / "static"

UPLOAD_DIR.mkdir(exist_ok=True)
JOBS_DIR.mkdir(exist_ok=True)

MAX_FILE_SIZE = 500 * 1024 * 1024  # 500 MB
ALLOWED_AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".m4a", ".ogg", ".flac", ".wma", ".aac", ".opus", ".webm",
}
ALLOWED_TEXT_EXTENSIONS = {".txt", ".md", ".text", ".srt", ".vtt"}

BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")
RECALL_API_KEY = os.getenv("RECALL_API_KEY", "")
LIVE_WEBHOOK_SECRET = os.getenv("LIVE_WEBHOOK_SECRET", "")


# ── Job State (Batch Processing) ──

class JobStatus(str, Enum):
    QUEUED = "queued"
    TRANSCRIBING = "transcribing"
    SUMMARIZING = "summarizing"
    CONVERTING = "converting"
    COMPLETE = "complete"
    ERROR = "error"


jobs: dict[str, dict] = {}
job_events: dict[str, list[asyncio.Queue]] = {}


def create_job(filename: str, input_type: str, options: dict) -> str:
    job_id = str(uuid.uuid4())[:12]
    jobs[job_id] = {
        "id": job_id,
        "filename": filename,
        "input_type": input_type,
        "status": JobStatus.QUEUED,
        "progress": 0,
        "progress_message": "Waiting to start...",
        "options": options,
        "created_at": datetime.now().isoformat(),
        "completed_at": None,
        "result_files": {},
        "error": None,
        "summary_preview": None,
    }
    job_events[job_id] = []
    return job_id


async def update_job(job_id: str, **kwargs):
    if job_id in jobs:
        jobs[job_id].update(kwargs)
        event_data = json.dumps({
            "id": job_id,
            "status": jobs[job_id]["status"],
            "progress": jobs[job_id]["progress"],
            "progress_message": jobs[job_id]["progress_message"],
            "completed_at": jobs[job_id].get("completed_at"),
            "error": jobs[job_id].get("error"),
            "summary_preview": jobs[job_id].get("summary_preview"),
        })
        for queue in job_events.get(job_id, []):
            await queue.put(event_data)


# ── Batch Processing Worker ──

async def process_job(job_id: str):
    """Run the full batch pipeline for a job."""
    job = jobs[job_id]
    options = job["options"]
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(exist_ok=True)

    try:
        # Stage 1: Transcription
        if job["input_type"] == "audio":
            await update_job(
                job_id,
                status=JobStatus.TRANSCRIBING,
                progress=10,
                progress_message="Transcribing audio with Whisper...",
            )
            input_path = str(UPLOAD_DIR / job["filename"])
            result = await asyncio.to_thread(
                transcribe_audio, input_path, options.get("whisper_model", "base")
            )
            transcript = result["text"]
            # Save transcript
            async with aiofiles.open(job_dir / "transcript.txt", "w") as f:
                await f.write(transcript)
        else:
            # Text input — read the uploaded file or use direct text
            input_path = UPLOAD_DIR / job["filename"]
            if input_path.exists():
                async with aiofiles.open(input_path, "r") as f:
                    transcript = await f.read()
            else:
                transcript = options.get("transcript_text", "")

        await update_job(
            job_id,
            progress=40,
            progress_message="Transcription complete.",
        )

        # Stage 2: Summarization
        await update_job(
            job_id,
            status=JobStatus.SUMMARIZING,
            progress=50,
            progress_message="Generating braille-optimized summary with Claude...",
        )
        style = options.get("summary_style", "detailed")
        summary = await asyncio.to_thread(
            summarize_with_claude, transcript, style
        )

        # Save summary
        async with aiofiles.open(job_dir / "summary.txt", "w") as f:
            await f.write(summary)

        await update_job(
            job_id,
            progress=70,
            progress_message="Summary generated.",
            summary_preview=summary[:300],
        )

        # Stage 3: Braille conversion
        await update_job(
            job_id,
            status=JobStatus.CONVERTING,
            progress=80,
            progress_message="Converting to braille...",
        )
        table = options.get("braille_table", "ueb_grade2")
        braille = await asyncio.to_thread(text_to_braille, summary, table)

        brf_text = format_brf(braille["braille_ascii"])

        # Export files
        stem = Path(job["filename"]).stem or "output"
        export_brl(braille["braille_unicode"], str(job_dir / f"{stem}.brl"))
        export_brf(brf_text, str(job_dir / f"{stem}.brf"))
        export_metadata(
            {
                "source_file": job["filename"],
                "input_type": job["input_type"],
                "summary_style": style,
                "braille_table": table,
                "table_file": braille["table_used"],
                "created_at": job["created_at"],
                "completed_at": datetime.now().isoformat(),
            },
            str(job_dir / f"{stem}_metadata.json"),
        )

        result_files = {
            "brl": f"{stem}.brl",
            "brf": f"{stem}.brf",
            "summary": "summary.txt",
            "metadata": f"{stem}_metadata.json",
        }
        if (job_dir / "transcript.txt").exists():
            result_files["transcript"] = "transcript.txt"

        await update_job(
            job_id,
            status=JobStatus.COMPLETE,
            progress=100,
            progress_message="Done! Your braille files are ready.",
            completed_at=datetime.now().isoformat(),
            result_files=result_files,
        )

    except Exception as e:
        await update_job(
            job_id,
            status=JobStatus.ERROR,
            progress=0,
            progress_message=f"Error: {str(e)}",
            error=str(e),
        )


# ── FastAPI App ──

app = FastAPI(title="Audio to Braille", version="1.1.0")


# ── Live Session Manager ──

session_manager = LiveSessionManager()


# ── Batch Endpoints ──

@app.post("/api/upload")
async def upload_file(
    file: UploadFile = File(None),
    transcript_text: str = Form(None),
    summary_style: str = Form("detailed"),
    braille_table: str = Form("ueb_grade2"),
    whisper_model: str = Form("base"),
):
    """Upload an audio file or text transcript for batch processing."""
    options = {
        "summary_style": summary_style,
        "braille_table": braille_table,
        "whisper_model": whisper_model,
    }

    if file and file.filename:
        ext = Path(file.filename).suffix.lower()
        if ext in ALLOWED_AUDIO_EXTENSIONS:
            input_type = "audio"
        elif ext in ALLOWED_TEXT_EXTENSIONS:
            input_type = "text"
        else:
            raise HTTPException(400, f"Unsupported file type: {ext}")

        safe_name = f"{uuid.uuid4().hex[:8]}_{file.filename}"
        file_path = UPLOAD_DIR / safe_name
        async with aiofiles.open(file_path, "wb") as f:
            content = await file.read()
            if len(content) > MAX_FILE_SIZE:
                raise HTTPException(413, "File too large (max 500 MB)")
            await f.write(content)

        job_id = create_job(safe_name, input_type, options)

    elif transcript_text and transcript_text.strip():
        safe_name = f"{uuid.uuid4().hex[:8]}_transcript.txt"
        file_path = UPLOAD_DIR / safe_name
        async with aiofiles.open(file_path, "w") as f:
            await f.write(transcript_text)

        options["transcript_text"] = transcript_text
        job_id = create_job(safe_name, "text", options)

    else:
        raise HTTPException(400, "No file or transcript provided")

    asyncio.create_task(process_job(job_id))

    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    return jobs[job_id]


@app.get("/api/jobs/{job_id}/events")
async def job_events_stream(job_id: str):
    """SSE endpoint for real-time batch job progress."""
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")

    queue = asyncio.Queue()
    job_events.setdefault(job_id, []).append(queue)

    async def event_generator():
        try:
            # Send current state immediately
            yield f"data: {json.dumps(jobs[job_id])}\n\n"
            while True:
                data = await asyncio.wait_for(queue.get(), timeout=30)
                yield f"data: {data}\n\n"
                parsed = json.loads(data)
                if parsed.get("status") in ("complete", "error"):
                    break
        except asyncio.TimeoutError:
            yield "data: {\"keepalive\": true}\n\n"
        finally:
            if queue in job_events.get(job_id, []):
                job_events[job_id].remove(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/jobs/{job_id}/download/{filename}")
async def download_file(job_id: str, filename: str):
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    file_path = JOBS_DIR / job_id / filename
    if not file_path.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(
        file_path,
        filename=filename,
        media_type="application/octet-stream",
    )


# ── Live Session Endpoints (Zoom via Recall.ai) ──

@app.post("/api/live/start")
async def start_live_session(request: Request):
    """
    Start a live braille session.
    Body: { "meeting_url": "...", "source": "zoom"|"jwconf",
            "braille_table": "ueb_grade2", "summary_model": "claude-haiku-4-5-20251001" }
    """
    body = await request.json()
    meeting_url = body.get("meeting_url", "")
    source = body.get("source", "zoom")
    braille_table = body.get("braille_table", "ueb_grade2")
    summary_model = body.get("summary_model", "claude-haiku-4-5-20251001")

    session = session_manager.create_session(
        source=source,
        meeting_url=meeting_url,
        braille_table=braille_table,
        summary_model=summary_model,
    )

    if source == "zoom" and RECALL_API_KEY:
        # Deploy Recall.ai bot
        try:
            import httpx
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    "https://us-west-2.recall.ai/api/v1/bot",
                    headers={"Authorization": f"Token {RECALL_API_KEY}"},
                    json={
                        "meeting_url": meeting_url,
                        "bot_name": "Braille Transcriber",
                        "transcription_options": {
                            "provider": "meeting_captions",
                        },
                        "real_time_transcription": {
                            "destination_url": f"{BASE_URL}/api/live/webhook",
                        },
                    },
                )
                resp.raise_for_status()
                bot_data = resp.json()
                session.bot_id = bot_data.get("id")
        except Exception as e:
            session.add_status_message(f"Warning: Could not deploy bot: {e}")

    elif source == "jwconf":
        session.add_status_message(
            "JW Conf mode: Waiting for audio stream from companion device."
        )

    # Start the pause detection timer
    session.start_pause_timer()

    return {"session_id": session.id}


@app.post("/api/live/webhook")
async def live_webhook(request: Request):
    """
    Receive real-time transcript events from Recall.ai bot.
    """
    event = await request.json()
    event_type = event.get("event", event.get("type", ""))

    if event_type == "transcript.data":
        # Extract transcript text from the webhook payload
        transcript_data = event.get("data", {}).get("transcript", event.get("data", {}))
        words = transcript_data.get("words", [])
        if words:
            text = " ".join(w.get("text", "") for w in words)
            speaker = transcript_data.get("speaker", None)
            timestamp = words[-1].get("start_time", 0.0) if words else 0.0
        else:
            text = transcript_data.get("text", event.get("data", {}).get("text", ""))
            speaker = event.get("data", {}).get("speaker", None)
            timestamp = event.get("data", {}).get("timestamp", 0.0)

        if text.strip():
            # Find the session by bot_id or use the first active session
            bot_id = event.get("data", {}).get("bot_id", "")
            session = session_manager.find_session_by_bot(bot_id)
            if session:
                await session.accumulator.add_text(text, speaker, timestamp)

    return {"status": "ok"}


@app.post("/api/live/{session_id}/audio-text")
async def receive_audio_text(session_id: str, request: Request):
    """
    Receive transcript text from browser-based audio capture (JW Conf mode).
    The companion device captures audio, transcribes it via Web Speech API
    or a streaming STT service, and posts the text here.
    """
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    body = await request.json()
    text = body.get("text", "")
    speaker = body.get("speaker", None)
    timestamp = body.get("timestamp", 0.0)

    if text.strip():
        await session.accumulator.add_text(text, speaker, timestamp)

    return {"status": "ok"}


@app.get("/api/live/{session_id}/events")
async def live_session_events(session_id: str):
    """SSE endpoint for live braille segments."""
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    queue = asyncio.Queue()
    session.add_listener(queue)

    async def event_generator():
        try:
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=30)
                    yield f"event: {data['event']}\ndata: {json.dumps(data['data'])}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            session.remove_listener(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/live/{session_id}/end")
async def end_live_session(session_id: str, request: Request):
    """
    End a live session. Optionally generate a final-pass summary.
    Body: { "final_pass": true, "summary_style": "detailed" }
    """
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")

    body = await request.json() if request.headers.get("content-type") == "application/json" else {}
    do_final_pass = body.get("final_pass", True)
    summary_style = body.get("summary_style", "detailed")

    result = await session.end(
        do_final_pass=do_final_pass,
        summary_style=summary_style,
    )

    return result


@app.get("/api/live/{session_id}/download/{filename}")
async def download_live_file(session_id: str, filename: str):
    """Download a file from a completed live session."""
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    file_path = session.output_dir / filename
    if not file_path.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(
        file_path,
        filename=filename,
        media_type="application/octet-stream",
    )


# ── Static Files & Pages ──

@app.get("/", response_class=HTMLResponse)
async def index():
    return (STATIC_DIR / "index.html").read_text()


@app.get("/live", response_class=HTMLResponse)
async def live_page():
    return (STATIC_DIR / "live.html").read_text()


@app.get("/help", response_class=HTMLResponse)
async def help_page():
    return (STATIC_DIR / "help.html").read_text()


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ── Startup ──

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
