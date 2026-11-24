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
import contextvars
import hashlib
import sys
import threading
import types
import uuid
from contextlib import contextmanager
from unittest.mock import patch

import pytest

from common import misc_utils, ssrf_guard
from common.misc_utils import cancel_and_wait, convert_bytes, download_img, get_uuid, hash_str2int, once, thread_pool_exec


class _Hdr:
    def __init__(self, mapping: dict[str, str]):
        self._m = {k.lower(): v for k, v in mapping.items()}

    def get(self, key: str, default=None):
        return self._m.get(key.lower(), default)


class _MockStreamResp:
    def __init__(self, status_code: int, *, location: str | None = None, body: bytes = b""):
        self.status_code = status_code
        hdrs: dict[str, str] = {}
        if location is not None:
            hdrs["Location"] = location
        if body:
            hdrs.setdefault("Content-Type", "image/jpeg")
        self.headers = _Hdr(hdrs)
        self._body = body

    async def aclose(self):
        return None

    async def aiter_bytes(self):
        if self._body:
            yield self._body


class _FakeStreamCtx:
    def __init__(self, resp: _MockStreamResp):
        self._resp = resp

    async def __aenter__(self):
        return self._resp

    async def __aexit__(self, exc_type, exc, tb):
        return None


class _FakeAsyncClient:
    def __init__(self, responses: list[_MockStreamResp]):
        self._responses = responses

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    def stream(self, method, url, headers=None):
        if not self._responses:
            return _FakeStreamCtx(_MockStreamResp(404))
        return _FakeStreamCtx(self._responses.pop(0))


@contextmanager
def _fake_httpx_sys_modules(client):
    """Minimal ``httpx`` stub so ``download_img`` can be exercised without real httpx."""
    saved = sys.modules.get("httpx")
    fake = types.ModuleType("httpx")

    class _Timeout:
        def __init__(self, *_a, **_kw):
            pass

    fake.Timeout = _Timeout

    def _AsyncClient(*_a, **_kw):
        return client

    fake.AsyncClient = _AsyncClient
    sys.modules["httpx"] = fake
    try:
        yield
    finally:
        if saved is not None:
            sys.modules["httpx"] = saved
        else:
            sys.modules.pop("httpx", None)


@pytest.mark.p1
class TestThreadPoolExec:
    """Test cases for thread_pool_exec — verifies ContextVar propagation into the worker thread."""

    def test_contextvar_propagated_to_thread(self):
        """ContextVar set in async caller must be visible inside the thread."""
        _var: contextvars.ContextVar[str] = contextvars.ContextVar("_var")

        def read_var():
            return _var.get(None)

        async def run():
            _var.set("hello")
            return await thread_pool_exec(read_var)

        result = asyncio.run(run())
        assert result == "hello"

    def test_contextvar_propagated_with_kwargs(self):
        """ContextVar propagation also works when kwargs are passed (functools.partial path)."""
        _var: contextvars.ContextVar[int] = contextvars.ContextVar("_var_kw")

        def read_var_and_add(increment):
            return (_var.get(0)) + increment

        async def run():
            _var.set(10)
            return await thread_pool_exec(read_var_and_add, increment=5)

        result = asyncio.run(run())
        assert result == 15

    def test_contextvar_isolation_between_calls(self):
        """Each thread_pool_exec call captures the context at submission time."""
        _var: contextvars.ContextVar[str] = contextvars.ContextVar("_var_iso")

        def read_var():
            return _var.get(None)

        async def run():
            _var.set("first")
            r1 = await thread_pool_exec(read_var)
            _var.set("second")
            r2 = await thread_pool_exec(read_var)
            return r1, r2

        r1, r2 = asyncio.run(run())
        assert r1 == "first"
        assert r2 == "second"

    def test_unset_contextvar_returns_default(self):
        """A ContextVar that was never set in caller returns its default inside the thread."""
        _var: contextvars.ContextVar[str] = contextvars.ContextVar("_var_unset", default="default")

        def read_var():
            return _var.get()

        result = asyncio.run(thread_pool_exec(read_var))
        assert result == "default"

    def test_worker_exception_propagates_with_its_type(self):
        """RC-244 P6: the normal path still returns the worker's exception unchanged."""

        def boom():
            raise KeyError("worker")

        with pytest.raises(KeyError, match="worker"):
            asyncio.run(thread_pool_exec(boom))


# RC-244 (invariant 259): a cancelled thread_pool_exec waits for its worker without blocking the event loop.
# Every worker gate is a threading.Event with a bounded wait, and the worker records whether a sibling coroutine
# released it (True) or the bound ran out (False). On the pre-RC-244 code the cancel joins the worker on the loop
# thread, so no sibling can run and every gate times out. Every async wait in these pins is bounded as well.
_GATE_S = 5.0
_ASYNC_BOUND_S = 10.0


class _BlockedWorker:
    def __init__(self, raise_after: BaseException | None = None):
        self.started = threading.Event()
        self.gate = threading.Event()
        self.released_by_sibling = None
        self.finished = threading.Event()
        self._raise_after = raise_after

    def __call__(self):
        self.started.set()
        self.released_by_sibling = self.gate.wait(_GATE_S)
        self.finished.set()
        if self._raise_after is not None:
            raise self._raise_after
        return "done"


async def _until(event: threading.Event, bound=_ASYNC_BOUND_S):
    assert await asyncio.to_thread(event.wait, bound), "the worker never signalled"


async def _turns(n=3):
    for _ in range(n):
        await asyncio.sleep(0)


def _run_bounded(scenario):
    async def bounded():
        loop_errors = []
        asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx.get("message")))
        async with asyncio.timeout(_ASYNC_BOUND_S * 2):
            result = await scenario()
        return result, loop_errors

    return asyncio.run(bounded())


class TestThreadPoolExecCancel:
    """RC-244 P1-P5b, P8: the cancel path of thread_pool_exec."""

    def test_cancel_keeps_the_loop_running_and_waits_for_the_worker(self):
        """P1: the cancelled await ends only after the worker, and a sibling ran meanwhile."""
        worker = _BlockedWorker()

        async def scenario():
            task = asyncio.create_task(thread_pool_exec(worker))
            await _until(worker.started)
            task.cancel()
            await _turns()
            assert not task.done(), "the cancelled await returned before its worker ended"
            worker.gate.set()  # only reachable if the loop is not frozen
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(_ASYNC_BOUND_S):
                    await task
            return worker.finished.is_set()

        finished, loop_errors = _run_bounded(scenario)
        assert finished
        assert worker.released_by_sibling is True
        assert loop_errors == []

    def test_caller_cleanup_runs_after_the_worker_ends(self):
        """P2: the caller's own finally still runs after its worker, as before RC-244."""
        worker = _BlockedWorker()
        seen = {}

        async def caller():
            try:
                await thread_pool_exec(worker)
            finally:
                seen["worker_finished_at_cleanup"] = worker.finished.is_set()

        async def scenario():
            task = asyncio.create_task(caller())
            await _until(worker.started)
            task.cancel()
            await _turns()
            worker.gate.set()
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(_ASYNC_BOUND_S):
                    await task

        _run_bounded(scenario)
        assert seen == {"worker_finished_at_cleanup": True}
        assert worker.released_by_sibling is True

    def test_second_cancel_during_the_drain_does_not_end_it(self):
        """P3: a second cancel is processed by the drain before the worker is released; the drain keeps waiting
        and the loop keeps running."""
        worker = _BlockedWorker()

        async def scenario():
            task = asyncio.create_task(thread_pool_exec(worker))
            await _until(worker.started)
            task.cancel()
            await _turns()  # the first cancel reached the drain
            task.cancel()
            await _turns()  # the drain processed the second cancel before the release below
            assert not task.done(), "a second cancel ended the drain before the worker"
            worker.gate.set()
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(_ASYNC_BOUND_S):
                    await task
            return worker.finished.is_set()

        finished, loop_errors = _run_bounded(scenario)
        assert finished
        assert worker.released_by_sibling is True
        assert loop_errors == []

    def test_worker_exception_after_cancel_is_logged_not_raised(self, caplog):
        """P4: the caller sees CancelledError; the late worker exception is logged once and never reaches the
        loop's 'exception was never retrieved' path."""
        worker = _BlockedWorker(raise_after=ValueError("late worker failure"))

        async def scenario():
            task = asyncio.create_task(thread_pool_exec(worker))
            await _until(worker.started)
            task.cancel()
            await _turns()
            worker.gate.set()
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(_ASYNC_BOUND_S):
                    await task
            del task
            import gc

            gc.collect()
            await _turns()

        with caplog.at_level("WARNING", logger="common.misc_utils"):
            _, loop_errors = _run_bounded(scenario)
        late = [r for r in caplog.records if r.levelname == "WARNING" and "_BlockedWorker" in r.getMessage()]
        assert len(late) == 1
        assert isinstance(late[0].exc_info[1], ValueError)
        assert worker.released_by_sibling is True
        assert loop_errors == []

    def test_timeout_raises_after_the_worker_ends(self):
        """P5: asyncio.timeout still converts the cancel to TimeoutError, after the worker, with no leftover
        cancellation on the task."""
        worker = _BlockedWorker()

        armed = {}

        async def releaser():
            await _until(worker.started)
            # Arm the timeout only once the worker runs, so it never cancels an unstarted item (code review F7).
            armed["cm"].reschedule(asyncio.get_running_loop().time() + 0.1)
            await asyncio.sleep(0.3)  # well after the 0.1 s timeout fired
            worker.gate.set()

        async def scenario():
            release = asyncio.create_task(releaser())
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(None) as armed["cm"]:
                    await thread_pool_exec(worker)
            finished = worker.finished.is_set()
            await release
            return finished, asyncio.current_task().cancelling()

        (finished, cancelling), loop_errors = _run_bounded(scenario)
        assert finished
        assert cancelling == 0
        assert worker.released_by_sibling is True
        assert loop_errors == []

    def test_timeout_then_external_cancel_raises_cancelled(self):
        """P5b: a timeout fires, then an external cancel arrives during the drain: CancelledError, after the worker."""
        worker = _BlockedWorker()
        seen = {}

        armed = {}

        async def caller():
            try:
                async with asyncio.timeout(None) as armed["cm"]:
                    await thread_pool_exec(worker)
            finally:
                seen["worker_finished_at_cleanup"] = worker.finished.is_set()

        async def scenario():
            task = asyncio.create_task(caller())
            await _until(worker.started)
            # Arm the timeout only once the worker runs (code review F7).
            armed["cm"].reschedule(asyncio.get_running_loop().time() + 0.05)
            await asyncio.sleep(0.2)  # the timeout fired and the drain is waiting
            assert not task.done()
            task.cancel()
            await _turns()
            worker.gate.set()
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(_ASYNC_BOUND_S):
                    await task

        _run_bounded(scenario)
        assert seen == {"worker_finished_at_cleanup": True}
        assert worker.released_by_sibling is True

    def test_a_cancelled_work_item_that_has_not_started_never_runs(self, monkeypatch):
        """P8: the cancel path cancels the queued work item, so it never runs once its worker frees up."""
        blocker_gate = threading.Event()
        blocker_started = threading.Event()
        calls = []

        class _BusyExecutor(misc_utils.ThreadPoolExecutor):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.submit(self._blocker)

            @staticmethod
            def _blocker():
                blocker_started.set()
                blocker_gate.wait(_GATE_S)

            def shutdown(self, *args, **kwargs):
                blocker_gate.set()
                return super().shutdown(*args, **kwargs)

        monkeypatch.setattr(misc_utils, "ThreadPoolExecutor", _BusyExecutor)

        async def scenario():
            task = asyncio.create_task(thread_pool_exec(lambda: calls.append("ran")))
            await _until(blocker_started)
            await _turns()
            task.cancel()
            done, _ = await asyncio.wait({task}, timeout=2.0)
            if not done:
                blocker_gate.set()  # free the worker so the queued item can show whether it was cancelled
            with pytest.raises(asyncio.CancelledError):
                async with asyncio.timeout(_ASYNC_BOUND_S):
                    await task
            return bool(done)

        ended_promptly, _ = _run_bounded(scenario)
        assert calls == []
        assert ended_promptly


class TestCancelAndWait:
    """RC-244 P7a: cancel a child and wait for it, without losing a cancel aimed at the caller."""

    @staticmethod
    def _absorbing_child(release: asyncio.Event, outcome, seen=None):
        async def child():
            try:
                await asyncio.sleep(_ASYNC_BOUND_S)
            except asyncio.CancelledError:
                # A child that absorbs every cancel until released, like a thread_pool_exec drain.
                while not release.is_set():
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        continue
                if seen is not None:
                    # The helper's own cancel only: the caller's cancel must not be passed on (code review F2).
                    seen["child_cancelling"] = asyncio.current_task().cancelling()
                if isinstance(outcome, BaseException):
                    raise outcome
                return outcome

        return child

    def _cancel_caller_during_wait(self, outcome):
        release = asyncio.Event()
        seen = {}

        child_seen = {}

        async def scenario():
            child = asyncio.create_task(self._absorbing_child(release, outcome, child_seen)())
            try:
                await _turns()

                async def caller():
                    try:
                        seen["returned"] = await cancel_and_wait(child)
                    except BaseException as exc:
                        seen["raised"] = type(exc)
                        raise

                task = asyncio.create_task(caller())
                await _turns()
                task.cancel()  # aimed at the caller while it waits for the child
                await _turns()
                held = not task.done()  # the caller stays until the child settles (code review F2)
            finally:
                release.set()  # never leave the absorbing child behind (code review F5)
            async with asyncio.timeout(_ASYNC_BOUND_S):
                await asyncio.wait({task})
            return task.cancelled() and held, child.done()

        (caller_cancelled, child_done), _ = _run_bounded(scenario)
        assert child_seen == {"child_cancelling": 1}
        return caller_cancelled, child_done, seen

    def test_caller_cancel_is_kept_when_the_child_ends_cancelled(self):
        caller_cancelled, child_done, seen = self._cancel_caller_during_wait(asyncio.CancelledError())
        assert caller_cancelled and child_done
        assert seen == {"raised": asyncio.CancelledError}

    def test_caller_cancel_is_kept_when_the_child_returns_normally(self):
        """Sol r2 C1: the child absorbs its cancel and returns; the caller's cancel must not be lost."""
        caller_cancelled, child_done, seen = self._cancel_caller_during_wait("normal")
        assert caller_cancelled and child_done
        assert seen == {"raised": asyncio.CancelledError}

    def test_caller_cancel_wins_over_a_child_exception_which_is_logged(self, caplog):
        """Sol r2 C1: the child raises another exception after absorbing its cancel; the caller's cancel wins."""
        with caplog.at_level("WARNING", logger="common.misc_utils"):
            caller_cancelled, child_done, seen = self._cancel_caller_during_wait(ValueError("child failure"))
        assert caller_cancelled and child_done
        assert seen == {"raised": asyncio.CancelledError}
        assert any(r.exc_info and isinstance(r.exc_info[1], ValueError) for r in caplog.records)

    def test_the_childs_own_cancel_is_not_raised(self):
        async def scenario():
            child = asyncio.create_task(asyncio.sleep(_ASYNC_BOUND_S))
            await _turns()
            return await cancel_and_wait(child), child.cancelled()

        (returned, child_cancelled), _ = _run_bounded(scenario)
        assert returned is None and child_cancelled

    def test_a_child_exception_propagates_without_a_caller_cancel(self):
        release = asyncio.Event()

        async def scenario():
            child = asyncio.create_task(self._absorbing_child(release, ValueError("child failure"))())
            await _turns()
            release.set()
            with pytest.raises(ValueError, match="child failure"):
                await cancel_and_wait(child)

        _run_bounded(scenario)

    def test_a_cancel_already_propagating_is_not_raised_again_by_the_helper(self):
        """A caller already unwinding a CancelledError (S2's finally) lets the pending cancel propagate itself."""
        release = asyncio.Event()
        seen = {}

        async def scenario():
            child = asyncio.create_task(self._absorbing_child(release, None)())

            async def caller():
                try:
                    await asyncio.sleep(_ASYNC_BOUND_S)
                finally:
                    seen["helper"] = await cancel_and_wait(child)

            task = asyncio.create_task(caller())
            await _turns()
            task.cancel()
            await _turns()
            release.set()
            async with asyncio.timeout(_ASYNC_BOUND_S):
                await asyncio.wait({task})
            return task.cancelled(), task.cancelling() if not task.done() else None

        (caller_cancelled, _), _ = _run_bounded(scenario)
        assert caller_cancelled
        assert seen == {"helper": None}


class TestGetUuid:
    """Test cases for get_uuid function"""

    def test_returns_string(self):
        """Test that function returns a string"""
        result = get_uuid()
        assert isinstance(result, str)

    def test_hex_format(self):
        """Test that returned string is in hex format"""
        result = get_uuid()
        # UUID hex should be 32 characters (without dashes)
        assert len(result) == 32
        # Should only contain hexadecimal characters
        assert all(c in "0123456789abcdef" for c in result)

    def test_no_dashes_in_result(self):
        """Test that result contains no dashes"""
        result = get_uuid()
        assert "-" not in result

    def test_unique_results(self):
        """Test that multiple calls return different UUIDs"""
        results = [get_uuid() for _ in range(10)]

        # All results should be unique
        assert len(results) == len(set(results))

        # All should be valid hex strings of correct length
        for result in results:
            assert len(result) == 32
            assert all(c in "0123456789abcdef" for c in result)

    def test_valid_uuid_structure(self):
        """Test that the hex string can be converted back to UUID"""
        result = get_uuid()

        # Should be able to create UUID from the hex string
        reconstructed_uuid = uuid.UUID(hex=result)
        assert isinstance(reconstructed_uuid, uuid.UUID)

        # The hex representation should match the original
        assert reconstructed_uuid.hex == result

    def test_uuid1_characteristics(self):
        """Generated identifiers are RFC 4122 UUIDv1 values."""
        result = get_uuid()
        uuid_obj = uuid.UUID(hex=result)
        assert uuid_obj.version == 1
        assert uuid_obj.variant == "specified in RFC 4122"

    def test_result_length_consistency(self):
        """Test that all generated UUIDs have consistent length"""
        for _ in range(100):
            result = get_uuid()
            assert len(result) == 32

    def test_hex_characters_only(self):
        """Test that only valid hex characters are used"""
        for _ in range(100):
            result = get_uuid()
            # Should only contain lowercase hexadecimal characters
            assert result == result.lower()
            assert all(c in "0123456789abcdef" for c in result)


class TestDownloadImg:
    """Test cases for download_img function"""

    def test_empty_url_returns_empty_string(self):
        """Test that empty URL returns empty string"""
        result = asyncio.run(download_img(""))
        assert result == ""

    def test_none_url_returns_empty_string(self):
        """Test that None URL returns empty string"""
        result = asyncio.run(download_img(None))
        assert result == ""

    def test_loopback_url_blocked(self):
        """OAuth avatar fetch must not call loopback (SSRF regression)."""
        result = asyncio.run(download_img("http://127.0.0.1/avatar.png"))
        assert result == ""

    def test_metadata_ip_blocked(self):
        """Link-local / cloud metadata ranges are non-global and must be rejected."""
        result = asyncio.run(download_img("http://169.254.169.254/latest/meta-data/"))
        assert result == ""

    def test_disallowed_scheme_blocked(self):
        result = asyncio.run(download_img("file:///etc/passwd"))
        assert result == ""

    def test_redirect_to_loopback_blocked(self):
        """Redirect from an allowed host to loopback must be rejected (SSRF)."""
        from urllib.parse import urlparse

        real_assert = ssrf_guard.assert_url_is_safe

        def selective_assert(url: str, **kwargs):
            host = urlparse(url).hostname or ""
            if host in ("127.0.0.1", "localhost", "169.254.169.254"):
                return real_assert(url, **kwargs)
            return ("public-avatar.test", "8.8.8.8")

        client = _FakeAsyncClient([_MockStreamResp(302, location="http://127.0.0.1/next")])

        with (
            patch.object(ssrf_guard, "assert_url_is_safe", side_effect=selective_assert),
            _fake_httpx_sys_modules(client),
        ):
            result = asyncio.run(download_img("http://public-avatar.test/start.png"))
        assert result == ""

    def test_redirect_too_many_hops_blocked(self):
        """Excessive redirect chains must return empty without hanging."""
        import common.misc_utils as misc_utils

        hops = [
            _MockStreamResp(302, location="http://h.example/1"),
            _MockStreamResp(302, location="http://h.example/2"),
            _MockStreamResp(302, location="http://h.example/3"),
        ]
        client = _FakeAsyncClient(hops)

        with (
            patch.object(misc_utils, "_OAUTH_AVATAR_MAX_REDIRECTS", 2),
            patch.object(ssrf_guard, "assert_url_is_safe", return_value=("h.example", "8.8.8.8")),
            _fake_httpx_sys_modules(client),
        ):
            result = asyncio.run(misc_utils.download_img("http://h.example/start"))
        assert result == ""


class TestHashStr2Int:
    """Test cases for hash_str2int function"""

    def test_basic_hashing(self):
        """Test basic string hashing functionality"""
        result = hash_str2int("hello")
        assert isinstance(result, int)
        assert 0 <= result < 10**8

    def test_default_mod_value(self):
        """Test that default mod value is 10^8"""
        result = hash_str2int("test")
        assert 0 <= result < 10**8

    def test_custom_mod_value(self):
        """Test with custom mod value"""
        result = hash_str2int("test", mod=1000)
        assert isinstance(result, int)
        assert 0 <= result < 1000

    def test_same_input_same_output(self):
        """Test that same input produces same output"""
        result1 = hash_str2int("consistent")
        result2 = hash_str2int("consistent")
        result3 = hash_str2int("consistent")

        assert result1 == result2 == result3

    def test_different_input_different_output(self):
        """Test that different inputs produce different outputs (usually)"""
        result1 = hash_str2int("hello")
        result2 = hash_str2int("world")
        result3 = hash_str2int("hello world")

        # While hash collisions are possible, they're very unlikely for these inputs
        results = [result1, result2, result3]
        assert len(set(results)) == len(results)

    def test_empty_string(self):
        """Test hashing empty string"""
        result = hash_str2int("")
        assert isinstance(result, int)
        assert 0 <= result < 10**8

    def test_unicode_string(self):
        """Test hashing unicode strings"""
        test_strings = ["中文", "🚀火箭", "café", "🎉", "Hello 世界"]

        for test_str in test_strings:
            result = hash_str2int(test_str)
            assert isinstance(result, int)
            assert 0 <= result < 10**8

    def test_special_characters(self):
        """Test hashing strings with special characters"""
        test_strings = ["hello@world.com", "test#123", "line\nwith\nnewlines", "tab\tcharacter", "space in string"]

        for test_str in test_strings:
            result = hash_str2int(test_str)
            assert isinstance(result, int)
            assert 0 <= result < 10**8

    def test_large_string(self):
        """Test hashing large string"""
        large_string = "x" * 10000
        result = hash_str2int(large_string)
        assert isinstance(result, int)
        assert 0 <= result < 10**8

    def test_mod_value_1(self):
        """Test with mod value 1 (should always return 0)"""
        result = hash_str2int("any string", mod=1)
        assert result == 0

    def test_mod_value_2(self):
        """Test with mod value 2 (should return 0 or 1)"""
        result = hash_str2int("test", mod=2)
        assert result in [0, 1]

    def test_very_large_mod(self):
        """Test with very large mod value"""
        result = hash_str2int("test", mod=10**12)
        assert isinstance(result, int)
        assert 0 <= result < 10**12

    def test_hash_algorithm_sha1(self):
        """Test that SHA1 algorithm is used"""
        test_string = "hello"
        expected_hash = hashlib.sha1(test_string.encode("utf-8")).hexdigest()
        expected_int = int(expected_hash, 16) % (10**8)

        result = hash_str2int(test_string)
        assert result == expected_int

    def test_utf8_encoding(self):
        """Test that UTF-8 encoding is used"""
        # This should work without encoding errors
        result = hash_str2int("café 🎉")
        assert isinstance(result, int)

    def test_range_with_different_mods(self):
        """Test that result is always in correct range for different mod values"""
        test_cases = [
            ("test1", 100),
            ("test2", 1000),
            ("test3", 10000),
            ("test4", 999999),
        ]

        for test_str, mod_val in test_cases:
            result = hash_str2int(test_str, mod=mod_val)
            assert 0 <= result < mod_val

    def test_hexdigest_conversion(self):
        """Test the hexdigest to integer conversion"""
        test_string = "hello"
        hash_obj = hashlib.sha1(test_string.encode("utf-8"))
        hex_digest = hash_obj.hexdigest()
        expected_int = int(hex_digest, 16) % (10**8)

        result = hash_str2int(test_string)
        assert result == expected_int

    def test_consistent_with_direct_calculation(self):
        """Test that function matches direct hashlib usage"""
        test_strings = ["a", "b", "abc", "hello world", "12345"]

        for test_str in test_strings:
            direct_result = int(hashlib.sha1(test_str.encode("utf-8")).hexdigest(), 16) % (10**8)
            function_result = hash_str2int(test_str)
            assert function_result == direct_result

    def test_numeric_strings(self):
        """Test hashing numeric strings"""
        test_strings = ["123", "0", "999999", "3.14159", "-42"]

        for test_str in test_strings:
            result = hash_str2int(test_str)
            assert isinstance(result, int)
            assert 0 <= result < 10**8

    def test_whitespace_strings(self):
        """Test hashing strings with various whitespace"""
        test_strings = ["  leading", "trailing  ", "  both  ", "\ttab", "new\nline", "\r\nwindows"]

        for test_str in test_strings:
            result = hash_str2int(test_str)
            assert isinstance(result, int)
            assert 0 <= result < 10**8


class TestConvertBytes:
    """Test suite for convert_bytes function"""

    def test_zero_bytes(self):
        """Test that 0 bytes returns '0 B'"""
        assert convert_bytes(0) == "0 B"

    def test_single_byte(self):
        """Test single byte values"""
        assert convert_bytes(1) == "1 B"
        assert convert_bytes(999) == "999 B"

    def test_kilobyte_range(self):
        """Test values in kilobyte range with different precisions"""
        # Exactly 1 KB
        assert convert_bytes(1024) == "1.00 KB"

        # Values that should show 1 decimal place (10-99.9 range)
        assert convert_bytes(15360) == "15.0 KB"  # 15 KB exactly
        assert convert_bytes(10752) == "10.5 KB"  # 10.5 KB

        # Values that should show 2 decimal places (1-9.99 range)
        assert convert_bytes(2048) == "2.00 KB"  # 2 KB exactly
        assert convert_bytes(3072) == "3.00 KB"  # 3 KB exactly
        assert convert_bytes(5120) == "5.00 KB"  # 5 KB exactly

    def test_megabyte_range(self):
        """Test values in megabyte range"""
        # Exactly 1 MB
        assert convert_bytes(1048576) == "1.00 MB"

        # Values with different precision requirements
        assert convert_bytes(15728640) == "15.0 MB"  # 15.0 MB
        assert convert_bytes(11010048) == "10.5 MB"  # 10.5 MB

    def test_gigabyte_range(self):
        """Test values in gigabyte range"""
        # Exactly 1 GB
        assert convert_bytes(1073741824) == "1.00 GB"

        # Large value that should show 0 decimal places
        assert convert_bytes(3221225472) == "3.00 GB"  # 3 GB exactly

    def test_terabyte_range(self):
        """Test values in terabyte range"""
        assert convert_bytes(1099511627776) == "1.00 TB"  # 1 TB

    def test_petabyte_range(self):
        """Test values in petabyte range"""
        assert convert_bytes(1125899906842624) == "1.00 PB"  # 1 PB

    def test_boundary_values(self):
        """Test values at unit boundaries"""
        # Just below 1 KB
        assert convert_bytes(1023) == "1023 B"

        # Just above 1 KB
        assert convert_bytes(1025) == "1.00 KB"

        # At 100 KB boundary (should switch to 0 decimal places)
        assert convert_bytes(102400) == "100 KB"
        assert convert_bytes(102300) == "99.9 KB"

    def test_precision_transitions(self):
        """Test the precision formatting transitions"""
        # Test transition from 2 decimal places to 1 decimal place
        assert convert_bytes(9216) == "9.00 KB"  # 9.00 KB (2 decimal places)
        assert convert_bytes(10240) == "10.0 KB"  # 10.0 KB (1 decimal place)

        # Test transition from 1 decimal place to 0 decimal places
        assert convert_bytes(102400) == "100 KB"  # 100 KB (0 decimal places)

    def test_large_values_no_overflow(self):
        """Test that very large values don't cause issues"""
        # Very large value that should use PB
        large_value = 10 * 1125899906842624  # 10 PB
        assert "PB" in convert_bytes(large_value)

        # Ensure we don't exceed available units
        huge_value = 100 * 1125899906842624  # 100 PB (still within PB range)
        assert "PB" in convert_bytes(huge_value)


@pytest.mark.p2
class TestOnce:
    """Test cases for the once() run-exactly-once decorator."""

    def test_runs_only_once_on_success(self):
        """A successful function body runs once; later calls return the cached result."""
        calls = {"n": 0}

        @once
        def init():
            calls["n"] += 1
            return calls["n"]

        assert init() == 1
        assert init() == 1  # cached, not re-executed
        assert calls["n"] == 1

    def test_exception_allows_retry(self):
        """A first-call exception must not permanently disable the function.

        Previously ``executed`` was set to True before the wrapped function ran,
        so a raising first call left the decorator stuck returning None forever.
        After a failure the body should run again on the next call.
        """
        calls = {"n": 0}

        @once
        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return "ok"

        with pytest.raises(RuntimeError):
            flaky()

        # The first call failed, so the second call must retry and succeed.
        assert flaky() == "ok"
        assert calls["n"] == 2

    def test_thread_safe_single_execution(self):
        """Concurrent callers must trigger exactly one successful execution."""
        calls = {"n": 0}
        counter_lock = threading.Lock()
        barrier = threading.Barrier(8)

        @once
        def init():
            with counter_lock:
                calls["n"] += 1
            return 42

        results = []
        results_lock = threading.Lock()

        def worker():
            barrier.wait()
            value = init()
            with results_lock:
                results.append(value)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert calls["n"] == 1
        assert results == [42] * 8
