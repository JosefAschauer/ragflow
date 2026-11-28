#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

import asyncio
import base64
import contextvars
import functools
import hashlib
import logging
import os
import subprocess
import sys
import threading
import uuid
from urllib.parse import urljoin

from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)
_LONG_TIME_THREAD_POOL_EXECUTOR = ThreadPoolExecutor(max_workers=int(os.getenv("LONG_TIME_THREAD_POOL_WORKERS", "1")), thread_name_prefix="long-time")


def get_uuid():
    return uuid.uuid1().hex


# OAuth avatar fetch: bounded size; each redirect hop is SSRF-checked and DNS-pinned
# (see common.ssrf_guard).
_OAUTH_AVATAR_MAX_BYTES = int(os.environ.get("RAGFLOW_OAUTH_AVATAR_MAX_BYTES", str(5 * 1024 * 1024)))
_OAUTH_AVATAR_MAX_REDIRECTS = int(os.environ.get("RAGFLOW_OAUTH_AVATAR_MAX_REDIRECTS", "5"))
_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})


async def download_img(url):
    """Fetch an image URL and return a data URI, or empty string on failure / SSRF block.

    URLs must resolve only to globally routable addresses; redirects are followed
    only up to ``_OAUTH_AVATAR_MAX_REDIRECTS`` with each target validated.
    """
    if not url:
        return ""
    if not isinstance(url, str):
        url = str(url)
    url = url.strip()
    if not url:
        return ""

    current_url = url
    redirect_hops = 0

    # Match common/http_client.py defaults without importing http_client (avoids
    # pulling settings and keeps this path usable in lightweight test envs).
    request_timeout = float(os.environ.get("HTTP_CLIENT_TIMEOUT", "15"))
    proxy = os.environ.get("HTTP_CLIENT_PROXY")
    user_agent = os.environ.get("HTTP_CLIENT_USER_AGENT", "ragflow-http-client")

    from common.ssrf_guard import assert_url_is_safe, pin_dns_global

    while redirect_hops <= _OAUTH_AVATAR_MAX_REDIRECTS:
        try:
            hostname, pin_ip = assert_url_is_safe(current_url)
        except ValueError as exc:
            logger.warning("download_img rejected URL (SSRF guard): %s", exc)
            return ""

        import httpx

        timeout = httpx.Timeout(request_timeout)
        headers = {}
        if user_agent:
            headers["User-Agent"] = user_agent

        async def _stream_one_get() -> tuple[str, str | None]:
            """Return ``('redirect', new_url)``, ``('data', data_uri)``, or ``('fail', None)``."""
            with pin_dns_global(hostname, pin_ip):
                async with httpx.AsyncClient(
                    timeout=timeout,
                    follow_redirects=False,
                    proxy=proxy,
                ) as client:
                    async with client.stream("GET", current_url, headers=headers or None) as response:
                        if response.status_code in _REDIRECT_STATUS:
                            await response.aclose()
                            location = response.headers.get("location")
                            if not location:
                                logger.warning(
                                    "download_img redirect missing Location header: status=%s redirect_hops=%s",
                                    response.status_code,
                                    redirect_hops,
                                )
                                return ("fail", None)
                            return ("redirect", urljoin(current_url, location))
                        if response.status_code != 200:
                            logger.warning(
                                "download_img non-200 response: status=%s redirect_hops=%s",
                                response.status_code,
                                redirect_hops,
                            )
                            return ("fail", None)
                        body = bytearray()
                        async for chunk in response.aiter_bytes():
                            if len(body) + len(chunk) > _OAUTH_AVATAR_MAX_BYTES:
                                logger.warning(
                                    # codeql[py/clear-text-logging-sensitive-data]
                                    # False positive: current_url was dropped
                                    # from the format args in this branch to
                                    # avoid leaking OAuth tokens embedded in
                                    # the URL query string. Only the static
                                    # threshold value is logged.
                                    "download_img response exceeded max size: max_bytes=%s",
                                    _OAUTH_AVATAR_MAX_BYTES,
                                )
                                await response.aclose()
                                return ("fail", None)
                            body.extend(chunk)
                        content_type = response.headers.get("Content-Type", "image/jpeg")
                        data_uri = "data:" + content_type + ";base64," + base64.b64encode(bytes(body)).decode("utf-8")
                        return ("data", data_uri)

        try:
            kind, payload = await asyncio.wait_for(_stream_one_get(), timeout=request_timeout)
        except asyncio.TimeoutError:
            logger.warning(
                "download_img total wall-clock timeout: redirect_hops=%s timeout=%s",
                redirect_hops,
                request_timeout,
            )
            return ""
        except Exception as exc:
            logger.warning(
                "download_img request failed: redirect_hops=%s err=%s",
                redirect_hops,
                exc,
            )
            return ""

        if kind == "redirect":
            current_url = str(payload)
            redirect_hops += 1
            continue
        if kind == "fail":
            return ""
        return str(payload)

    # codeql[py/clear-text-logging-sensitive-data]
    # False positive: current_url was already dropped from the format
    # args in this branch to avoid leaking OAuth tokens. Only the
    # hop count and configured max are logged.
    logger.warning(
        "download_img redirect hop limit exceeded: redirect_hops=%s max_redirects=%s",
        redirect_hops,
        _OAUTH_AVATAR_MAX_REDIRECTS,
    )
    return ""


def hash_str2int(line: str, mod: int = 10**8) -> int:
    return int(hashlib.sha1(line.encode("utf-8")).hexdigest(), 16) % mod


def convert_bytes(size_in_bytes: int) -> str:
    """
    Format size in bytes.
    """
    if size_in_bytes == 0:
        return "0 B"

    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    i = 0
    size = float(size_in_bytes)

    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1

    if i == 0 or size >= 100:
        return f"{size:.0f} {units[i]}"
    elif size >= 10:
        return f"{size:.1f} {units[i]}"
    else:
        return f"{size:.2f} {units[i]}"


def once(func):
    """
    A thread-safe decorator that ensures the decorated function runs exactly once,
    caching and returning its result for all subsequent calls. This prevents
    race conditions in multi-thread environments by using a lock to protect
    the execution state.

    Args:
        func (callable): The function to be executed only once.

    Returns:
        callable: A wrapper function that executes `func` on the first call
                  and returns the cached result thereafter.

    Example:
        @once
        def compute_expensive_value():
            print("Computing...")
            return 42

        # First call: executes and prints
        # Subsequent calls: return 42 without executing
    """
    executed = False
    result = None
    lock = threading.Lock()

    def wrapper(*args, **kwargs):
        nonlocal executed, result
        with lock:
            if not executed:
                result = func(*args, **kwargs)
                executed = True
        return result

    return wrapper


@once
def pip_install_torch():
    device = os.getenv("DEVICE", "cpu")
    if device == "cpu":
        return
    logging.info("Installing pytorch")
    pkg_names = ["torch>=2.5.0,<3.0.0"]
    subprocess.check_call([sys.executable, "-m", "pip", "install", *pkg_names])


async def thread_pool_exec(func, *args, **kwargs):
    # loop.run_in_executor() submits the callable without propagating the caller's
    # contextvars (unlike asyncio.to_thread, which copies the context). Copy the
    # current context and run the callable inside it so ContextVars set by the
    # caller (e.g. tracing / per-request state) are visible in the worker thread.
    #
    # Use a short-lived executor per call instead of a shared singleton. Python
    # 3.13's executor reuse can deadlock in this environment when the same helper
    # is awaited repeatedly inside one event loop.
    #
    # RC-244 (invariant 259): on cancel, wait for the worker *on the loop* before
    # leaving the ``with`` block. Leaving it with the worker still running calls
    # ``shutdown(wait=True)``, which joins the thread on the event loop's thread and
    # freezes every other task until the worker ends. The cancelled caller is still
    # released only after its worker ends, so its own cleanup (DNS pins, locks,
    # slots, open files) never runs under a live worker; the CancelledError is then
    # re-raised. Callers that must be released at once use
    # ``thread_pool_exec_long_time``.
    loop = asyncio.get_running_loop()
    ctx = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=1) as executor:
        if kwargs:
            work_item = executor.submit(ctx.run, functools.partial(func, *args, **kwargs))
        else:
            work_item = executor.submit(ctx.run, func, *args)
        future = asyncio.wrap_future(work_item, loop=loop)
        try:
            await asyncio.wait((future,))
        except asyncio.CancelledError:
            work_item.cancel()  # an item that has not started never runs
            await _drain_cancelled_worker(future, func)
            raise
        return future.result()


async def _drain_cancelled_worker(future, func):
    """Wait for a cancelled ``thread_pool_exec`` worker without blocking the loop.

    ``asyncio.wait`` neither cancels ``future`` nor raises its exception, so a
    further cancel cannot end the wait early and a late worker exception cannot
    replace the caller's CancelledError. A late exception is logged instead.
    """
    while not future.done():
        try:
            await asyncio.wait((future,))
        except asyncio.CancelledError:
            continue
    if not future.cancelled() and future.exception() is not None:
        # ``func`` is formatted lazily by logging, which handles a failing repr
        # itself, so it cannot replace the caller's CancelledError (code review F1).
        logger.warning("thread_pool_exec: %r raised after its caller was cancelled", func, exc_info=future.exception())


async def cancel_and_wait(task):
    """Cancel ``task``, wait for it to settle, and keep a cancel aimed at the caller.

    For a cleanup path that cancels a child task and waits for it. A child inside
    ``thread_pool_exec`` settles only when its worker ends (RC-244), so a cancel
    aimed at the caller can arrive during the wait. The wait uses
    ``asyncio.wait``, which does not pass the caller's cancel on to the child, and
    the caller's cancel is re-raised whatever the child's outcome; a child
    exception that coincides with it is logged. Without a caller cancel the child's
    result is returned, its exception propagates, and its own cancel is absorbed
    (``None``). A CancelledError the caller was already unwinding when it called
    this is not raised again here; it propagates when the caller's handler ends.
    """
    # A cancel aimed at the caller while it waits always surfaces as a
    # CancelledError at ``asyncio.wait`` (3.13; both reviewers' race probes), so
    # catching it there is the whole detection.
    caller_cancel = None
    if not task.done():
        task.cancel()
    while not task.done():
        try:
            await asyncio.wait((task,))
        except asyncio.CancelledError as exc:
            caller_cancel = exc
    if task.cancelled():
        if caller_cancel is not None:
            raise caller_cancel
        return None
    exc = task.exception()
    if caller_cancel is not None:
        if exc is not None:
            logger.warning("cancel_and_wait: %r raised while its caller was cancelled", task, exc_info=exc)
        raise caller_cancel
    if exc is not None:
        raise exc
    return task.result()


class _SettleWaiter(asyncio.Future):
    """The future ``gather_settled`` waits on.

    ``Task.cancel()`` on the waiting caller calls ``cancel()`` here, which cancels
    the children synchronously, before any of them runs again.
    """

    def __init__(self, children, *, loop):
        super().__init__(loop=loop)
        self._children = children
        self._children_cancelled = False

    def cancel_children(self) -> None:
        if not self._children_cancelled:
            self._children_cancelled = True
            for child in self._children:
                child.cancel()  # a no-op for a child that has ended

    def cancel(self, msg=None):
        if self.done():
            return False
        self.cancel_children()
        return super().cancel(msg=msg)


async def gather_settled(*coros_or_futures, cancel_on_error: bool = True):
    """``asyncio.gather`` for a parent that holds something its children use (RC-259).

    A default ``asyncio.gather`` lets its parent resume while children still run:
    when a child raises (the siblings go on detached), and when the parent is
    cancelled (it resumes at the first settled child, while siblings may still be
    inside ``thread_pool_exec`` workers). A parent that then releases a lock, a
    request file or a session does so under live children.

    This helper returns to its caller only after every child has ended:

    - all succeed: the results, in argument order;
    - a child fails (raises, or is cancelled on its own): the siblings are
      cancelled (with ``cancel_on_error=False`` they run to their end instead),
      all are awaited, then the first failure in time is re-raised;
    - the caller is cancelled: every child is cancelled once and awaited, then
      the caller's CancelledError is raised. It wins over a child failure, which
      is logged.

    The helper waits on its own future instead of ``asyncio.gather``. A cancel of
    the caller cancels the children in the same call (no child that was about to
    start gets a turn first), and the helper cancels each child at most once.
    """
    tasks = []
    by_arg = {}
    try:
        for item in coros_or_futures:
            if item not in by_arg:  # as asyncio.gather: the same awaitable twice is one child
                by_arg[item] = asyncio.ensure_future(item)
            tasks.append(by_arg[item])
    except BaseException:
        for task in by_arg.values():
            task.cancel()
        raise
    children = list(by_arg.values())
    if not children:
        return []

    waiter = _SettleWaiter(children, loop=asyncio.get_running_loop())
    state = {"remaining": len(children), "failed": None}

    def _on_done(task):
        state["remaining"] -= 1
        # exception() is read for every child, so a later failure is marked retrieved
        task_failed = task.cancelled() or task.exception() is not None
        if task_failed and state["failed"] is None:
            state["failed"] = task
            if cancel_on_error:
                waiter.cancel_children()
        release = state["remaining"] == 0 or (state["failed"] is not None and cancel_on_error)
        if release and not waiter.done():
            waiter.set_result(None)

    for task in children:
        task.add_done_callback(_on_done)

    caller_cancel = None
    try:
        await waiter
    except asyncio.CancelledError as exc:
        caller_cancel = exc
    failed = state["failed"]
    if caller_cancel is None and failed is None:
        return [task.result() for task in tasks]

    if caller_cancel is not None or cancel_on_error:
        waiter.cancel_children()
    while True:
        pending = [task for task in children if not task.done()]
        if not pending:
            break
        try:
            await asyncio.wait(pending)
        except asyncio.CancelledError as exc:
            if caller_cancel is None:
                caller_cancel = exc
            waiter.cancel_children()
    failed = state["failed"]
    if caller_cancel is not None:
        # Read the children themselves: a child that just ended may not have run its done-callback yet.
        child_error = next((task.exception() for task in children if not task.cancelled() and task.exception() is not None), None)
        if child_error is not None:
            logger.warning("gather_settled: a child raised while its caller was cancelled", exc_info=child_error)
        raise caller_cancel
    if failed.cancelled():
        failed.result()  # raises the child's own CancelledError
    raise failed.exception()


async def thread_pool_exec_long_time(func, *args, **kwargs):
    """Run long blocking work in a shared bounded executor.

    Use this for synchronous work that can outlive the HTTP request, such as
    large document or dataset cleanup. Do not use ``thread_pool_exec`` for
    those paths: a cancelled ``thread_pool_exec`` holds its task until the
    worker ends (RC-244; it no longer blocks the event loop meanwhile). If the
    client disconnects or the HTTP request times out while the worker is still
    running, the request task stays alive until the long worker finishes.

    This helper uses a process-level executor instead, so a cancelled await
    returns at once and releases the request task. The running sync callable is
    still not force-cancelled by Python; it continues in the long-task pool. The
    important behavior is that the Quart event loop/request task can be released
    and continue serving other API calls. The pool is bounded by
    ``LONG_TIME_THREAD_POOL_WORKERS`` (default 1), so multiple expensive jobs
    queue instead of spawning unbounded cleanup threads or competing with the
    event loop's default executor.

    ContextVars are copied into the worker thread, matching ``thread_pool_exec``.
    """
    loop = asyncio.get_running_loop()
    ctx = contextvars.copy_context()
    if kwargs:
        inner = functools.partial(func, *args, **kwargs)
        return await loop.run_in_executor(_LONG_TIME_THREAD_POOL_EXECUTOR, ctx.run, inner)
    return await loop.run_in_executor(_LONG_TIME_THREAD_POOL_EXECUTOR, ctx.run, func, *args)


class _CanonKey:
    """Wraps a canonicalized structure so it can never collide with an
    unrelated plain hashable value (e.g. a string equal to another value's
    repr())."""

    __slots__ = ("_key",)

    def __init__(self, key):
        self._key = key

    def __eq__(self, other):
        return isinstance(other, _CanonKey) and self._key == other._key

    def __hash__(self):
        return hash(self._key)


def _canonicalize(value):
    """Recursively convert JSON-like unhashable values (dict/list/set) into an
    equality-preserving hashable form: dict equality ignores key order, list
    equality doesn't. Distinct types that are never equal to each other in
    Python (list vs. tuple) get distinct tags; types that compare equal by
    value (set vs. frozenset) share one."""
    if isinstance(value, dict):
        return ("__dict__", frozenset((k, _canonicalize(v)) for k, v in value.items()))
    if isinstance(value, list):
        return ("__list__", tuple(_canonicalize(v) for v in value))
    if isinstance(value, tuple):
        return ("__tuple__", tuple(_canonicalize(v) for v in value))
    if isinstance(value, (set, frozenset)):
        return ("__set__", frozenset(_canonicalize(v) for v in value))
    try:
        hash(value)
        return value
    except TypeError:
        return ("__repr__", repr(value))


def hashable_key(value):
    """Return a value usable as a set/dict key, falling back to a recursive
    canonicalization for unhashable (malformed) values instead of raising
    TypeError.

    Already-hashable values are returned as-is, so canonicalization only ever
    applies inside an unhashable value. A top-level ``frozenset`` therefore
    keeps its own key rather than sharing one with an equal ``set``; provenance
    values (ids, descriptions) are never sets, so this costs nothing on the hot
    path."""
    try:
        hash(value)
        return value
    except TypeError:
        return _CanonKey(_canonicalize(value))
