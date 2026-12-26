"""The keep-alive pings the public health address on Render, and stays off everywhere else."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

from ack.hosted import keepalive
from ack.hosted.api import create_app


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    monkeypatch.delenv("ACK_KEEPALIVE", raising=False)


def test_off_without_render_and_when_disabled(monkeypatch):
    assert keepalive.target() is None
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://site.example/")
    assert keepalive.target() == "https://site.example/api/health"
    monkeypatch.setenv("ACK_KEEPALIVE", "0")
    assert keepalive.target() is None


def test_a_failed_ping_is_reported_not_raised(monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("down")
    monkeypatch.setattr(keepalive.urllib.request, "urlopen", refuse)
    assert keepalive.ping("https://site.example/api/health") is False


def test_a_failure_is_retried_sooner(monkeypatch):
    waits, results = [], iter([True, False, True])

    class Stop:
        def wait(self, delay):
            waits.append(delay)
            return len(waits) > 3
    monkeypatch.setattr(keepalive, "ping", lambda url: next(results))
    keepalive.run("https://site.example", Stop())
    assert waits == [keepalive.INTERVAL, keepalive.INTERVAL, keepalive.RETRY, keepalive.INTERVAL]


def test_the_app_pings_while_serving_and_stops_after(tmp_path, monkeypatch):
    pinged = threading.Event()
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://site.example")
    monkeypatch.setattr(keepalive, "INTERVAL", 0.01)
    monkeypatch.setattr(keepalive, "ping", lambda url: pinged.set() or True)
    with TestClient(create_app(f"sqlite:///{tmp_path / 'test.db'}")):
        assert pinged.wait(5)
    deadline = time.monotonic() + 5
    while any(t.name == "keepalive" for t in threading.enumerate()):
        assert time.monotonic() < deadline
        time.sleep(0.01)
