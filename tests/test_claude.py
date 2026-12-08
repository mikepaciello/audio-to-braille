"""Claude summarization with the real SDK and a fake network (Haiku 5.5)."""

import json

import anthropic
import pytest

# Newer SDK versions use the httpx2 package; older ones use httpx.
try:
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx

import pipeline as P


def make_client(handler):
    return anthropic.Anthropic(
        api_key="test-key",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def message(content, stop_reason="end_turn"):
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


@pytest.fixture
def requests_seen(monkeypatch):
    seen = []

    def use(handler):
        def wrapped(request):
            seen.append(json.loads(request.content))
            return handler(request)

        monkeypatch.setattr(P, "_claude_client", lambda: make_client(wrapped))
        return seen

    return use


def test_thinking_block_first_is_skipped(requests_seen):
    """Haiku 5.5 may start with a thinking block; text is found by type."""
    seen = requests_seen(
        lambda r: httpx.Response(
            200,
            json=message([
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": " The speaker explained braille. "},
            ]),
        )
    )
    assert P.summarize_with_claude("A long transcript.", "brief") == "The speaker explained braille."
    body = seen[0]
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"] == {"effort": "low"}
    assert body["max_tokens"] >= 4096
    assert "approximately 150 words" in body["messages"][0]["content"]
    assert body["messages"][-1]["role"] == "user"  # no prefill


def test_live_segment_uses_server_model(requests_seen):
    seen = requests_seen(
        lambda r: httpx.Response(200, json=message([{"type": "text", "text": "Segment summary."}]))
    )
    out = P.summarize_live_segment("words " * 50, 3, "Earlier context.", model=None)
    assert out == "Segment summary."
    assert seen[0]["model"] == P.CLAUDE_MODEL
    assert "Segment 3 transcript" in seen[0]["messages"][0]["content"]


def test_no_text_raises_plain_error(requests_seen):
    requests_seen(
        lambda r: httpx.Response(
            200,
            json=message([{"type": "thinking", "thinking": "", "signature": "s"}], "max_tokens"),
        )
    )
    with pytest.raises(P.SummaryError, match="no summary text"):
        P.summarize_with_claude("Transcript text.")


def test_empty_transcript_is_refused_without_a_call(requests_seen):
    seen = requests_seen(lambda r: httpx.Response(500))
    with pytest.raises(P.SummaryError, match="empty"):
        P.summarize_with_claude("   ")
    assert seen == []


def test_effort_rejected_retries_without_it(requests_seen):
    def handler(request):
        if "output_config" in json.loads(request.content):
            return httpx.Response(
                400,
                json={"type": "error", "error": {"type": "invalid_request_error", "message": "effort not supported"}},
            )
        return httpx.Response(200, json=message([{"type": "text", "text": "Fallback worked."}]))

    seen = requests_seen(handler)
    assert P.summarize_with_claude("Transcript.") == "Fallback worked."
    assert "output_config" in seen[0] and "output_config" not in seen[1]


def test_effort_can_be_turned_off(requests_seen, monkeypatch):
    monkeypatch.setattr(P, "CLAUDE_EFFORT", "")
    seen = requests_seen(
        lambda r: httpx.Response(200, json=message([{"type": "text", "text": "OK."}]))
    )
    P.summarize_with_claude("Transcript.")
    assert "output_config" not in seen[0]
