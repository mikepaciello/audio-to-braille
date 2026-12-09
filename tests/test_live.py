"""Live Zoom sessions with a fake Recall.ai (findings C1, C2, C3, S1, S2, S4, S12)."""

import base64
import hashlib
import hmac
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import app as A
import live_session as L

SECRET = "whsec_" + base64.b64encode(b"recall-test-secret-0123456789").decode()
BOT_ID = "8c2a6f0e-1111-4222-8333-944455556666"


def sign(body: bytes, msg_id="msg_1", ts=None, secret=SECRET):
    ts = str(int(time.time()) if ts is None else ts)
    key = base64.b64decode(secret.removeprefix("whsec_"))
    sig = base64.b64encode(hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest())
    return {"webhook-id": msg_id, "webhook-timestamp": ts, "webhook-signature": f"v1,{sig.decode()}"}


def transcript_event(words, speaker="Speaker One", bot_id=BOT_ID):
    """A transcript.data event shaped like Recall.ai's documented payload."""
    return {
        "event": "transcript.data",
        "data": {
            "data": {
                "words": [
                    {"text": w, "start_timestamp": {"relative": float(i)}, "end_timestamp": None}
                    for i, w in enumerate(words)
                ],
                "language_code": "en",
                "participant": {"id": 1, "name": speaker, "is_host": True, "platform": "zoom",
                                "extra_data": {}, "email": None},
            },
            "realtime_endpoint": {"id": "re_1", "metadata": {}},
            "transcript": {"id": "tr_1", "metadata": {}},
            "recording": {"id": "rec_1", "metadata": {}},
            "bot": {"id": bot_id, "metadata": {}},
        },
    }


@pytest.fixture
def recall(monkeypatch):
    """Fake Recall.ai API; records every request."""
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path, json.loads(request.content or b"null")))
        if request.url.path.endswith("/bot/"):
            return httpx.Response(201, json={"id": BOT_ID})
        if request.url.path.endswith("/leave_call/"):
            return httpx.Response(200, json={})
        return httpx.Response(404)

    fake = httpx.AsyncClient(base_url="https://us-west-2.recall.ai/api/v1",
                             transport=httpx.MockTransport(handler))
    monkeypatch.setattr(A, "recall_client", lambda: fake)
    monkeypatch.setattr(A, "RECALL_API_KEY", "recall-key")
    monkeypatch.setattr(A, "BASE_URL", "https://example.ngrok.app")
    monkeypatch.setattr(A, "RECALL_WORKSPACE_VERIFICATION_SECRET", SECRET)
    return calls


@pytest.fixture
def fast_summaries(monkeypatch):
    monkeypatch.setattr(L, "summarize_live_segment",
                        lambda segment_text, segment_number, rolling_context: f"Summary {segment_number}.")
    monkeypatch.setattr(L, "summarize_with_claude", lambda t, s: "Final summary.")


def start(client, url="https://us02web.zoom.us/j/123456789?pwd=abc", **extra):
    return client.post("/api/live/start", json={"source": "zoom", "meeting_url": url, **extra})


# ── Starting a session ──

def test_bot_request_uses_current_recall_fields(recall):
    with TestClient(A.app) as c:
        r = start(c)
        assert r.status_code == 200, r.text
        sid = r.json()["session_id"]
        method, path, body = recall[0]
        assert (method, path) == ("POST", "/api/v1/bot/")
        rc = body["recording_config"]
        assert rc["transcript"] == {"provider": {"meeting_captions": {}}}
        endpoint = rc["realtime_endpoints"][0]
        assert endpoint["type"] == "webhook" and endpoint["events"] == ["transcript.data"]
        session = A.session_manager.get_session(sid)
        assert endpoint["url"] == (
            f"https://example.ngrok.app/api/live/webhook?session={sid}&token={session.webhook_token}"
        )
        assert "transcription_options" not in body and "real_time_transcription" not in body
        assert body["bot_name"] == "Braille Transcriber"
        assert session.bot_id == BOT_ID
        assert session.braille_table == "ueb_grade2"  # Grade 2 default


@pytest.mark.parametrize("setting,value,status,phrase", [
    ("RECALL_API_KEY", "", 503, "not set up"),
    ("BASE_URL", "http://localhost:8000", 503, "public https"),
])
def test_clear_message_when_not_configured(recall, monkeypatch, setting, value, status, phrase):
    monkeypatch.setattr(A, setting, value)
    with TestClient(A.app) as c:
        r = start(c)
    assert r.status_code == status and phrase in r.json()["detail"]
    assert recall == []


@pytest.mark.parametrize("url", ["", "http://zoom.us/j/1", "https://evil.example.com/j/1",
                                 "https://zoom.us.evil.com/j/1", "not a url"])
def test_rejects_non_zoom_links(recall, url):
    with TestClient(A.app) as c:
        assert start(c, url).status_code == 400
    assert recall == []


def test_jwconf_is_hidden(recall):
    with TestClient(A.app) as c:
        r = c.post("/api/live/start", json={"source": "jwconf"})
        assert r.status_code == 400 and "not available" in r.json()["detail"]
        page = c.get("/live").text
        assert "jwconf" not in page.lower() and "JW Conf" not in page


def test_unknown_braille_table_refused(recall):
    with TestClient(A.app) as c:
        assert start(c, braille_table="xx").status_code == 400


def test_bot_failure_reports_plainly(monkeypatch, recall):
    fail = httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(
        lambda r: httpx.Response(400, json={"meeting_url": ["invalid"]})))
    monkeypatch.setattr(A, "recall_client", lambda: fail)
    with TestClient(A.app) as c:
        r = start(c)
    assert r.status_code == 502 and "could not join" in r.json()["detail"]


# ── Webhook security and routing ──

def post_event(c, sid, token, event, headers=None, raw=None):
    body = raw if raw is not None else json.dumps(event).encode()
    hdrs = {"content-type": "application/json", **(headers if headers is not None else sign(body))}
    return c.post(f"/api/live/webhook?session={sid}&token={token}", content=body, headers=hdrs)


def test_webhook_rejects_wrong_token_and_bad_signature(recall, fast_summaries):
    with TestClient(A.app) as c:
        sid = start(c).json()["session_id"]
        s = A.session_manager.get_session(sid)
        ev = transcript_event(["hello"])
        assert post_event(c, sid, "wrong", ev).status_code == 404
        assert post_event(c, "nope", s.webhook_token, ev).status_code == 404
        body = json.dumps(ev).encode()
        assert post_event(c, sid, s.webhook_token, ev, headers=sign(body, secret="whsec_" + base64.b64encode(b"other").decode())).status_code == 401
        assert post_event(c, sid, s.webhook_token, ev, headers={}).status_code == 401
        old = sign(body, ts=int(time.time()) - 3600)
        assert post_event(c, sid, s.webhook_token, ev, headers=old).status_code == 401
        tampered = sign(body)
        assert post_event(c, sid, s.webhook_token, ev, headers=tampered,
                          raw=body.replace(b"hello", b"HACKED")).status_code == 401
        assert s._ingest_queue.qsize() == 0 and s.accumulator.get_full_transcript() == ""


def test_signature_with_rotated_secrets_and_svix_headers():
    body = b'{"event":"x"}'
    good = sign(body)
    rotated = dict(good, **{"webhook-signature": "v1,AAAA " + good["webhook-signature"]})
    assert A.verify_recall_signature(SECRET, rotated, body)
    svix = {"svix-id": good["webhook-id"], "svix-timestamp": good["webhook-timestamp"],
            "svix-signature": good["webhook-signature"]}
    assert A.verify_recall_signature(SECRET, svix, body)
    assert not A.verify_recall_signature(SECRET, dict(good, **{"webhook-signature": "v2,xyz"}), body)
    assert not A.verify_recall_signature("", good, body)


def test_transcript_reaches_only_its_own_session(recall, fast_summaries):
    with TestClient(A.app) as c:
        sid1 = start(c).json()["session_id"]
        sid2 = start(c).json()["session_id"]
        s1, s2 = A.session_manager.get_session(sid1), A.session_manager.get_session(sid2)
        r = post_event(c, sid1, s1.webhook_token, transcript_event(["Welcome", "everyone."]))
        assert r.status_code == 200
        # An event naming a different bot is ignored, even with the right address.
        post_event(c, sid1, s1.webhook_token, transcript_event(["Intruder"], bot_id="other-bot"))
        deadline = time.time() + 5
        while s1.accumulator.get_full_transcript() == "" and time.time() < deadline:
            time.sleep(0.02)
        assert s1.accumulator.get_full_transcript() == "Welcome everyone."
        assert s2.accumulator.get_full_transcript() == ""


def test_parse_transcript_event_fields():
    item = A.parse_transcript_event(transcript_event(["Good", " morning,", "friends."], speaker="Ana"))
    assert item == {"text": "Good morning, friends.", "speaker": "Ana", "timestamp": 2.0, "bot_id": BOT_ID}
    assert A.parse_transcript_event({"event": "transcript.partial_data", "data": {}}) is None
    assert A.parse_transcript_event(transcript_event([])) is None


def test_no_fallback_to_another_session():
    m = L.LiveSessionManager()
    m.create_session("zoom").bot_id = "bot-a"
    assert m.find_session_by_bot("bot-b") is None
    assert m.find_session_by_bot("") is None


# ── Ending a session ──

def test_end_session_removes_bot_and_returns_files(recall, fast_summaries):
    with TestClient(A.app) as c:
        sid = start(c).json()["session_id"]
        s = A.session_manager.get_session(sid)
        words = ("word " * 120).split()
        post_event(c, sid, s.webhook_token, transcript_event(words))
        r = c.post(f"/api/live/{sid}/end", json={"final_pass": True})
        assert r.status_code == 200, r.text
        assert ("POST", f"/api/v1/bot/{BOT_ID}/leave_call/", None) in recall
        files = r.json()["files"]
        assert files["final_brf"] == "final_summary.brf"
        assert r.json()["segments_processed"] == 1
        dl = c.get(f"/api/live/{sid}/download/{files['final_brf']}")
        assert dl.status_code == 200 and dl.content
        # Ending twice is harmless and does not call Recall.ai again.
        n = len(recall)
        assert c.post(f"/api/live/{sid}/end", json={}).status_code == 200
        assert len(recall) == n


def test_text_is_processed_in_order(fast_summaries):
    import asyncio

    async def run():
        s = L.LiveSession("t1", "zoom")
        s.start()
        for i in range(200):
            s.enqueue_text(f"w{i}")
        await s.end(do_final_pass=False)
        return s.accumulator.get_full_transcript()

    assert asyncio.run(run()) == " ".join(f"w{i}" for i in range(200))


def test_live_download_blocks_path_tricks(recall, fast_summaries):
    with TestClient(A.app) as c:
        sid = start(c).json()["session_id"]
        for name in ["..", "../../app.py", "%2e%2e%2fapp.py"]:
            assert c.get(f"/api/live/{sid}/download/{name}").status_code == 404


def test_malformed_requests_are_refused_cleanly(recall):
    with TestClient(A.app) as c:
        assert c.post("/api/live/start", json=[1, 2]).status_code == 400
        assert c.post("/api/live/start", content=b"not json",
                      headers={"content-type": "application/json"}).status_code == 400
        sid = start(c).json()["session_id"]
        s = A.session_manager.get_session(sid)
        body = b"[1, 2]"
        assert post_event(c, sid, s.webhook_token, None, raw=body, headers=sign(body)).status_code == 400
        body = b"{bad json"
        assert post_event(c, sid, s.webhook_token, None, raw=body, headers=sign(body)).status_code == 400


def test_pages_use_the_talktouch_name():
    with TestClient(A.app) as c:
        for path, title in [("/", "TalkTouch: Batch Convert"), ("/live", "TalkTouch: Live Session"),
                            ("/help", "TalkTouch: Help")]:
            page = c.get(path).text
            assert f"<title>{title}</title>" in page
            assert "<h1>TalkTouch</h1>" in page and "Talks you can touch." in page
            assert "blob/main/LICENSE" in page
