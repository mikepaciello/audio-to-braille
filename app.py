#!/usr/bin/env python3
"""
TalkTouch — Web Application
====================================
FastAPI backend with:
  - Batch processing: upload audio/text, get braille files
  - Live sessions: Zoom (Recall.ai webhook); JW Conf is hidden until its
    companion capture page exists
  - SSE streaming for real-time progress and braille output
  - Accessible static file serving
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import shutil
import time
import uuid
from urllib.parse import urlparse

# Load settings from a .env file next to this script, if python-dotenv is
# installed. Variables already set in the environment take precedence.
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except ImportError:  # pragma: no cover - optional dependency
    pass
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
    SummaryError,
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

BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
RECALL_API_KEY = os.getenv("RECALL_API_KEY", "")
RECALL_REGION = os.getenv("RECALL_REGION", "us-west-2")
# Workspace verification secret from the Recall.ai dashboard (starts with whsec_).
RECALL_WORKSPACE_VERIFICATION_SECRET = os.getenv("RECALL_WORKSPACE_VERIFICATION_SECRET", "")
RECALL_SIGNATURE_TOLERANCE_SECONDS = 300
RECALL_BOT_NAME = os.getenv("RECALL_BOT_NAME", "Braille Transcriber")

# JW Conf stays hidden until a companion capture page exists.
JW_CONF_ENABLED = False

SUMMARY_STYLE_CHOICES = {"brief", "detailed", "extended"}
SSE_KEEPALIVE_SECONDS = 15  # comment line sent this often while a step runs
LIVE_DEFAULT_TABLE = "ueb_grade2"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("audio_to_braille.app")

if RECALL_API_KEY and not RECALL_WORKSPACE_VERIFICATION_SECRET:
    logger.warning(
        "RECALL_WORKSPACE_VERIFICATION_SECRET is not set. Webhooks are checked "
        "against each session's private address only. Add the secret for full verification."
    )


def safe_child(folder: Path, name: str) -> Optional[Path]:
    """Return folder/name only if it stays inside folder; otherwise None."""
    root = folder.resolve()
    candidate = (folder / name).resolve()
    return candidate if candidate.parent == root else None


def friendly_error(exc: Exception) -> str:
    """A plain-language message for users; details go to the server log."""
    if isinstance(exc, SummaryError):
        return str(exc)
    name = type(exc).__name__
    if name in {"AuthenticationError", "PermissionDeniedError"} or "api_key" in str(exc).lower():
        return "Claude could not be reached because the API key is missing or not valid."
    if name in {"APIConnectionError", "APITimeoutError", "RateLimitError", "InternalServerError", "OverloadedError"}:
        return "Claude is busy or unreachable right now. Please try again in a few minutes."
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return "A required component is not installed on the server. See the setup guide."
    return "Something went wrong while converting this file. Please try again."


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
            async with aiofiles.open(job_dir / "transcript.txt", "w", encoding="utf-8") as f:
                await f.write(transcript)
        else:
            # Text input — read the uploaded file or use direct text
            input_path = UPLOAD_DIR / job["filename"]
            if input_path.exists():
                async with aiofiles.open(input_path, "r", encoding="utf-8", errors="replace") as f:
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
        async with aiofiles.open(job_dir / "summary.txt", "w", encoding="utf-8") as f:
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
        logger.exception("Job %s failed", job_id)
        message = friendly_error(e)
        await update_job(
            job_id,
            status=JobStatus.ERROR,
            progress=0,
            progress_message=message,
            error=message,
        )


# ── FastAPI App ──

app = FastAPI(title="TalkTouch", version="1.2.0")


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
        async with aiofiles.open(file_path, "w", encoding="utf-8") as f:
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
            if jobs[job_id]["status"] in (JobStatus.COMPLETE, JobStatus.ERROR):
                return
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=SSE_KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    # A comment line keeps the connection open during long
                    # steps (such as transcribing a long recording) and is
                    # ignored by the browser.
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {data}\n\n"
                parsed = json.loads(data)
                if parsed.get("status") in ("complete", "error"):
                    break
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
    file_path = safe_child(JOBS_DIR / job_id, filename)
    if not file_path or not file_path.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(
        file_path,
        filename=filename,
        media_type="application/octet-stream",
    )


# ── Live Session Endpoints (Zoom via Recall.ai) ──

_http_client = None


def recall_client():
    """Shared HTTP client for Recall.ai, so connections are reused."""
    global _http_client
    import httpx

    if _http_client is None:
        _http_client = httpx.AsyncClient(
            base_url=f"https://{RECALL_REGION}.recall.ai/api/v1",
            headers={"Authorization": f"Token {RECALL_API_KEY}"},
            timeout=15.0,
        )
    return _http_client


def is_zoom_url(url: str) -> bool:
    """True for https Zoom meeting links (zoom.us, zoomgov.com and subdomains)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and any(
        host == d or host.endswith("." + d) for d in ("zoom.us", "zoomgov.com")
    )


def build_bot_request(meeting_url: str, webhook_url: str) -> dict:
    """
    Create Bot request body for Recall.ai: transcript from Zoom's own
    captions, delivered in real time to this session's webhook address.
    """
    return {
        "meeting_url": meeting_url,
        "bot_name": RECALL_BOT_NAME,
        "recording_config": {
            "transcript": {"provider": {"meeting_captions": {}}},
            "realtime_endpoints": [
                {"type": "webhook", "url": webhook_url, "events": ["transcript.data"]}
            ],
            # No video is needed, so none is captured.
            "video_mixed_mp4": None,
        },
    }


def verify_recall_signature(secret: str, headers, body: bytes, now: float | None = None) -> bool:
    """
    Verify a request signed by Recall.ai with the workspace verification secret.

    Signed content is "<webhook-id>.<webhook-timestamp>.<body>", signed with
    HMAC-SHA256 using the base64-decoded secret (after its "whsec_" prefix).
    The webhook-signature header holds one or more "v1,<base64>" entries.
    Legacy svix-* header names are accepted too.
    """
    msg_id = headers.get("webhook-id") or headers.get("svix-id")
    timestamp = headers.get("webhook-timestamp") or headers.get("svix-timestamp")
    signatures = headers.get("webhook-signature") or headers.get("svix-signature")
    if not (secret and msg_id and timestamp and signatures):
        return False
    try:
        sent_at = int(timestamp)
        key = base64.b64decode(secret.removeprefix("whsec_"))
    except (ValueError, TypeError):
        return False
    current = time.time() if now is None else now
    if abs(current - sent_at) > RECALL_SIGNATURE_TOLERANCE_SECONDS:
        return False
    signed = f"{msg_id}.{timestamp}.".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest())
    for entry in signatures.split():
        version, _, signature = entry.partition(",")
        if version == "v1" and hmac.compare_digest(signature.encode(), expected):
            return True
    return False


def parse_transcript_event(event: dict) -> dict | None:
    """
    Pull the text, speaker, timing and bot ID out of a Recall.ai
    transcript.data event. Returns None for other events or empty text.
    """
    if event.get("event") != "transcript.data":
        return None
    data = event.get("data") or {}
    inner = data.get("data") or {}
    words = inner.get("words") or []
    text = " ".join((w.get("text") or "").strip() for w in words).strip()
    text = " ".join(text.split())
    if not text:
        return None
    last = words[-1] if words else {}
    start = (last.get("start_timestamp") or {}).get("relative")
    return {
        "text": text,
        "speaker": (inner.get("participant") or {}).get("name"),
        "timestamp": float(start) if isinstance(start, (int, float)) else 0.0,
        "bot_id": (data.get("bot") or {}).get("id"),
    }


@app.post("/api/live/start")
async def start_live_session(request: Request):
    """
    Start a live braille session.
    Body: { "meeting_url": "...", "source": "zoom", "braille_table": "ueb_grade2" }
    The Claude model is set on the server, never by the browser.
    """
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "The request could not be read.")
    meeting_url = str(body.get("meeting_url") or "").strip()
    source = body.get("source", "zoom")
    braille_table = body.get("braille_table") or LIVE_DEFAULT_TABLE
    if braille_table not in BRAILLE_TABLES:
        raise HTTPException(400, "Unknown braille table.")

    if source == "jwconf" and not JW_CONF_ENABLED:
        raise HTTPException(400, "JW Conf sessions are not available yet.")
    if source != "zoom":
        raise HTTPException(400, "Unknown session source.")
    if not RECALL_API_KEY:
        raise HTTPException(
            503,
            "Live Zoom sessions are not set up on this server. "
            "Add RECALL_API_KEY to the server settings and restart it.",
        )
    if not BASE_URL.startswith("https://"):
        raise HTTPException(
            503,
            "Live Zoom sessions need a public https address. "
            "Set BASE_URL to your ngrok https address and restart the server.",
        )
    if not is_zoom_url(meeting_url):
        raise HTTPException(
            400,
            "Enter a Zoom meeting link that starts with https:// and points to zoom.us.",
        )

    session = session_manager.create_session(
        source=source,
        meeting_url=meeting_url,
        braille_table=braille_table,
    )
    webhook_url = (
        f"{BASE_URL}/api/live/webhook?session={session.id}&token={session.webhook_token}"
    )

    try:
        resp = await recall_client().post("/bot/", json=build_bot_request(meeting_url, webhook_url))
        resp.raise_for_status()
        session.bot_id = resp.json().get("id")
    except Exception:
        logger.exception("Session %s: Recall.ai bot could not be created", session.id)
        session_manager.discard(session.id)
        raise HTTPException(
            502,
            "The transcription bot could not join the meeting. "
            "Check the meeting link and the Recall.ai settings, then try again.",
        )
    if not session.bot_id:
        session_manager.discard(session.id)
        raise HTTPException(502, "The transcription bot could not join the meeting.")

    session.add_status_message(
        f"The \"{RECALL_BOT_NAME}\" bot is joining the meeting. "
        "Braille summaries will appear here every 2 to 3 minutes once the speaker begins."
    )
    session.start()
    return {"session_id": session.id}


@app.post("/api/live/webhook")
async def live_webhook(request: Request):
    """
    Receive real-time transcript events from a Recall.ai bot.
    Each session has its own private webhook address (session + token).
    When the workspace verification secret is set, every request must
    also carry a valid Recall.ai signature. Text is queued and the
    request is acknowledged at once.
    """
    session = session_manager.get_session(request.query_params.get("session", ""))
    token = request.query_params.get("token", "")
    if not session or not hmac.compare_digest(token.encode(), session.webhook_token.encode()):
        raise HTTPException(404, "Not found")

    body = await request.body()
    if RECALL_WORKSPACE_VERIFICATION_SECRET and not verify_recall_signature(
        RECALL_WORKSPACE_VERIFICATION_SECRET, request.headers, body
    ):
        raise HTTPException(401, "Signature not valid")

    try:
        event = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Body is not JSON")
    if not isinstance(event, dict):
        raise HTTPException(400, "Unexpected body")

    item = parse_transcript_event(event)
    if item and session.active:
        if session.bot_id and item["bot_id"] and item["bot_id"] != session.bot_id:
            logger.warning("Session %s: ignored transcript from another bot", session.id)
        else:
            session.enqueue_text(item["text"], item["speaker"], item["timestamp"])

    return {"status": "ok"}


@app.post("/api/live/{session_id}/audio-text")
async def receive_audio_text(session_id: str, request: Request):
    """
    Receive transcript text from browser-based audio capture (JW Conf mode).
    Disabled until a companion capture page exists.
    """
    session = session_manager.get_session(session_id)
    if not JW_CONF_ENABLED or not session or session.source != "jwconf":
        raise HTTPException(404, "Not found")

    body = await request.json()
    session.enqueue_text(body.get("text", ""), body.get("speaker"), body.get("timestamp", 0.0))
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

    body = {}
    if (request.headers.get("content-type") or "").startswith("application/json"):
        try:
            body = await request.json()
        except ValueError:
            body = {}
    do_final_pass = bool(body.get("final_pass", True))
    summary_style = body.get("summary_style", "detailed")
    if summary_style not in SUMMARY_STYLE_CHOICES:
        summary_style = "detailed"

    # Remove the bot from the meeting first, so it leaves promptly and
    # stops being billed, even if the final summary takes a while.
    if session.bot_id and RECALL_API_KEY and session.active:
        try:
            resp = await recall_client().post(f"/bot/{session.bot_id}/leave_call/")
            if resp.status_code >= 400:
                # 400 also means the bot already left (meeting ended).
                logger.info("Session %s: leave_call returned %s", session.id, resp.status_code)
        except Exception:
            logger.exception("Session %s: could not remove the bot", session.id)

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
    file_path = safe_child(session.output_dir, filename)
    if not file_path or not file_path.is_file():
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


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


# ── Startup ──

def server_host() -> str:
    """Address to listen on. Defaults to this computer only (127.0.0.1).

    Set BRAILLE_HOST=0.0.0.0 in .env only if you deliberately want other
    devices on your network to reach TalkTouch.
    """
    return os.getenv("BRAILLE_HOST", "").strip() or "127.0.0.1"


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=server_host(), port=8000)
