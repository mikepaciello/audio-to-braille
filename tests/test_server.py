"""Server settings and the tab icon."""

import threading
import time

import httpx
import pytest
import uvicorn

import app as app_module


@pytest.fixture(scope="module")
def base():
    config = uvicorn.Config(app_module.app, host="127.0.0.1", port=8766, log_level="error")
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield "http://127.0.0.1:8766"
    srv.should_exit = True
    t.join(5)


def test_host_defaults_to_this_computer(monkeypatch):
    monkeypatch.delenv("BRAILLE_HOST", raising=False)
    assert app_module.server_host() == "127.0.0.1"


def test_blank_host_means_this_computer(monkeypatch):
    monkeypatch.setenv("BRAILLE_HOST", "  ")
    assert app_module.server_host() == "127.0.0.1"


def test_host_can_be_opened_deliberately(monkeypatch):
    monkeypatch.setenv("BRAILLE_HOST", "0.0.0.0")
    assert app_module.server_host() == "0.0.0.0"


def test_favicon_served(base):
    for path in ("/favicon.ico", "/static/favicon.svg"):
        r = httpx.get(base + path)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("image/svg+xml")
        assert r.text.lstrip().startswith("<svg")


def test_pages_link_the_icon(base):
    for path in ("/", "/live", "/help"):
        assert 'rel="icon" href="/static/favicon.svg"' in httpx.get(base + path).text
