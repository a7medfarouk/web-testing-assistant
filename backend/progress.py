"""Live progress of model calls, so the tester can see the model is working.

The browser sends a random id in the X-Call-Id header with any request that calls the
model, and polls GET /api/progress/{id} while it waits. The endpoint wraps its work in
track(id). model_client.chat streams the reply from Ollama and reports each chunk here,
and callers can name the current stage (e.g. "Fixing the tests").

Ollama doesn't say how long a reply will be, so there is no percentage: progress is the
stage, the elapsed time and a live count of streamed chunks (about one token each). The
exact token counts still come from Ollama when the call ends.

Without a tracked id every function here does nothing, so the model code works the same
in tests and scripts.
"""
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

MAX_ID_LENGTH = 64
KEEP_SECONDS = 300  # finished entries are kept this long, so a late poll still sees "done"

_current = ContextVar("model_call_id", default=None)
_calls = {}
_lock = threading.Lock()


def _prune(now):
    for call_id in [k for k, v in _calls.items() if v["finished"] and now - v["finished"] > KEEP_SECONDS]:
        del _calls[call_id]


@contextmanager
def track(call_id):
    """Record progress for model calls made inside this block under call_id."""
    if not call_id or len(call_id) > MAX_ID_LENGTH:
        yield
        return
    now = time.time()
    with _lock:
        _prune(now)
        _calls[call_id] = {"state": "waiting", "stage": None, "calls": 0, "chunks": 0,
                           "started": now, "call_started": None, "finished": None}
    token = _current.set(call_id)
    try:
        yield
    finally:
        _current.reset(token)
        with _lock:
            _calls[call_id]["state"] = "done"
            _calls[call_id]["finished"] = time.time()


def _update(**changes):
    call_id = _current.get()
    if call_id is None:
        return
    with _lock:
        entry = _calls.get(call_id)
        if entry is not None:
            entry.update(changes)


def stage(text):
    """Name what the model is doing now, e.g. 'Designing tests'."""
    _update(stage=text)


def call_started():
    """A request to Ollama was sent: the model is reading the prompt."""
    call_id = _current.get()
    if call_id is None:
        return
    with _lock:
        entry = _calls.get(call_id)
        if entry is not None:
            entry.update(state="reading_prompt", calls=entry["calls"] + 1, chunks=0,
                         call_started=time.time())


def chunk_received(count):
    """The model has streamed `count` chunks of its reply so far."""
    _update(state="generating", chunks=count)


def get(call_id):
    """What the tester sees, or None if the id is unknown (the request hasn't started)."""
    with _lock:
        entry = _calls.get(call_id)
        if entry is None:
            return None
        entry = dict(entry)
    end = entry["finished"] or time.time()
    return {
        "state": entry["state"],  # waiting / reading_prompt / generating / done
        "stage": entry["stage"],
        "calls": entry["calls"],  # model calls made so far by this request (retries, fixes)
        "chunks": entry["chunks"],  # streamed chunks of the current call: about one token each
        "elapsed_s": round(end - entry["started"], 1),
        "call_elapsed_s": round(end - entry["call_started"], 1) if entry["call_started"] else None,
    }
