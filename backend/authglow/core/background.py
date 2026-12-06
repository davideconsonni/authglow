"""Fire-and-forget task helper.

``asyncio.create_task`` hands back a task that the event loop only holds a
weak reference to. Without a strong reference somewhere, the task can be
garbage-collected mid-flight and never finish — CPython then reports
``Task was destroyed but it is pending!`` and the work is silently lost.

:func:`spawn` keeps a strong reference until the task completes, so
"fire and forget" really means "runs to completion, nobody awaits it".
The set is drained by a done-callback, so it never leaks across requests.
"""

import asyncio
from typing import Any, Coroutine, Set

_pending: Set["asyncio.Task[Any]"] = set()


def spawn(coro: Coroutine[Any, Any, Any]) -> "asyncio.Task[Any]":
    """Schedule *coro* on the running loop, keeping it alive until done."""
    task = asyncio.create_task(coro)
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return task
