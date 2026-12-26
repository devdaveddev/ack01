"""Keep a free Render service awake by requesting its own public address.

Render stops a free web service after 15 minutes without inbound traffic. A request to the public URL
goes out and back in through Render's proxy, so it counts as traffic; one to localhost would not.

Render sets RENDER_EXTERNAL_URL itself, so this is on there and off everywhere else. ACK_KEEPALIVE=0
turns it off. It cannot wake a service that is already stopped: that takes a request from outside.
"""

import logging
import os
import threading
import urllib.request
from contextlib import asynccontextmanager

INTERVAL = 600  # seconds; under Render's 15 minutes, with room for one failed ping to be retried
RETRY = 60  # seconds to wait after a failed ping
TIMEOUT = 30

log = logging.getLogger("uvicorn.error")  # uvicorn's own logger, so failures show in Render's logs


def target() -> str | None:
    base = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if not base or os.environ.get("ACK_KEEPALIVE", "1") == "0":
        return None
    return base + "/api/health"


def ping(url: str) -> bool:
    request = urllib.request.Request(url, headers={"User-Agent": "ack01-keepalive"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            response.read()
        return True
    except Exception as e:  # a failed ping must never end the loop
        log.warning("keep-alive ping failed: %s", e)
        return False


def run(url: str, stop: threading.Event) -> None:
    delay = INTERVAL
    while not stop.wait(delay):
        delay = INTERVAL if ping(url) else RETRY


@asynccontextmanager
async def lifespan(app):
    """Ping for as long as the app is serving."""
    url, stop = target(), threading.Event()
    if url:
        log.info("keep-alive: requesting %s every %d seconds", url, INTERVAL)
        threading.Thread(target=run, args=(url, stop), name="keepalive", daemon=True).start()
    try:
        yield
    finally:
        stop.set()
