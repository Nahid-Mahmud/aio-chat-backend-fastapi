import asyncio
import threading
import time
import uuid
from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager

from app.core.ai_models import SOURCE_EVENTS_MAX_SECONDS

Subscriber = tuple[asyncio.AbstractEventLoop, asyncio.Event]

_subscribers: dict[uuid.UUID, set[Subscriber]] = {}
_lock = threading.Lock()


@contextmanager
def subscribe(notebook_id: uuid.UUID) -> Generator[asyncio.Event]:
    """Yield an event that is set whenever this notebook's sources change."""
    subscriber = (asyncio.get_running_loop(), asyncio.Event())
    with _lock:
        _subscribers.setdefault(notebook_id, set()).add(subscriber)
    try:
        yield subscriber[1]
    finally:
        with _lock:
            _subscribers[notebook_id].discard(subscriber)
            if not _subscribers[notebook_id]:
                del _subscribers[notebook_id]


def publish(notebook_id: uuid.UUID) -> None:
    """Wake every open stream of this notebook. Safe to call from any thread."""
    with _lock:
        subscribers = list(_subscribers.get(notebook_id, ()))
    for loop, changed in subscribers:
        try:
            loop.call_soon_threadsafe(changed.set)
        except RuntimeError:
            pass  # loop closed; no listener left


async def stream_changes(notebook_id: uuid.UUID) -> AsyncGenerator[None]:
    """Yield once at the start, then once per change, until the time limit."""
    deadline = time.monotonic() + SOURCE_EVENTS_MAX_SECONDS
    with subscribe(notebook_id) as changed:
        yield
        while True:
            try:
                await asyncio.wait_for(changed.wait(), deadline - time.monotonic())
            except TimeoutError:
                return
            changed.clear()
            yield
