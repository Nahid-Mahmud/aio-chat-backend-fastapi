# Replace source polling with Server-Sent Events (SSE)

## Context

After a video is added, the frontend calls `GET /notebooks/{id}/sources` every 2.5 seconds until embedding finishes. The user wants this event-driven: the backend should tell the browser when a source changes.

Decisions made by the user: **in-memory** events (one API process), and change **both repos**.

## How it will work

1. The user adds a video. The list shows it as `pending`, so the browser opens `GET /notebooks/{id}/sources/events`.
2. The background task commits a new status, then publishes "this notebook changed".
3. The open stream sends a `sources_changed` event, and the browser refetches the list once.
4. When nothing is `pending` or `processing`, the browser closes the stream.

The event is only a signal; the database stays the source of truth. The stream also sends one event as soon as it subscribes, so a change that happens before connecting or during a reconnect is not missed.

## Backend (this repo)

**New `app/services/source_events.py`**
- A lock-protected dict: `notebook_id` → set of `(event loop, asyncio.Event)`.
- `subscribe(notebook_id)`: context manager that yields the `asyncio.Event` and always removes it on exit, including empty dict entries.
- `publish(notebook_id)`: ingestion runs in a worker thread, so it uses `loop.call_soon_threadsafe(event.set)`. It ignores a closed loop, so a failed notification can never mark a finished source as `failed`.
- `stream_changes(notebook_id)`: yields once at the start, then once per change. It clears the event *before* yielding, so changes during a send are kept. It ends after `SOURCE_EVENTS_MAX_SECONDS`.

**`app/core/ai_models.py`**: add `SOURCE_EVENTS_MAX_SECONDS = 60`. The browser reconnects automatically. The limit makes login get rechecked, and stops an open stream from blocking a server shutdown or dev reload for longer than that.

**`app/services/ingestion_service.py`**: call `publish` **after** `db.commit()` in `_claim`, `_save_result` and `_mark_failed`. Get `notebook_id` through `.returning(...)` in the two `UPDATE`s, and read it before the commit in `_save_result`. Function signatures stay the same.

**`app/api/routes/notebooks.py`**: add `GET /{notebook_id}/sources/events`
- Use FastAPI's built-in `EventSourceResponse` and `ServerSentEvent` (`fastapi.sse`). It already sends keep-alive pings and no-buffering headers. No new package.
- Declare it **above** `/{source_id}`, otherwise `events` is parsed as a UUID and returns 422.
- Check ownership in a dependency using `notebook_service.get_notebook`, so 401/404 are sent before the stream starts.
- That dependency then calls `db.close()`. Without this, every open stream would hold a database connection from the pool.
- Send non-empty `data` (the notebook ID), because browsers ignore events without data.

## Frontend (`../personal-ai-chatbot`)

**`src/hooks/useNotebookSources.ts`**
- Remove `POLL_INTERVAL_MS`, `pollingInterval` and `skipPollingIfUnfocused`. Rename `shouldPoll` to `shouldListen`, with the same condition (including the 15-minute stuck check).
- Add an effect that opens `new EventSource(url, { withCredentials: true })` while `shouldListen` is true, and closes it on cleanup.
- On `sources_changed`, refetch. RTK Query drops a refetch while another is running, so first wait for `getRunningQueryThunk`, and run once more if another event arrives meanwhile.
- `EventSource` reconnects by itself after a dropped connection, but gives up on an HTTP error such as an expired login. When `readyState` is `CLOSED`, wait 5 seconds, refetch (axios refreshes the cookie on 401), then open a new stream.
- Return value stays the same, so no component changes.

**`src/utils/callOpenRouter.ts`**: export the existing `getEndpointUrl` and reuse it.

## Tests and docs

- `tests/test_notebooks.py`:
  - `publish` from another thread wakes a subscriber, but not one on another notebook
  - a change published while an event is being sent is kept
  - subscribers are removed on exit
  - the route returns 401 and 404, and closes the session before streaming (add `close` to `FakeNotebookSession`)
  - with a very short time limit, the route sends the first event as `text/event-stream` and ends
  - `_claim`, `_save_result` and `_mark_failed` publish only after commit
- Update the routes in `README.md` and `docs/project-run-guide.md`, and the polling text in `concepts/youtube-notebook-implementation-guide.md` (sections 8.6 and Chapter 12). State the one-process limit there, with Postgres `LISTEN/NOTIFY` as the next step.

## Step-by-step guide

Follow the steps in order. Steps 1 to 5 are in this repo, step 6 is in `personal-ai-chatbot`, and step 7 covers the docs. No new packages and no migration.

This code was tested in a separate copy of both repos: all backend tests, the TypeScript check and lint passed. It has not been tried in a real browser or against a real Postgres yet; step 8 does that.

### Step 1: Add the time limit

At the end of `app/core/ai_models.py`:

```python
SOURCE_EVENTS_MAX_SECONDS = 60  # the browser reconnects after this
```

### Step 2: Create the event module

This connects the background task to the open browser streams. Create `app/services/source_events.py`:

```python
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
            pass  # the loop is closed, so nobody is listening any more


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
            changed.clear()  # before yielding, so a change during the send is kept
            yield
```

How to read it:

- **`subscribe`**: each open stream adds itself to the dict, and always removes itself when it ends.
- **`publish`**: ingestion runs in a worker thread, and `asyncio.Event` is not thread-safe. `call_soon_threadsafe` asks the stream's own event loop to set it.
- **`stream_changes`**: the first `yield` runs right after subscribing. It makes the browser refetch, which covers any change that happened before it connected.

### Step 3: Publish after each status change

In `app/services/ingestion_service.py`, add `source_events` to the `from app.services import (...)` list. Then replace `_claim` and `_mark_failed`:

```python
def _claim(source_id: uuid.UUID) -> str | None:
    """Move pending → processing. Return the video ID, or None if not available."""
    with SessionLocal() as db:
        row = db.execute(
            update(NotebookSource)
            .where(NotebookSource.id == source_id, NotebookSource.status == "pending")
            .values(status="processing", error_message=None)
            .returning(NotebookSource.video_id, NotebookSource.notebook_id)
        ).one_or_none()
        db.commit()
    if row is None:
        return None
    source_events.publish(row.notebook_id)
    return row.video_id


def _mark_failed(source_id: uuid.UUID, message: str) -> None:
    with SessionLocal() as db:
        notebook_id = db.scalar(
            update(NotebookSource)
            .where(NotebookSource.id == source_id)
            .values(status="failed", error_message=message)
            .returning(NotebookSource.notebook_id)
        )
        db.commit()
    if notebook_id is not None:  # None: the user deleted the source
        source_events.publish(notebook_id)
```

At the end of `_save_result`, replace the last `db.commit()`:

```python
        source.error_message = None
        notebook_id = source.notebook_id  # read it before the commit
        db.commit()
    source_events.publish(notebook_id)
```

Always publish **after** the commit. Otherwise the browser could refetch before the new status is saved, and still see the old one.

### Step 4: Add the route

In `app/api/routes/notebooks.py`, change the imports:

```python
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, BackgroundTasks, Depends, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
```

Add `source_events` to the `from app.services import (...)` list. Then put this **above** the `/{notebook_id}/sources/{source_id}` routes:

```python
def check_notebook_access(
    notebook_id: uuid.UUID, db: DbDep, current_user: CurrentUserDep
) -> None:
    notebook_service.get_notebook(db, current_user, notebook_id)
    db.close()  # give the connection back; the stream stays open but needs no database


# Keep this above "/{source_id}", or "events" is read as a source ID.
@router.get(
    "/{notebook_id}/sources/events",
    response_class=EventSourceResponse,
    dependencies=[Depends(check_notebook_access)],
)
async def stream_source_events(notebook_id: uuid.UUID) -> AsyncIterator[ServerSentEvent]:
    async for _ in source_events.stream_changes(notebook_id):
        yield ServerSentEvent(
            event="sources_changed", data={"notebook_id": str(notebook_id)}
        )
```

- The access check is a dependency, so a 401 or 404 is sent before the stream starts.
- Without `db.close()`, every open stream would keep one database connection from the pool.

### Step 5: Add the backend tests

In `tests/test_notebooks.py`, add `source_events` to the `from app.services import (...)` list. In `FakeNotebookSession.__init__`, add:

```python
        self.close = MagicMock()
```

Then add these classes above `class TestRetrieval`:

```python
class TestSourceEvents(unittest.IsolatedAsyncioTestCase):
    async def test_publish_from_a_thread_wakes_only_that_notebook(self) -> None:
        mine, other = uuid.uuid4(), uuid.uuid4()
        with (
            source_events.subscribe(mine) as my_event,
            source_events.subscribe(other) as other_event,
        ):
            await asyncio.to_thread(source_events.publish, mine)
            await asyncio.wait_for(my_event.wait(), 1)
            self.assertFalse(other_event.is_set())
        self.assertEqual(source_events._subscribers, {})

    async def test_a_change_during_a_send_is_kept(self) -> None:
        notebook_id = uuid.uuid4()
        stream = source_events.stream_changes(notebook_id)
        await anext(stream)  # sent as soon as the browser connects
        for _ in range(2):
            source_events.publish(notebook_id)
            await asyncio.wait_for(anext(stream), 1)
        await stream.aclose()
        self.assertEqual(source_events._subscribers, {})

    async def test_the_stream_ends_at_the_time_limit(self) -> None:
        with patch.object(source_events, "SOURCE_EVENTS_MAX_SECONDS", 0.01):
            sent = [None async for _ in source_events.stream_changes(uuid.uuid4())]
        self.assertEqual(len(sent), 1)


class TestSourceEventsRoute(NotebookRoutesTestCase):
    def _get(self, notebook: Notebook):
        with patch.object(source_events, "SOURCE_EVENTS_MAX_SECONDS", 0.01):
            return self.client.get(f"{self.URL}/{notebook.id}/sources/events")

    def test_the_owner_gets_an_event_and_the_database_is_released(self) -> None:
        response = self._get(self._seed(self.user_a, "Mine"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        self.assertEqual(response.text.count("event: sources_changed"), 1)
        self.db.close.assert_called_once()

    def test_other_users_and_guests_are_refused(self) -> None:
        private = self._seed(self.user_b, "Private")
        self.assertEqual(self._get(private).status_code, 404)
        self.client.cookies.clear()
        self.assertEqual(self._get(private).status_code, 401)


class TestIngestionPublishes(unittest.TestCase):
    def test_every_status_change_is_published_after_the_commit(self) -> None:
        source_id, notebook_id = uuid.uuid4(), uuid.uuid4()
        for name, args in (
            ("_claim", ()),
            ("_mark_failed", ("Error",)),
            ("_save_result", ("Title", "en", [], [])),
        ):
            with (
                self.subTest(step=name),
                patch.object(ingestion_service, "SessionLocal") as session,
                patch.object(ingestion_service.source_events, "publish") as publish,
            ):
                db = session.return_value.__enter__.return_value
                db.execute.return_value.one_or_none.return_value.notebook_id = notebook_id
                db.scalar.return_value = notebook_id
                db.get.return_value.notebook_id = notebook_id
                if name == "_save_result":
                    db.scalar.return_value = 0  # number of selected sources
                publish.side_effect = lambda _: db.commit.assert_called_once()
                getattr(ingestion_service, name)(source_id, *args)
                publish.assert_called_once_with(notebook_id)
```

Run them:

```bash
.venv/bin/python -m unittest discover -s tests
```

### Step 6: Replace polling in the frontend

In `src/utils/callOpenRouter.ts`, export the existing URL helper:

```ts
export function getEndpointUrl(path: string): string {
```

Replace all of `src/hooks/useNotebookSources.ts`:

```ts
import { notebookApi } from "@/redux/features/notebook/notebook.api";
import { useAppDispatch } from "@/redux/hooks";
import type { NotebookSource } from "@/types/notebook";
import { getEndpointUrl } from "@/utils/callOpenRouter";
import { useEffect } from "react";

const RECONNECT_DELAY_MS = 5000;
/** Matches backend `STALE_INGESTION_MINUTES` (`app/core/ai_models.py`). */
const STALE_INGESTION_MS = 15 * 60 * 1000;

const { useQueryState, useQuerySubscription } = notebookApi.endpoints.getNotebookSources;

const isIngesting = (source: NotebookSource) =>
  source.status === "pending" || source.status === "processing";

const isStuck = (source: NotebookSource) =>
  isIngesting(source) && Date.now() - Date.parse(source.updated_at) > STALE_INGESTION_MS;

/** The backend accepts a retry only for failed sources and for ones stuck mid-ingestion. */
export const canRetrySource = (source: NotebookSource) => source.status === "failed" || isStuck(source);

/** A notebook's sources, kept live by server events while any of them is still being ingested. */
export function useNotebookSources(notebookId: string) {
  const dispatch = useAppDispatch();
  const query = useQueryState(notebookId);
  const shouldListen = query.currentData?.some((source) => isIngesting(source) && !isStuck(source)) ?? false;
  const { refetch } = useQuerySubscription(notebookId);

  useEffect(() => {
    if (!shouldListen) return;

    let events: EventSource | undefined;
    let reconnectTimer: number | undefined;
    let isStopped = false;
    let isSyncing = false;
    let hasChanged = false;

    const sync = async () => {
      hasChanged = true;
      if (isSyncing) return; // the loop below picks the change up
      isSyncing = true;
      while (hasChanged && !isStopped) {
        hasChanged = false;
        // RTK Query ignores a refetch while a request is running, so wait for that one first.
        await dispatch(notebookApi.util.getRunningQueryThunk("getNotebookSources", notebookId));
        await refetch();
      }
      isSyncing = false;
    };

    const connect = () => {
      const source = new EventSource(getEndpointUrl(`/notebooks/${notebookId}/sources/events`), {
        withCredentials: true,
      });
      events = source;
      source.addEventListener("sources_changed", () => void sync());
      source.onerror = () => {
        // The browser reconnects by itself unless the server answered with an error, such as 401.
        if (source.readyState !== EventSource.CLOSED) return;
        reconnectTimer = window.setTimeout(async () => {
          await sync(); // axios refreshes an expired login here
          if (!isStopped) connect();
        }, RECONNECT_DELAY_MS);
      };
    };

    connect();
    return () => {
      isStopped = true;
      window.clearTimeout(reconnectTimer);
      events?.close();
    };
  }, [dispatch, notebookId, refetch, shouldListen]);

  return { ...query, refetch };
}
```

- The stream is open only while a video is `pending` or `processing`. When the list shows none, the effect's cleanup closes it.
- The returned value has the same shape, so no component changes.

Check it:

```bash
npx tsc --noEmit
npm run lint
```

### Step 7: Update the docs

- Add `GET /notebooks/{notebook_id}/sources/events` to the routes in `README.md` and `docs/project-run-guide.md`.
- Replace the polling text in `concepts/youtube-notebook-implementation-guide.md` (section 8.6 and Chapter 12), and mention the one-process limit there.

### Step 8: Try it

Follow the "Verification" section below. For the `curl` check, set `API`, `NB` and `AUTH` as in the YouTube notebook guide:

```bash
curl -N "$API/notebooks/$NB/sources/events" -H "$AUTH"
```

You should see one event at once, then `: ping` about every 15 seconds:

```text
event: sources_changed
data: {"notebook_id": "..."}

: ping
```

Add or retry a video in another terminal and new events appear. The stream ends after 60 seconds; the browser reconnects by itself, but `curl` does not.

## Limits

- Running more than one API process breaks live updates between them. The 60-second reconnect would still correct the list.
- If the server restarts during a job, that job is still lost, as today. Retry after 15 minutes still applies.

## Verification

1. Backend: `.venv/bin/python -m unittest discover -s tests`
2. Frontend: `npx tsc --noEmit` and `npm run lint`
3. The user starts the stack (no migration needed), then checks in the browser Network tab:
   - adding a video opens one `events` request, with no repeating `sources` requests every 2.5 seconds
   - the list changes to `ready` without a reload, and the `events` request closes
   - a video without captions changes to `failed`
   - restarting the API during a job makes the stream reconnect
4. `curl -N` on the events URL with the auth cookie shows the first event, then pings every 15 seconds.

I will not run git, alembic or docker; the user runs those.
