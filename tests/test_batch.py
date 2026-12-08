"""Batch conversion: progress stream stays open during long steps (finding C4)."""

import json
import threading
import time

import httpx
import pytest
import uvicorn

import app as A


@pytest.fixture
def server(monkeypatch):
    """Run the real app on a local port with a slow, fake summary step."""
    monkeypatch.setattr(A, "SSE_KEEPALIVE_SECONDS", 1)
    monkeypatch.setattr(A, "summarize_with_claude", lambda t, s: (time.sleep(4), "A short summary.")[1])
    config = uvicorn.Config(A.app, host="127.0.0.1", port=8765, log_level="error")
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield "http://127.0.0.1:8765"
    srv.should_exit = True
    t.join(5)


def test_stream_stays_open_until_done(server):
    job_id = httpx.post(f"{server}/api/upload", data={"transcript_text": "Hello braille readers."}).json()["job_id"]
    statuses, keepalives = [], 0
    with httpx.stream("GET", f"{server}/api/jobs/{job_id}/events", timeout=30) as r:
        for line in r.iter_lines():
            if line.startswith(": keepalive"):
                keepalives += 1
            elif line.startswith("data: "):
                statuses.append(json.loads(line[6:])["status"])
    assert keepalives >= 2, "keepalive comments were sent while the slow step ran"
    assert statuses[-1] == "complete"
    job = httpx.get(f"{server}/api/jobs/{job_id}").json()
    assert set(job["result_files"]) >= {"brl", "brf", "summary", "metadata"}
    brl = httpx.get(f"{server}/api/jobs/{job_id}/download/{job['result_files']['brl']}").content.decode("utf-8")
    assert brl and all(c == "\n" or 0x2800 <= ord(c) <= 0x283F for c in brl)


def test_stream_for_finished_job_ends_at_once(server):
    job_id = httpx.post(f"{server}/api/upload", data={"transcript_text": "Done quickly."}).json()["job_id"]
    deadline = time.time() + 15
    while httpx.get(f"{server}/api/jobs/{job_id}").json()["status"] != "complete":
        assert time.time() < deadline
        time.sleep(0.2)
    t0 = time.time()
    with httpx.stream("GET", f"{server}/api/jobs/{job_id}/events", timeout=10) as r:
        lines = [l for l in r.iter_lines() if l]
    assert time.time() - t0 < 2 and json.loads(lines[0][6:])["status"] == "complete"


def test_errors_are_plain_language(server, monkeypatch):
    def boom(t, s):
        raise RuntimeError("Traceback: secret internal detail")

    monkeypatch.setattr(A, "summarize_with_claude", boom)
    job_id = httpx.post(f"{server}/api/upload", data={"transcript_text": "x"}).json()["job_id"]
    deadline = time.time() + 10
    while (job := httpx.get(f"{server}/api/jobs/{job_id}").json())["status"] != "error":
        assert time.time() < deadline
        time.sleep(0.1)
    assert "internal detail" not in job["error"] and "try again" in job["error"]


def test_batch_download_blocks_path_tricks(server, tmp_path):
    job_id = httpx.post(f"{server}/api/upload", data={"transcript_text": "x"}).json()["job_id"]
    # An encoded traversal reaches the server as one path segment and is refused.
    r = httpx.get(f"{server}/api/jobs/{job_id}/download/..%2F..%2Fapp.py")
    assert r.status_code == 404
    # The guard itself, for names a browser would never normalise away.
    (tmp_path / "job").mkdir()
    (tmp_path / "job" / "ok.brf").write_text("x")
    assert A.safe_child(tmp_path / "job", "ok.brf") is not None
    for name in ["..", "../secret", "../../etc/passwd", "/etc/passwd", "sub/../../x"]:
        assert A.safe_child(tmp_path / "job", name) is None
