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
import json
import logging
import os
import time
import uuid

import networkx as nx

from api.db.services.document_service import DocumentService
from common import settings
from common.connection_utils import timeout
from common.doc_store.doc_store_base import OrderByExpr
from common.exceptions import TaskCanceledException
from common.misc_utils import cancel_and_wait, thread_pool_exec
from rag.graphrag.cancel import has_canceled
from rag.graphrag.checkpoints import (
    COMMUNITY_CHECKPOINT,
    EXTRACTION_CHECKPOINT,
    RESOLUTION_CHECKPOINT,
    checkpoint_generation,
    cleanup_checkpoints,
    graphrag_write_lock_key,
    load_checkpoints,
    save_checkpoint,
    stable_checkpoint_key,
)
from rag.graphrag.config import LLM_BUNDLE_FALLBACK_CONTEXT, resolve_graphrag_limits
from rag.graphrag.entity_resolution import EntityResolution
from rag.graphrag.general.community_reports_extractor import CommunityReportsExtractor
from rag.graphrag.general.extractor import (
    ENTITY_EXTRACTION_MAX_COMPLETION_TOKENS,
    ENTITY_EXTRACTION_MAX_GLEANINGS,
    ENTITY_EXTRACTION_MAX_PROMPT_TOKENS,
    ENTITY_EXTRACTION_REQUEST_TIMEOUT_SECONDS,
    Extractor,
    GraphRAGContentSplitRequired,
    GraphRAGContentUnsplittable,
    GraphRAGExtractionError,
    GraphRAGProviderUnavailable,
    GraphRAGRateLimitUnavailable,
    GraphRAGRequestTimedOut,
    is_permanent_provider_error,
)
from rag.graphrag.general.graph_extractor import GraphExtractor as GeneralKGExt
from rag.graphrag.light.graph_extractor import GraphExtractor as LightKGExt
from rag.graphrag.ner.graph_extractor import GraphExtractor as NerKGExt
from rag.graphrag.phase_markers import (
    PHASE_COMMUNITY,
    PHASE_RESOLUTION,
    clear_phase_markers,
    has_phase_marker,
    set_phase_marker,
)
from rag.graphrag.progress import GraphRAGProgress
from rag.graphrag.utils import (
    GraphChange,
    chunk_id,
    does_graph_contains,
    drain_tracked_store_operations,
    get_graph,
    graph_merge,
    insert_chunks_bounded,
    persistent_store_exec,
    persistent_store_operation_tracking,
    set_graph,
    tidy_graph,
)
from rag.nlp import rag_tokenizer, search
from rag.prompts.generator import PROMPT_JINJA_ENV
from rag.prompts.template import load_prompt
from rag.utils.redis_conn import RedisDistributedLock

DEFAULT_GRAPHRAG_BATCH_CHUNK_TOKEN_SIZE = 4096
MIN_GRAPHRAG_BATCH_CHUNK_TOKEN_SIZE = 512
MAX_GRAPHRAG_BATCH_CHUNK_TOKEN_SIZE = 8196
DEFAULT_GRAPHRAG_RETRY_ATTEMPTS = 2
DEFAULT_GRAPHRAG_RETRY_BACKOFF_SECONDS = 2.0
DEFAULT_GRAPHRAG_RETRY_BACKOFF_MAX_SECONDS = 60.0
DEFAULT_GRAPHRAG_BUILD_SUBGRAPH_TIMEOUT_PER_CHUNK_SECONDS = 300
DEFAULT_GRAPHRAG_BUILD_SUBGRAPH_MIN_TIMEOUT_SECONDS = 600
DEFAULT_GRAPHRAG_MERGE_TIMEOUT_SECONDS = 180
DEFAULT_GRAPHRAG_RESOLUTION_TIMEOUT_SECONDS = 1800
DEFAULT_GRAPHRAG_COMMUNITY_TIMEOUT_SECONDS = 1800
DEFAULT_GRAPHRAG_LOCK_ACQUIRE_TIMEOUT_SECONDS = 600
DEFAULT_GRAPHRAG_PROVIDER_OUTAGE_TIMEOUT_SECONDS = 21600
GRAPHRAG_AVAILABILITY_PROBE_TEMPLATE = load_prompt("graphrag_availability_probe")
DEFAULT_GRAPHRAG_PROVIDER_PROBE_INITIAL_SECONDS = 30.0
DEFAULT_GRAPHRAG_PROVIDER_PROBE_MAX_SECONDS = 300.0
DEFAULT_GRAPHRAG_PROVIDER_PROBE_TIMEOUT_SECONDS = 30
DEFAULT_GRAPHRAG_MAX_CONCURRENT_REQUESTS = 4
DEFAULT_GRAPHRAG_IDLE_TIMEOUT_SECONDS = 900
DEFAULT_ENTITY_EXTRACT_PROMPT_PROFILE = "legacy"
DEFAULT_ENTITY_EXTRACT_PRE_ADMISSION_SPLIT_MODE = "off"
DEFAULT_ENTITY_EXTRACT_DENSE_SOURCE_TOKEN_BUDGET = 2048
DEFAULT_ENTITY_EXTRACT_DESCRIPTION_CONSOLIDATION_MODE = "llm"


def _bounded_int_config(config: dict, key: str, default: int, minimum: int, maximum: int) -> int:
    value = config.get(key, default)
    if value is None:
        return default
    try:
        value = int(value)
    except (TypeError, ValueError):
        logging.warning("Invalid GraphRAG config %s=%r, using default %s", key, value, default)
        return default
    if value < minimum or value > maximum:
        logging.warning("Invalid GraphRAG config %s=%r, using default %s", key, value, default)
        return default
    return value


def _nonnegative_int_config(config: dict, key: str, default: int) -> int:
    """Read an integer with no upper clamp; zero disables the associated limit."""
    value = config.get(key, default)
    if value is None:
        return default
    try:
        value = int(value)
    except (TypeError, ValueError):
        logging.warning("Invalid GraphRAG config %s=%r, using default %s", key, value, default)
        return default
    if value < 0:
        logging.warning("Invalid GraphRAG config %s=%r, using default %s", key, value, default)
        return default
    return value


def _positive_environment_limit(name: str, default: int) -> int:
    """Read a deployment ceiling defensively without assigning provider policy."""
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        logging.warning("Invalid deployment limit %s; using %s", name, default)
        return default
    return max(1, value)


def _request_concurrency_log_limit(request_concurrency: dict) -> str:
    """Keep per-executor-process shared admission visible instead of its cap."""
    if request_concurrency.get("mode") == "deployment":
        return "global"
    return str(request_concurrency["effective"])


def _bounded_float_config(config: dict, key: str, default: float, minimum: float, maximum: float) -> float:
    value = config.get(key, default)
    if value is None:
        return default
    try:
        value = float(value)
    except (TypeError, ValueError):
        logging.warning("Invalid GraphRAG config %s=%r, using default %s", key, value, default)
        return default
    if value < minimum or value > maximum:
        logging.warning("Invalid GraphRAG config %s=%r, using default %s", key, value, default)
        return default
    return value


def _batch_chunk_token_size_config(config: dict, key: str, default: int) -> int:
    return _bounded_int_config(config, key, default, MIN_GRAPHRAG_BATCH_CHUNK_TOKEN_SIZE, MAX_GRAPHRAG_BATCH_CHUNK_TOKEN_SIZE)


def _bool_config(config: dict, key: str, default: bool) -> bool:
    value = config.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    logging.warning("Invalid GraphRAG config %s=%r, using default %s", key, value, default)
    return default


def _string_config(config: dict, key: str, default: str, *, max_chars: int = 4096) -> str:
    value = config.get(key, default)
    if value is None:
        return default
    if not isinstance(value, str):
        logging.warning("Invalid GraphRAG config %s=%r, using default %r", key, value, default)
        return default
    value = value.strip()
    if len(value) > max_chars:
        logging.warning("GraphRAG config %s exceeds %s characters, using default", key, max_chars)
        return default
    return value


def _choice_config(config: dict, key: str, default: str, choices: set[str]) -> str:
    value = config.get(key, default)
    if isinstance(value, str) and value in choices:
        return value
    logging.warning("Invalid GraphRAG config %s=%r, using default %r", key, value, default)
    return default


def _extraction_checkpoint_fingerprint(
    extractor,
    llm_bdl,
    language,
    entity_types,
    symbol_domains,
    max_gleanings,
    max_completion_tokens,
    max_prompt_tokens,
    system_prompt_prefix,
    context_window_tokens,
    prompt_profile: str = DEFAULT_ENTITY_EXTRACT_PROMPT_PROFILE,
    pre_admission_split_mode: str = DEFAULT_ENTITY_EXTRACT_PRE_ADMISSION_SPLIT_MODE,
    dense_source_token_budget: int = DEFAULT_ENTITY_EXTRACT_DENSE_SOURCE_TOKEN_BUDGET,
    completion_mode: str = "legacy",
    prompt_mode: str = "legacy",
    resolved_completion_tokens: int | None = None,
    resolved_prompt_tokens: int | None = None,
) -> str:
    """Preserve legacy identity; explicit auto modes add resolved semantics."""
    identity = [
        "graphrag-extraction-v1",
        extractor.__module__,
        extractor.__name__,
        str(getattr(llm_bdl, "llm_name", getattr(llm_bdl, "model_name", "unknown"))),
        int(getattr(llm_bdl, "max_length", 0) or 0),
        language,
        sorted(entity_types),
        sorted(symbol_domains or []),
        max_gleanings,
        max_completion_tokens,
        max_prompt_tokens,
        system_prompt_prefix,
        context_window_tokens,
    ]
    semantic_suffix = []
    if prompt_profile != DEFAULT_ENTITY_EXTRACT_PROMPT_PROFILE:
        semantic_suffix.extend(["prompt-profile", prompt_profile])
    if pre_admission_split_mode == "dense":
        semantic_suffix.extend(["dense-pre-admission", dense_source_token_budget])
    if semantic_suffix:
        identity.extend(["graphrag-extraction-semantics-v1", *semantic_suffix])
    if completion_mode == "auto" or prompt_mode == "auto":
        # Do not alter the serialization path above: the legacy/manual key is
        # an established checkpoint contract, including its context inputs.
        # Auto semantics instead identify the selected modes and the resolved
        # values that can change when the served model context changes.
        identity.extend(
            [
                "graphrag-extraction-auto-tokens-v1",
                str(completion_mode),
                int(resolved_completion_tokens or max_completion_tokens),
                str(prompt_mode),
                int(resolved_prompt_tokens or max_prompt_tokens),
            ]
        )
    return stable_checkpoint_key(*identity)


def _lock_acquire_timeout_config(config: dict) -> int:
    value = _bounded_int_config(config, "lock_acquire_timeout_seconds", DEFAULT_GRAPHRAG_LOCK_ACQUIRE_TIMEOUT_SECONDS, 0, 86400)
    if value == 0:
        return DEFAULT_GRAPHRAG_LOCK_ACQUIRE_TIMEOUT_SECONDS
    return value


def _select_extractor_type(graphrag_config: dict):
    return graphrag_config.get("method", "light")


def _select_extractor(graphrag_config: dict):
    """Return the extractor class matching ``graphrag_config["method"]``.

    Supported values:
    - ``"general"``  – Microsoft GraphRAG LLM-based extractor (default in
      earlier versions).
    - ``"light"``   – LightRAG-style LLM-based extractor (the default when
      *method* is omitted or unrecognised).
    - ``"ner"``     – NER-based extractor using spaCy (no LLM
      needed for entity / relation extraction itself).
    """
    method = graphrag_config.get("method", "light")
    if method == "general":
        return GeneralKGExt
    if method == "ner":
        return NerKGExt
    return LightKGExt


def _has_cancel_and_exit(task_id: str, message: str, callback=None) -> None:
    # `has_canceled` here is rag.graphrag.cancel's durable-aware check: the
    # Redis marker (fast path, one-hour TTL) OR the task row's progress < 0
    # (the record that survives a multi-hour outage wait). Invariant #75.
    if not task_id or not has_canceled(task_id):
        return
    if callback:
        callback(msg=message)
    raise TaskCanceledException(f"Task {task_id} was cancelled")


class _ProviderRecoveryGate:
    """Pause one GraphRAG task while one caller probes an unavailable model."""

    def __init__(
        self,
        model_name: str,
        *,
        outage_timeout_seconds: float,
        probe_initial_seconds: float,
        probe_max_seconds: float,
        callback=None,
        task_id: str = "",
    ):
        self.model_name = model_name
        self.outage_timeout_seconds = max(0.1, float(outage_timeout_seconds))
        self.probe_initial_seconds = max(0.0, float(probe_initial_seconds))
        self.probe_max_seconds = max(self.probe_initial_seconds, float(probe_max_seconds))
        self.callback = callback
        self.task_id = task_id
        self._ready = asyncio.Event()
        self._ready.set()
        self._recovery_lock = asyncio.Lock()
        self._generation = 0
        self._terminal_error: GraphRAGExtractionError | None = None

    @staticmethod
    def _error_text(error: object) -> str:
        text = " ".join(str(error).split())
        return text[-2000:] if len(text) > 2000 else text

    async def _sleep_with_cancel_check(self, seconds: float) -> None:
        deadline = asyncio.get_running_loop().time() + max(0.0, seconds)
        while True:
            _has_cancel_and_exit(
                self.task_id,
                f"Task {self.task_id} cancelled while waiting for GraphRAG provider recovery.",
                self.callback,
            )
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return
            await asyncio.sleep(min(1.0, remaining))

    async def wait_until_ready(self) -> int:
        while not self._ready.is_set():
            _has_cancel_and_exit(
                self.task_id,
                f"Task {self.task_id} cancelled while GraphRAG provider is unavailable.",
                self.callback,
            )
            try:
                await asyncio.wait_for(self._ready.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
        if self._terminal_error is not None:
            raise self._terminal_error
        return self._generation

    async def recover(self, observed_generation: int, initial_error: GraphRAGProviderUnavailable, probe) -> None:
        if observed_generation != self._generation:
            return

        async with self._recovery_lock:
            if observed_generation != self._generation:
                return
            if self._terminal_error is not None:
                raise self._terminal_error

            self._ready.clear()
            started = asyncio.get_running_loop().time()
            last_error: object = initial_error
            probe_count = 0
            if self.callback:
                self.callback(
                    msg=(f"[GraphRAG] provider {self.model_name} unavailable; pausing unfinished documents for up to {self.outage_timeout_seconds:.0f}s. Cause: {self._error_text(initial_error)}")
                )

            try:
                while True:
                    elapsed = asyncio.get_running_loop().time() - started
                    remaining = self.outage_timeout_seconds - elapsed
                    if remaining <= 0:
                        terminal = GraphRAGProviderUnavailable(
                            f"provider {self.model_name} remained unavailable for {elapsed:.1f}s after {probe_count} probe(s); last cause: {self._error_text(last_error)}"
                        )
                        self._terminal_error = terminal
                        if self.callback:
                            self.callback(msg=f"[GraphRAG] provider recovery FAILED: {terminal}")
                        raise terminal

                    # The exponent is clamped: `float * 2**probe_count` raises
                    # OverflowError once the shift passes ~1023, which a long
                    # outage with short probe intervals reaches (6h at 1s is
                    # 21600 probes) — crashing the gate instead of reporting
                    # the outage. Past probe_max_seconds the growth is moot.
                    delay = min(
                        remaining,
                        self.probe_max_seconds,
                        self.probe_initial_seconds * (2 ** min(probe_count, 32)),
                    )
                    if self.callback:
                        self.callback(msg=(f"[GraphRAG] provider {self.model_name} probe {probe_count + 1} in {delay:.1f}s (outage {elapsed:.1f}s)"))
                    await self._sleep_with_cancel_check(delay)
                    probe_count += 1

                    try:
                        await probe()
                    except (TaskCanceledException, asyncio.CancelledError):
                        raise
                    except GraphRAGRateLimitUnavailable as admission_error:
                        # Redis admission is local capacity control, not model
                        # health.  Waiting through a provider outage here would
                        # only conceal a fail-closed RPM enforcement failure.
                        self._terminal_error = admission_error
                        if self.callback:
                            self.callback(msg=f"[GraphRAG] provider recovery FAILED: {admission_error}")
                        raise
                    except Exception as probe_error:
                        # A failing probe means the provider cannot serve a
                        # trivial request — that IS the outage, whatever the
                        # status says. Only a definite no (credentials, quota,
                        # missing model) can never be waited out.
                        if is_permanent_provider_error(probe_error):
                            terminal = GraphRAGExtractionError(f"provider {self.model_name} recovery probe returned a permanent error: {self._error_text(probe_error)}")
                            self._terminal_error = terminal
                            if self.callback:
                                self.callback(msg=f"[GraphRAG] provider recovery FAILED: {terminal}")
                            raise terminal from probe_error
                        last_error = probe_error
                        if self.callback:
                            self.callback(msg=(f"[GraphRAG] provider {self.model_name} still unavailable after probe {probe_count}: {self._error_text(probe_error)}"))
                        continue

                    self._generation += 1
                    elapsed = asyncio.get_running_loop().time() - started
                    if self.callback:
                        self.callback(msg=(f"[GraphRAG] provider {self.model_name} recovered after {elapsed:.1f}s and {probe_count} probe(s); resuming unfinished documents."))
                    return
            finally:
                self._ready.set()


async def _run_with_retry(
    label: str,
    coro_factory,
    *,
    attempts: int,
    timeout_seconds: int | float,
    backoff_seconds: float,
    backoff_max_seconds: float,
    callback=None,
    task_id: str = "",
):
    attempts = max(1, attempts)
    last_error = None
    for attempt in range(1, attempts + 1):
        _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before {label}.", callback)
        try:
            if timeout_seconds and timeout_seconds > 0:
                return await asyncio.wait_for(coro_factory(), timeout=timeout_seconds)
            return await coro_factory()
        except (TaskCanceledException, asyncio.CancelledError):
            raise
        except GraphRAGExtractionError:
            # The extractor already classifies bounded/provider failures and
            # performs safe source splitting where it can help. Re-running the
            # whole document would only repeat completed calls from scratch.
            raise
        except asyncio.TimeoutError as e:
            last_error = e
            error_msg = f"timeout after {timeout_seconds}s"
        except Exception as e:
            last_error = e
            error_msg = repr(e)

        if attempt >= attempts:
            if callback:
                callback(msg=f"[GraphRAG] {label} FAILED after {attempt}/{attempts} attempts: {error_msg}")
            raise last_error

        wait = min(backoff_max_seconds, backoff_seconds * (2 ** (attempt - 1)))
        if callback:
            callback(msg=f"[GraphRAG] {label} failed attempt {attempt}/{attempts}: {error_msg}; retrying in {wait:.1f}s")
        logging.warning("GraphRAG %s failed attempt %s/%s: %s", label, attempt, attempts, error_msg)
        # RC-259: the failed attempt can leave shielded store operations running under
        # the lease; the next attempt must not delete and rewrite rows under them.
        await drain_tracked_store_operations()
        if wait > 0:
            await asyncio.sleep(wait)


async def _run_with_idle_timeout(label: str, awaitable, *, idle_timeout_seconds: float, progress: GraphRAGProgress):
    """Bound lack of progress, never the total duration of useful work."""
    if idle_timeout_seconds <= 0:
        return await awaitable

    task = asyncio.ensure_future(awaitable)
    poll_seconds = max(0.1, min(5.0, idle_timeout_seconds / 10.0))
    try:
        while not task.done():
            idle_for = time.monotonic() - progress.last_activity_at
            remaining = idle_timeout_seconds - idle_for
            if remaining <= 0:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise GraphRAGExtractionError(f"{label} made no observable progress for {idle_for:.1f}s (idle watchdog={idle_timeout_seconds:.1f}s)")
            await asyncio.wait({task}, timeout=min(poll_seconds, remaining))
        return await task
    except BaseException:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        raise


async def _probe_says_provider_is_down(probe) -> bool:
    """Ask the provider whether IT is the problem, instead of guessing.

    Some providers report an outage with a status that reads as the caller's
    fault (DeepInfra answers "degraded function cannot be invoked" with HTTP
    400), and only their prose says otherwise. Rather than match that prose —
    a wordlist that goes stale the moment a gateway rewords, and never matches
    a provider that answers in another language — run the discriminating
    experiment: a trivial probe fails too when the model is genuinely down and
    succeeds when the failure belongs to our request.
    """
    try:
        await probe()
    except (TaskCanceledException, asyncio.CancelledError):
        raise
    except GraphRAGRateLimitUnavailable:
        # The probe itself uses the configured RPM admission.  Its local Redis
        # failure cannot establish that the provider is down.
        raise
    except Exception:
        return True
    return False


async def _run_through_provider_outages(coro_factory, *, gate, probe, max_outage_cycles: int):
    """Run one unit of work across provider outages, bounded by its own budget.

    A recovered provider proves the MODEL is reachable, not that this document
    can be extracted. Unbounded, a document that keeps failing with a
    transient-looking error spins forever — build fails, probe succeeds, build
    fails — and the task neither completes nor reports a failure.
    """
    max_outage_cycles = max(0, int(max_outage_cycles))
    for outage_cycle in range(max_outage_cycles + 1):
        generation = await gate.wait_until_ready()
        try:
            return await coro_factory()
        except (GraphRAGContentSplitRequired, GraphRAGContentUnsplittable):
            # Already classified as a bounded CONTENT failure by the extractor,
            # which has done what splitting can do. Not the provider's fault.
            raise
        except GraphRAGRateLimitUnavailable:
            # Distributed RPM admission is local infrastructure, never model
            # availability.  Do not wait or issue a provider health probe.
            raise
        except GraphRAGExtractionError as failure:
            outage = failure if isinstance(failure, GraphRAGProviderUnavailable) else None
            if outage is None:
                if not await _probe_says_provider_is_down(probe):
                    raise
                outage = GraphRAGProviderUnavailable(str(failure))
                outage.__cause__ = failure
            if outage_cycle >= max_outage_cycles:
                raise GraphRAGExtractionError(f"provider recovered but the work still failed after {outage_cycle + 1} outage cycle(s); last cause: {outage}") from outage
            await gate.recover(generation, outage, probe)


def _raise_for_failed_documents(failed_docs: list[tuple[str, str]], callback=None) -> None:
    if not failed_docs:
        return
    details = "; ".join(f"{doc_id}: {error}" for doc_id, error in failed_docs[:3])
    if len(failed_docs) > 3:
        details += f"; and {len(failed_docs) - 3} more"
    message = f"GraphRAG extraction failed for {len(failed_docs)} document(s): {details}"
    if callback:
        callback(msg=f"[GraphRAG] {message}")
    raise GraphRAGExtractionError(message)


async def _acquire_lock(lock: RedisDistributedLock, label: str, timeout_seconds: int, callback, task_id: str):
    if timeout_seconds <= 0:
        timeout_seconds = DEFAULT_GRAPHRAG_LOCK_ACQUIRE_TIMEOUT_SECONDS
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while True:
        _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before acquiring {label}.", callback)
        if await thread_pool_exec(lock.acquire):
            return

        remaining_seconds = deadline - asyncio.get_running_loop().time()
        if remaining_seconds <= 0:
            msg = f"[GraphRAG] failed to acquire {label} after {timeout_seconds}s"
            if callback:
                callback(msg=msg)
            raise asyncio.TimeoutError(msg)

        await asyncio.sleep(min(10, remaining_seconds))


async def _acquire_persistent_write_lock(lock: RedisDistributedLock, label: str, timeout_seconds: int, callback) -> None:
    """Acquire a document-store write lease without a synchronous DB cancel check."""
    if timeout_seconds <= 0:
        timeout_seconds = DEFAULT_GRAPHRAG_LOCK_ACQUIRE_TIMEOUT_SECONDS
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while True:
        if await thread_pool_exec(lock.acquire):
            return

        remaining_seconds = deadline - asyncio.get_running_loop().time()
        if remaining_seconds <= 0:
            message = f"[GraphRAG] failed to acquire {label} after {timeout_seconds}s"
            if callback:
                callback(msg=message)
            raise asyncio.TimeoutError(message)
        await asyncio.sleep(min(10, remaining_seconds))


async def _assert_captured_generation(
    tenant_id: str,
    kb_id: str,
    captured_generation: int,
    label: str,
    callback=None,
) -> None:
    """Fail closed when a rebuild advanced the generation before a write lease.

    Call this only while holding ``graphrag_write_lock_key(kb_id)``.  The
    thread-pool boundary keeps Redis I/O out of the event loop, and the shared
    lease makes a successful comparison authoritative through the following
    document-store write: a full wipe cannot advance generation until release.
    """
    try:
        active_generation = await thread_pool_exec(checkpoint_generation, tenant_id, kb_id)
    except Exception as exc:
        message = f"could not verify GraphRAG checkpoint generation before {label}; refusing persistent write"
        if callback:
            callback(msg=f"[GraphRAG] {message}")
        raise GraphRAGExtractionError(message) from exc
    if active_generation == captured_generation:
        return
    message = f"GraphRAG checkpoint generation changed from {captured_generation} to {active_generation} before {label}; stale task will not write"
    if callback:
        callback(msg=f"[GraphRAG] {message}")
    raise TaskCanceledException(message)


def _new_graphrag_write_lock(kb_id: str, owner_prefix: str, *, timeout: int) -> RedisDistributedLock:
    """Create a request-unique GraphRAG write-lock owner token.

    ``RedisDistributedLock.acquire`` clears an existing matching token before
    trying to acquire.  Keeping the diagnostic prefix while adding entropy
    prevents duplicate task delivery from clearing a live peer's lease.
    """
    return RedisDistributedLock(
        graphrag_write_lock_key(kb_id),
        lock_value=f"{owner_prefix}:{uuid.uuid4().hex}",
        timeout=timeout,
    )


class _RenewingLockLease:
    """Keep a token-owned Redis lease alive and fail closed if ownership is lost."""

    def __init__(self, lock: RedisDistributedLock, label: str, callback=None, renewal_interval_seconds: float | None = None):
        self._lock = lock
        self._label = label
        self._callback = callback
        self._interval = renewal_interval_seconds
        self._owner_task: asyncio.Task | None = None
        self._renewal_task: asyncio.Task | None = None
        self._lost_error: GraphRAGExtractionError | None = None
        # RC-263/RC-264: the lease cancels its own owner, so a CancelledError in the
        # owner is not proof of a caller cancel. The owner's cancel count at entry and
        # the lease's own request separate the two in ``__aexit__``.
        self._owner_cancelling_at_enter = 0
        self._owner_cancel_sent = False
        self._stop_signal: TaskCanceledException | None = None
        self._persistent_store_operations: set[asyncio.Task] = set()
        self._persistent_store_tracking = None

    async def __aenter__(self):
        self._owner_task = asyncio.current_task()
        self._owner_cancelling_at_enter = self._owner_task.cancelling()
        self._persistent_store_tracking = persistent_store_operation_tracking(self)
        self._persistent_store_tracking.__enter__()
        self._renewal_task = asyncio.create_task(self._renew_loop())
        return self

    async def track_persistent_store_operation(self, awaitable):
        """Keep a submitted store operation alive until this lease can drain it."""
        operation = asyncio.ensure_future(awaitable)
        self._persistent_store_operations.add(operation)
        operation.add_done_callback(self._persistent_store_operations.discard)
        return await asyncio.shield(operation)

    async def drain_persistent_store_operations(self) -> None:
        """Wait for the store operations submitted so far; a cancel seen meanwhile is raised afterwards (RC-259)."""
        if await self._drain_persistent_store_operations():
            raise asyncio.CancelledError

    async def _drain_persistent_store_operations(self) -> bool:
        """Drain executor writes despite repeated cancellation.

        Return whether cancellation arrived while draining so ``__aexit__``
        can propagate it after the fence is safe to release.
        """
        cancelled_while_draining = False
        while self._persistent_store_operations:
            drain = asyncio.gather(*tuple(self._persistent_store_operations), return_exceptions=True)
            while not drain.done():
                try:
                    await asyncio.shield(drain)
                except asyncio.CancelledError:
                    # Cancellation cannot stop executor work. Keep both the
                    # operation and lease renewal alive until the write ends.
                    cancelled_while_draining = True
        return cancelled_while_draining

    def _fail_closed(self, error: GraphRAGExtractionError) -> None:
        """Record the loss, cancel the owner, then report it.

        RC-264: the owner is cancelled before the progress callback runs, so a
        callback that raises cannot leave the owner writing without a renewed
        lease. The callback's ``TaskCanceledException`` (a user stop) is kept as
        the stop signal for ``__aexit__``; any other callback failure is logged.
        """
        self._lost_error = error
        if self._owner_task is not None and not self._owner_cancel_sent:
            self._owner_cancel_sent = self._owner_task.cancel()
        if self._callback:
            try:
                self._callback(msg=f"[GraphRAG] {error}")
            except TaskCanceledException as stop:
                self._stop_signal = stop
            except Exception:
                logging.exception("GraphRAG lease: the progress callback failed while reporting: %s", error)

    async def _renew_loop(self):
        interval = self._interval
        if interval is None:
            interval = max(0.05, min(30.0, float(self._lock.timeout) / 3.0))
        try:
            while True:
                await asyncio.sleep(interval)
                renewed = await thread_pool_exec(self._lock.renew)
                if renewed:
                    continue
                self._fail_closed(GraphRAGExtractionError(f"lost ownership of {self._label}; refusing to continue GraphRAG writes"))
                return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._fail_closed(GraphRAGExtractionError(f"could not renew {self._label}; refusing to continue GraphRAG writes: {exc!r}"))

    async def __aexit__(self, exc_type, exc, traceback):
        cancelled_while_draining = False
        try:
            # A task cancellation does not stop a document-store call that is
            # already running in the executor.  Keep renewing until those
            # operations finish; cancelling renewal first would let a long
            # drain outlive the lease and reopen the rebuild race.
            cancelled_while_draining = await self._drain_persistent_store_operations()
        finally:
            try:
                if self._renewal_task is not None:
                    # RC-244 (invariant 259): a renewal inside thread_pool_exec settles
                    # only when its renew call ends. A cancel aimed at the owner during
                    # that wait is kept and raised below, after the tracking reset.
                    try:
                        await cancel_and_wait(self._renewal_task)
                    except asyncio.CancelledError:
                        cancelled_while_draining = True
                    except Exception as renewal_exc:
                        # RC-264: a failed renewal task never replaces the owner's
                        # exception. Renewal stopped, so the lease is not proven.
                        logging.exception("GraphRAG lease: the renewal task for %s failed", self._label)
                        if self._lost_error is None:
                            self._lost_error = GraphRAGExtractionError(f"renewal of {self._label} failed; refusing to continue GraphRAG writes: {renewal_exc!r}")
            finally:
                # RC-264: the tracking reset runs whatever the renewal wait raised.
                if self._persistent_store_tracking is not None:
                    self._persistent_store_tracking.__exit__(exc_type, exc, traceback)
        unwinding_cancel = bool(exc_type and issubclass(exc_type, asyncio.CancelledError))
        if self._owner_cancel_sent:
            # Withdraw the lease's own cancel request: the count left is the callers'
            # alone, and an enclosing asyncio.timeout can still convert its own cancel.
            self._owner_cancel_sent = False
            self._owner_task.uncancel()
        if self._lost_error is not None:
            if self._owner_task.cancelling() > self._owner_cancelling_at_enter:
                # RC-263: a caller's cancel is pending as well; it propagates as
                # CancelledError (an enclosing timeout or gather must see it).
                logging.warning("GraphRAG lease: %s; a caller cancel takes precedence", self._lost_error)
                if unwinding_cancel:
                    return False
                raise asyncio.CancelledError() from self._lost_error
            if exc_type and issubclass(exc_type, TaskCanceledException):
                # The body is already unwinding a user stop: the task ends as
                # cancelled, not as failed.
                logging.warning("GraphRAG lease: %s; the task was stopped", self._lost_error)
                return False
            if self._stop_signal is not None:
                # The progress callback reported a user stop while the loss was
                # reported: the task ends as cancelled, not as failed.
                raise self._stop_signal from self._lost_error
            raise self._lost_error from exc
        if cancelled_while_draining and not unwinding_cancel:
            raise asyncio.CancelledError
        return False


async def _load_post_merge_phase_state(
    tenant_id: str,
    kb_id: str,
    with_resolution: bool,
    with_community: bool,
    checkpoint_generation_id: int = 0,
):
    """Read the graph and phase state atomically with respect to the KB lease."""
    final_graph = await get_graph(tenant_id, kb_id)
    resolution_pending = with_resolution and not has_phase_marker(
        kb_id,
        PHASE_RESOLUTION,
        generation=checkpoint_generation_id,
    )
    community_pending = with_community and not has_phase_marker(
        kb_id,
        PHASE_COMMUNITY,
        generation=checkpoint_generation_id,
    )
    if resolution_pending and with_community:
        # Resolution can change graph topology, so a previously generated
        # community set cannot remain authoritative after resolution reruns.
        community_pending = True
    resolution_anchors = set(final_graph.nodes()) if final_graph is not None and resolution_pending else set()
    return final_graph, resolution_pending, community_pending, resolution_anchors


async def load_subgraph_from_store(tenant_id: str, kb_id: str, doc_id: str):
    """Load a previously saved subgraph from the doc store.

    Filters directly by source_id (== doc_id) and knowledge_graph_kwd in the
    query so the doc store index does the heavy lifting.  Expects at most one
    matching chunk per doc_id (as written by generate_subgraph).
    Returns a networkx Graph on hit, or None on miss.
    """
    fields = ["content_with_weight", "source_id"]
    condition = {
        "knowledge_graph_kwd": ["subgraph"],
        "removed_kwd": "N",
        "source_id": [doc_id],
    }
    try:
        res = await thread_pool_exec(settings.docStoreConn.search, fields, [], condition, [], OrderByExpr(), 0, 1, search.index_name(tenant_id), [kb_id])
        field_map = settings.docStoreConn.get_fields(res, fields)
        for cid, row in field_map.items():
            content = row.get("content_with_weight", "")
            if not content:
                continue
            try:
                data = json.loads(content)
                sg = nx.node_link_graph(data, edges="edges")
                sg.graph["source_id"] = [doc_id]
                logging.info(
                    "Checkpoint hit: subgraph for doc %s (tenant=%s kb=%s) found at chunk %s",
                    doc_id,
                    tenant_id,
                    kb_id,
                    cid,
                )
                return sg
            except Exception:
                logging.exception("Failed to parse subgraph JSON for doc %s chunk %s", doc_id, cid)
    except Exception:
        logging.exception("Failed to load subgraph from store for doc %s", doc_id)
        return None
    logging.info(
        "Checkpoint miss: no subgraph for doc %s (tenant=%s kb=%s)",
        doc_id,
        tenant_id,
        kb_id,
    )
    return None


def _split_content_to_token_limit(content: str, max_tokens: int) -> list[str]:
    """Split a single oversized chunk into pieces each <= max_tokens tokens.

    Ingestion can keep a giant table as ONE chunk; GraphRAG builds one prompt
    per chunk, so such a chunk yields a prompt that overflows the model context
    and the whole chunk is dropped (all its entities lost). Splitting here caps
    source content at the batch budget. The extractor separately budgets the
    complete prompt plus growing gleaning history against the selected model.

    Snaps to newline boundaries (keeps table rows intact) using a chars-per-token
    estimate, then verifies each piece and shrinks it if the estimate under-counted.
    """
    from common.token_utils import num_tokens_from_string

    if max_tokens <= 0 or num_tokens_from_string(content) <= max_tokens:
        return [content]

    total_tokens = max(1, num_tokens_from_string(content))
    approx_chars_per_token = max(1.0, len(content) / total_tokens)
    char_budget = max(1, int(max_tokens * approx_chars_per_token * 0.85))

    pieces: list[str] = []
    i, n = 0, len(content)
    while i < n:
        end = min(n, i + char_budget)
        if end < n:
            nl = content.rfind("\n", i + 1, end)
            if nl > i:
                end = nl + 1
        piece = content[i:end]
        # Safety: if the estimate under-counted, shrink until it actually fits.
        while len(piece) > 1 and num_tokens_from_string(piece) > max_tokens:
            piece = piece[: max(1, int(len(piece) * 0.85))]
            end = i + len(piece)
        pieces.append(piece)
        i = end
    return pieces


async def run_graphrag_for_kb(
    row: dict,
    doc_ids: list[str],
    language: str,
    kb_parser_config: dict,
    chat_model,
    embedding_model,
    callback,
    *,
    with_resolution: bool = True,
    with_community: bool = True,
) -> dict:
    tenant_id, kb_id = row["tenant_id"], row["kb_id"]
    task_id = row["id"]
    # Generation zero uses the exact legacy checkpoint namespace. A full
    # graph wipe atomically advances this value; this worker then remains
    # confined to its captured namespace even if cancellation is late.
    checkpoint_generation_id = await thread_pool_exec(checkpoint_generation, tenant_id, kb_id)
    start = asyncio.get_running_loop().time()
    fields_for_chunks = ["content_with_weight", "doc_id"]
    graphrag_config = kb_parser_config.get("graphrag", {})
    batch_chunk_token_size = _batch_chunk_token_size_config(graphrag_config, "batch_chunk_token_size", DEFAULT_GRAPHRAG_BATCH_CHUNK_TOKEN_SIZE)
    entity_extract_max_gleanings = _bounded_int_config(
        graphrag_config,
        "entity_extract_max_gleanings",
        ENTITY_EXTRACTION_MAX_GLEANINGS,
        0,
        5,
    )
    effective_limits = resolve_graphrag_limits(
        graphrag_config,
        actual_model_context=getattr(chat_model, "max_length", LLM_BUNDLE_FALLBACK_CONTEXT),
        max_concurrent_chats=_positive_environment_limit("MAX_CONCURRENT_CHATS", 10),
        max_concurrent_process_and_extract_chunk=_positive_environment_limit("MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK", 10),
    )
    entity_extract_max_completion_tokens = effective_limits["completion_tokens"]["effective"]
    entity_extract_max_prompt_tokens = effective_limits["prompt_tokens"]["effective"]
    entity_extract_max_requests_per_minute = _nonnegative_int_config(
        graphrag_config,
        "entity_extract_max_requests_per_minute",
        0,
    )
    entity_extract_max_concurrent_requests = effective_limits["request_concurrency"]["effective"]
    request_concurrency_log_limit = _request_concurrency_log_limit(effective_limits["request_concurrency"])
    entity_extract_context_window_tokens = effective_limits["context"]["effective"]
    entity_extract_max_parallel_documents = effective_limits["parallel_documents"]["effective"]
    fingerprint_max_completion_tokens = effective_limits["completion_tokens"]["configured"]
    fingerprint_max_prompt_tokens = effective_limits["prompt_tokens"]["configured"]
    fingerprint_context_window_tokens = effective_limits["context"]["configured"]
    entity_extract_system_prompt_prefix = _string_config(
        graphrag_config,
        "entity_extract_system_prompt_prefix",
        "",
    )
    entity_extract_request_timeout_seconds = _bounded_int_config(
        graphrag_config,
        "entity_extract_request_timeout_seconds",
        ENTITY_EXTRACTION_REQUEST_TIMEOUT_SECONDS,
        30,
        3600,
    )
    entity_extract_stream = _bool_config(graphrag_config, "entity_extract_stream", False)
    entity_extract_prompt_profile = _choice_config(
        graphrag_config,
        "entity_extract_prompt_profile",
        DEFAULT_ENTITY_EXTRACT_PROMPT_PROFILE,
        {"legacy", "compact"},
    )
    entity_extract_pre_admission_split_mode = _choice_config(
        graphrag_config,
        "entity_extract_pre_admission_split_mode",
        DEFAULT_ENTITY_EXTRACT_PRE_ADMISSION_SPLIT_MODE,
        {"off", "dense"},
    )
    entity_extract_dense_source_token_budget = _bounded_int_config(
        graphrag_config,
        "entity_extract_dense_source_token_budget",
        DEFAULT_ENTITY_EXTRACT_DENSE_SOURCE_TOKEN_BUDGET,
        128,
        8196,
    )
    entity_extract_description_consolidation_mode = _choice_config(
        graphrag_config,
        "entity_extract_description_consolidation_mode",
        DEFAULT_ENTITY_EXTRACT_DESCRIPTION_CONSOLIDATION_MODE,
        {"llm", "deterministic"},
    )
    retry_attempts = _bounded_int_config(graphrag_config, "retry_attempts", DEFAULT_GRAPHRAG_RETRY_ATTEMPTS, 1, 10)
    retry_backoff_seconds = _bounded_float_config(graphrag_config, "retry_backoff_seconds", DEFAULT_GRAPHRAG_RETRY_BACKOFF_SECONDS, 0.0, 600.0)
    retry_backoff_max_seconds = _bounded_float_config(graphrag_config, "retry_backoff_max_seconds", DEFAULT_GRAPHRAG_RETRY_BACKOFF_MAX_SECONDS, 0.0, 3600.0)
    build_subgraph_retry_attempts = _bounded_int_config(graphrag_config, "build_subgraph_retry_attempts", retry_attempts, 1, 10)
    merge_retry_attempts = _bounded_int_config(graphrag_config, "merge_retry_attempts", retry_attempts, 1, 10)
    resolution_retry_attempts = _bounded_int_config(graphrag_config, "resolution_retry_attempts", retry_attempts, 1, 10)
    community_retry_attempts = _bounded_int_config(graphrag_config, "community_retry_attempts", retry_attempts, 1, 10)
    # Retained as accepted legacy configuration so old datasets continue to
    # validate. Extraction is no longer killed by a guessed total duration;
    # the request timeout plus the idle watchdog bound genuinely stuck work.
    _legacy_build_subgraph_timeout_per_chunk_seconds = _bounded_int_config(
        graphrag_config,
        "build_subgraph_timeout_per_chunk_seconds",
        DEFAULT_GRAPHRAG_BUILD_SUBGRAPH_TIMEOUT_PER_CHUNK_SECONDS,
        1,
        86400,
    )
    build_subgraph_min_timeout_seconds = _bounded_int_config(
        graphrag_config,
        "build_subgraph_min_timeout_seconds",
        DEFAULT_GRAPHRAG_BUILD_SUBGRAPH_MIN_TIMEOUT_SECONDS,
        1,
        86400,
    )
    build_subgraph_idle_timeout_seconds = _nonnegative_int_config(
        graphrag_config,
        "build_subgraph_idle_timeout_seconds",
        0,
    )
    if build_subgraph_idle_timeout_seconds == 0:
        build_subgraph_idle_timeout_seconds = max(
            DEFAULT_GRAPHRAG_IDLE_TIMEOUT_SECONDS,
            build_subgraph_min_timeout_seconds,
            entity_extract_request_timeout_seconds * 2 + 60,
        )
    merge_timeout_seconds = _bounded_int_config(graphrag_config, "merge_timeout_seconds", DEFAULT_GRAPHRAG_MERGE_TIMEOUT_SECONDS, 0, 86400)
    resolution_timeout_seconds = _bounded_int_config(graphrag_config, "resolution_timeout_seconds", DEFAULT_GRAPHRAG_RESOLUTION_TIMEOUT_SECONDS, 0, 86400)
    community_timeout_seconds = _bounded_int_config(graphrag_config, "community_timeout_seconds", DEFAULT_GRAPHRAG_COMMUNITY_TIMEOUT_SECONDS, 0, 86400)
    lock_acquire_timeout_seconds = _lock_acquire_timeout_config(graphrag_config)
    provider_outage_timeout_seconds = _bounded_int_config(
        graphrag_config,
        "provider_outage_timeout_seconds",
        DEFAULT_GRAPHRAG_PROVIDER_OUTAGE_TIMEOUT_SECONDS,
        60,
        86400,
    )
    provider_probe_initial_seconds = _bounded_float_config(
        graphrag_config,
        "provider_probe_initial_seconds",
        DEFAULT_GRAPHRAG_PROVIDER_PROBE_INITIAL_SECONDS,
        0.1,
        3600.0,
    )
    provider_probe_max_seconds = _bounded_float_config(
        graphrag_config,
        "provider_probe_max_seconds",
        DEFAULT_GRAPHRAG_PROVIDER_PROBE_MAX_SECONDS,
        provider_probe_initial_seconds,
        3600.0,
    )
    provider_probe_timeout_seconds = _bounded_int_config(
        graphrag_config,
        "provider_probe_timeout_seconds",
        DEFAULT_GRAPHRAG_PROVIDER_PROBE_TIMEOUT_SECONDS,
        5,
        300,
    )

    if not doc_ids:
        logging.info(f"Fetching all docs for {kb_id}")
        docs, _ = DocumentService.get_by_kb_id(
            kb_id=kb_id,
            page_number=0,
            items_per_page=0,
            orderby="create_time",
            desc=False,
            keywords="",
            run_status=[],
            types=[],
            suffix=[],
        )
        doc_ids = [doc["id"] for doc in docs]

    doc_ids = list(dict.fromkeys(doc_ids))
    if not doc_ids:
        callback(msg=f"[GraphRAG] dataset:{kb_id} has no processable doc_id.")
        return {"ok_docs": [], "failed_docs": [], "skipped_docs": [], "total_docs": 0, "total_chunks": 0, "seconds": 0.0}
    else:
        callback(msg=f"[GraphRAG] dataset:{kb_id} has {len(doc_ids)} documents to process.")

    def load_doc_chunks(doc_id: str) -> list[str]:
        from common.token_utils import num_tokens_from_string

        chunks = []
        current_chunk = ""

        raw_chunks = list(settings.retriever.chunk_list(doc_id, tenant_id, [kb_id], fields=fields_for_chunks, sort_by_position=True, retrieve_all=True))

        callback(msg=f"[GraphRAG] chunk_list returned {len(raw_chunks)} raw chunks for doc:{doc_id}")

        contents = [content for chunk in raw_chunks if (content := chunk.get("content_with_weight", ""))]
        # For NER-based extractionm, no need to batch extract entity and relation
        if _select_extractor_type(graphrag_config) == "ner":
            return contents

        for content in contents:
            # Split any single oversized raw chunk (e.g. a giant table kept as
            # one chunk by ingestion) so no piece exceeds the batch budget — an
            # unsplit giant chunk overflows the model context and gets dropped.
            for piece in _split_content_to_token_limit(content, batch_chunk_token_size):
                if num_tokens_from_string(current_chunk + piece) < batch_chunk_token_size:
                    current_chunk += piece
                else:
                    if current_chunk:
                        chunks.append(current_chunk)
                    current_chunk = piece

        if current_chunk:
            chunks.append(current_chunk)

        callback(msg=f"[GraphRAG] chunk_list combine {len(raw_chunks)} raw chunks to {len(chunks)} chunks for LLM extraction for doc:{doc_id}")
        return chunks

    total_chunks = 0
    # Dataset configuration owns the outer document fan-out; an omitted config
    # resolves to the historical four-document ceiling.
    semaphore = asyncio.Semaphore(entity_extract_max_parallel_documents)
    request_semaphore = asyncio.Semaphore(entity_extract_max_concurrent_requests) if effective_limits["request_concurrency"]["mode"] != "deployment" else None
    progress = GraphRAGProgress(callback, doc_ids)

    def activity_callback(*args, **kwargs):
        progress.touch()
        return callback(*args, **kwargs)

    provider_gate = _ProviderRecoveryGate(
        str(getattr(chat_model, "llm_name", getattr(chat_model, "model_name", "unknown"))),
        outage_timeout_seconds=provider_outage_timeout_seconds,
        probe_initial_seconds=provider_probe_initial_seconds,
        probe_max_seconds=provider_probe_max_seconds,
        callback=activity_callback,
        task_id=task_id,
    )
    provider_probe = Extractor(
        chat_model,
        max_completion_tokens=8,
        max_prompt_tokens=max(1024, entity_extract_max_prompt_tokens),
        max_requests_per_minute=entity_extract_max_requests_per_minute,
        rate_limit_scope=kb_id,
        system_prompt_prefix=entity_extract_system_prompt_prefix,
        request_timeout_seconds=provider_probe_timeout_seconds,
        stream=False,
        max_concurrent_requests=entity_extract_max_concurrent_requests,
        request_semaphore=request_semaphore,
        context_window_tokens=entity_extract_context_window_tokens,
    )

    async def probe_provider():
        # The nonce defeats the LLM response cache: a probe must prove the
        # provider can GENERATE, not that an earlier answer is replayable.
        prompt = PROMPT_JINJA_ENV.from_string(GRAPHRAG_AVAILABILITY_PROBE_TEMPLATE).render(probe_nonce=f"{asyncio.get_running_loop().time():.6f}")
        try:
            response = await provider_probe._async_chat(
                "",
                [{"role": "user", "content": prompt}],
                {"max_completion_tokens": 8},
                task_id,
                allow_truncated=True,
            )
        except GraphRAGRequestTimedOut as error:
            raise GraphRAGProviderUnavailable(f"provider probe timed out: {error}") from error
        if not response.strip():
            raise GraphRAGProviderUnavailable("provider probe returned an empty response")

    subgraphs: dict[str, object] = {}
    failed_docs: list[tuple[str, str]] = []  # (doc_id, error)
    prepared_chunks: dict[str, list[str]] = {}
    extraction_checkpoints = await load_checkpoints(
        tenant_id,
        kb_id,
        EXTRACTION_CHECKPOINT,
        generation=checkpoint_generation_id,
    )

    async def save_extraction_checkpoint_callback(checkpoint_key: str, payload) -> bool:
        return await save_checkpoint(
            tenant_id,
            kb_id,
            EXTRACTION_CHECKPOINT,
            checkpoint_key,
            payload,
            generation=checkpoint_generation_id,
        )

    async def prepare_one(doc_id: str):
        nonlocal total_chunks
        async with semaphore:
            _has_cancel_and_exit(task_id, f"Task {task_id} cancelled while preparing doc {doc_id}.", activity_callback)
            existing_sg = await load_subgraph_from_store(tenant_id, kb_id, doc_id)
            if existing_sg:
                subgraphs[doc_id] = existing_sg
                progress.mark_full_checkpoint(doc_id)
                activity_callback(msg=f"[GraphRAG] doc:{doc_id} full subgraph checkpoint hit; extraction is complete.")
                return
            chunks = load_doc_chunks(doc_id)
            total_chunks += len(chunks)
            if not chunks:
                progress.mark_skipped(doc_id)
                activity_callback(msg=f"[GraphRAG] doc:{doc_id} has no available chunks; counted as skipped.")
                return
            prepared_chunks[doc_id] = chunks
            progress.register_pending(doc_id, len(chunks))

    preparation_tasks = [asyncio.create_task(prepare_one(doc_id)) for doc_id in doc_ids]
    try:
        await asyncio.gather(*preparation_tasks)
    except Exception:
        for preparation_task in preparation_tasks:
            preparation_task.cancel()
        await asyncio.gather(*preparation_tasks, return_exceptions=True)
        raise

    progress.emit("prepared")

    async def build_one(doc_id: str, chunks: list[str]):
        _has_cancel_and_exit(task_id, f"Task {task_id} cancelled, stopping execution.", activity_callback)

        kg_extractor = _select_extractor(graphrag_config)

        async with semaphore:
            progress.mark_active(doc_id)
            progress.emit("extract")

            def doc_callback(*args, **kwargs):
                progress.touch()
                message = kwargs.get("msg")
                if message is None and args and isinstance(args[-1], str):
                    message = args[-1]
                if message and message.startswith("[GraphRAG] extraction checkpoint hit"):
                    progress.note_checkpoint_hit()
                return callback(msg=message) if message else None

            def chunk_progress(_doc_id: str, _chunk_index: int, _total: int):
                progress.mark_chunk_done(doc_id)
                progress.emit("extract")

            try:
                label = f"build_subgraph doc:{doc_id}"
                msg = f"[GraphRAG] {label}"
                doc_callback(
                    msg=(
                        f"{msg} start (chunks={len(chunks)}, active_request_timeout="
                        f"{entity_extract_request_timeout_seconds}s, request_attempts={build_subgraph_retry_attempts}, "
                        f"max_concurrent={request_concurrency_log_limit})"
                    )
                )

                _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before subgraph generation for doc {doc_id}.", doc_callback)

                async def build_subgraph_attempt():
                    checkpoint_sg = await load_subgraph_from_store(tenant_id, kb_id, doc_id)
                    if checkpoint_sg:
                        doc_callback(msg=f"[GraphRAG] doc:{doc_id} full subgraph checkpoint hit during recovery.")
                        return checkpoint_sg
                    return await generate_subgraph(
                        kg_extractor,
                        tenant_id,
                        kb_id,
                        doc_id,
                        chunks,
                        language,
                        kb_parser_config.get("graphrag", {}).get("entity_types", []),
                        chat_model,
                        embedding_model,
                        doc_callback,
                        task_id=task_id,
                        max_gleanings=entity_extract_max_gleanings,
                        max_completion_tokens=entity_extract_max_completion_tokens,
                        max_prompt_tokens=entity_extract_max_prompt_tokens,
                        max_requests_per_minute=entity_extract_max_requests_per_minute,
                        system_prompt_prefix=entity_extract_system_prompt_prefix,
                        request_timeout_seconds=entity_extract_request_timeout_seconds,
                        stream=entity_extract_stream,
                        max_concurrent_requests=entity_extract_max_concurrent_requests,
                        request_semaphore=request_semaphore,
                        request_retry_attempts=build_subgraph_retry_attempts,
                        request_retry_backoff_seconds=retry_backoff_seconds,
                        context_window_tokens=entity_extract_context_window_tokens,
                        completion_mode=effective_limits["completion_tokens"]["mode"],
                        prompt_mode=effective_limits["prompt_tokens"]["mode"],
                        fingerprint_max_completion_tokens=fingerprint_max_completion_tokens,
                        fingerprint_max_prompt_tokens=fingerprint_max_prompt_tokens,
                        fingerprint_context_window_tokens=fingerprint_context_window_tokens,
                        prompt_profile=entity_extract_prompt_profile,
                        pre_admission_split_mode=entity_extract_pre_admission_split_mode,
                        dense_source_token_budget=entity_extract_dense_source_token_budget,
                        description_consolidation_mode=entity_extract_description_consolidation_mode,
                        extraction_checkpoints=extraction_checkpoints,
                        save_extraction_checkpoint_callback=save_extraction_checkpoint_callback,
                        chunk_progress=chunk_progress,
                        checkpoint_generation_id=checkpoint_generation_id,
                        write_lock_acquire_timeout_seconds=lock_acquire_timeout_seconds,
                    )

                sg = await _run_through_provider_outages(
                    build_subgraph_attempt,
                    gate=provider_gate,
                    probe=probe_provider,
                    max_outage_cycles=build_subgraph_retry_attempts,
                )
                if sg:
                    subgraphs[doc_id] = sg
                    progress.mark_document_done(doc_id)
                    progress.emit("extract")
                    doc_callback(msg=f"{msg} done")
                else:
                    failed_docs.append((doc_id, "subgraph is empty"))
                    progress.mark_document_failed(doc_id)
                    progress.emit("extract")
                    doc_callback(msg=f"{msg} empty")
            except TaskCanceledException as canceled:
                doc_callback(msg=f"[GraphRAG] build_subgraph doc:{doc_id} FAILED: {canceled}")
                raise
            except Exception as e:
                failed_docs.append((doc_id, repr(e)))
                progress.mark_document_failed(doc_id)
                progress.emit("extract")
                doc_callback(msg=f"[GraphRAG] build_subgraph doc:{doc_id} FAILED: {e!r}")

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before processing documents.", activity_callback)

    tasks = [asyncio.create_task(build_one(doc_id, chunks)) for doc_id, chunks in prepared_chunks.items()]
    try:
        await _run_with_idle_timeout(
            "GraphRAG document extraction",
            asyncio.gather(*tasks, return_exceptions=False),
            idle_timeout_seconds=build_subgraph_idle_timeout_seconds,
            progress=progress,
        )
    except Exception as e:
        logging.error(f"Error in asyncio.gather: {e}")
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    # Successful document subgraphs are already checkpointed and will be
    # reused on resume. Do not merge a partial KB graph or report task success
    # while any requested document failed extraction.
    _raise_for_failed_documents(failed_docs, callback)
    await cleanup_checkpoints(
        tenant_id,
        kb_id,
        EXTRACTION_CHECKPOINT,
        generation=checkpoint_generation_id,
    )
    progress.emit("extraction_complete", progress=0.76)

    if total_chunks == 0 and not subgraphs:
        progress.emit("complete", progress=0.99)
        callback(msg=f"[GraphRAG] dataset:{kb_id} has no available chunks in all documents, skip.")
        return {
            "ok_docs": [],
            "failed_docs": [],
            "skipped_docs": sorted(progress.skipped_docs),
            "total_docs": len(doc_ids),
            "total_chunks": 0,
            "seconds": asyncio.get_running_loop().time() - start,
        }

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled after document processing.", callback)

    ok_docs = [d for d in doc_ids if d in subgraphs]
    final_graph = None

    # Determine whether the resolution/community phases still need to run on
    # this KB. Markers from a prior task let us skip already-completed phases
    # even when no new docs are merged this round (the resume path).
    resolution_pending = with_resolution and not has_phase_marker(
        kb_id,
        PHASE_RESOLUTION,
        generation=checkpoint_generation_id,
    )
    community_pending = with_community and not has_phase_marker(
        kb_id,
        PHASE_COMMUNITY,
        generation=checkpoint_generation_id,
    )

    if not ok_docs and not resolution_pending and not community_pending:
        callback(msg=f"[GraphRAG] dataset:{kb_id} no subgraphs to merge and no phases pending, end.")
        now = asyncio.get_running_loop().time()
        return {"ok_docs": [], "failed_docs": failed_docs, "skipped_docs": sorted(progress.skipped_docs), "total_docs": len(doc_ids), "total_chunks": total_chunks, "seconds": now - start}

    kb_lock = _new_graphrag_write_lock(kb_id, f"batch_merge:{task_id}", timeout=1200)
    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before acquiring merge lock.", callback)
    await _acquire_lock(kb_lock, "merge lock", lock_acquire_timeout_seconds, callback, task_id)
    callback(msg=f"[GraphRAG] dataset:{kb_id} merge lock acquired")
    progress.emit("merge", progress=0.78)
    merge_lease = await _RenewingLockLease(kb_lock, "GraphRAG merge lock", callback).__aenter__()
    merge_exc_info = (None, None, None)

    try:
        await _assert_captured_generation(
            tenant_id,
            kb_id,
            checkpoint_generation_id,
            "merge writes",
            callback,
        )
        _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before merging subgraphs.", callback)

        union_nodes: set = set()

        for merge_index, doc_id in enumerate(ok_docs, start=1):
            _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before merging subgraph for doc {doc_id}.", callback)
            sg = subgraphs[doc_id]
            union_nodes.update(set(sg.nodes()))

            try:

                async def merge_subgraph_attempt(doc_id=doc_id, sg=sg):
                    current_graph = await get_graph(tenant_id, kb_id)
                    if current_graph and doc_id in current_graph.graph.get("source_id", []):
                        callback(msg=f"[GraphRAG] merge_subgraph doc:{doc_id} already merged, skipping retry.")
                        return current_graph
                    return await merge_subgraph(
                        tenant_id,
                        kb_id,
                        doc_id,
                        sg,
                        embedding_model,
                        callback,
                    )

                new_graph = await _run_with_retry(
                    f"merge_subgraph doc:{doc_id}",
                    merge_subgraph_attempt,
                    attempts=merge_retry_attempts,
                    timeout_seconds=merge_timeout_seconds,
                    backoff_seconds=retry_backoff_seconds,
                    backoff_max_seconds=retry_backoff_max_seconds,
                    callback=callback,
                    task_id=task_id,
                )
            except TaskCanceledException:
                raise
            except Exception as e:
                failed_docs.append((doc_id, f"merge failed: {e!r}"))
                callback(msg=f"[GraphRAG] merge_subgraph doc:{doc_id} FAILED: {e!r}")
                raise
            if new_graph is not None:
                final_graph = new_graph
            progress.emit(
                "merge",
                progress=0.78 + 0.08 * merge_index / max(1, len(ok_docs)),
            )

        if ok_docs and final_graph is None:
            callback(msg=f"[GraphRAG] dataset:{kb_id} merge finished (no in-memory graph returned).")
        elif ok_docs:
            callback(msg=f"[GraphRAG] dataset:{kb_id} merge finished, graph ready.")
            # New content was merged into the global graph; any prior
            # resolution/community results are now stale and must be redone
            # on this or a future run. Clear phase markers accordingly.
            clear_phase_markers(kb_id, generation=checkpoint_generation_id)
            resolution_pending = with_resolution
            community_pending = with_community
            callback(msg=f"[GraphRAG] dataset:{kb_id} cleared phase markers after merge.")
    except BaseException as exc:
        merge_exc_info = (type(exc), exc, exc.__traceback__)
        raise
    finally:
        try:
            await merge_lease.__aexit__(*merge_exc_info)
        finally:
            await thread_pool_exec(kb_lock.release)

    if not with_resolution and not with_community:
        now = asyncio.get_running_loop().time()
        progress.emit("complete", progress=0.99)
        callback(msg=f"[GraphRAG] KB merge done in {now - start:.2f}s. ok={len(ok_docs)} / total={len(doc_ids)}")
        return {"ok_docs": ok_docs, "failed_docs": failed_docs, "skipped_docs": sorted(progress.skipped_docs), "total_docs": len(doc_ids), "total_chunks": total_chunks, "seconds": now - start}

    if not resolution_pending and not community_pending:
        now = asyncio.get_running_loop().time()
        progress.emit("complete", progress=0.99)
        callback(msg=f"[GraphRAG] dataset:{kb_id} all requested phases already complete; nothing to do.")
        return {"ok_docs": ok_docs, "failed_docs": failed_docs, "skipped_docs": sorted(progress.skipped_docs), "total_docs": len(doc_ids), "total_chunks": total_chunks, "seconds": now - start}

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before resolution/community extraction.", callback)

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before acquiring post-merge lock.", callback)
    await _acquire_lock(kb_lock, "post-merge lock", lock_acquire_timeout_seconds, callback, task_id)
    callback(msg=f"[GraphRAG] dataset:{kb_id} post-merge lock acquired for resolution/community")
    post_merge_lease = await _RenewingLockLease(kb_lock, "GraphRAG post-merge lock", callback).__aenter__()
    post_merge_exc_info = (None, None, None)

    try:
        await _assert_captured_generation(
            tenant_id,
            kb_id,
            checkpoint_generation_id,
            "post-merge writes",
            callback,
        )
        _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before resolution/community extraction.", callback)
        progress.emit("post_merge", progress=0.87)

        # Another task can merge between the merge-lock release and this
        # post-merge acquisition. Always reload while holding the lock so
        # resolution/community never run against a stale in-memory snapshot.
        final_graph, resolution_pending, community_pending, resolution_anchors = await _load_post_merge_phase_state(
            tenant_id,
            kb_id,
            with_resolution,
            with_community,
            checkpoint_generation_id,
        )
        if final_graph is None:
            message = f"[GraphRAG] dataset:{kb_id} no persisted graph found; cannot run resolution/community."
            callback(msg=message)
            raise GraphRAGExtractionError(message)
        callback(msg=f"[GraphRAG] dataset:{kb_id} reloaded current graph and phase markers under the post-merge lock.")

        if resolution_pending:
            _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before entity resolution.", callback)
            progress.emit("resolution", progress=0.88)

            async def run_resolution_attempt():
                graph_for_resolution = final_graph.copy()
                await resolve_entities(
                    graph_for_resolution,
                    resolution_anchors,
                    tenant_id,
                    kb_id,
                    None,
                    chat_model,
                    embedding_model,
                    callback,
                    task_id=task_id,
                    description_consolidation_mode=entity_extract_description_consolidation_mode,
                    checkpoint_generation_id=checkpoint_generation_id,
                )
                return graph_for_resolution

            final_graph = await _run_with_retry(
                "entity resolution",
                run_resolution_attempt,
                attempts=resolution_retry_attempts,
                timeout_seconds=resolution_timeout_seconds,
                backoff_seconds=retry_backoff_seconds,
                backoff_max_seconds=retry_backoff_max_seconds,
                callback=callback,
                task_id=task_id,
            )
            _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before recording resolution completion.", callback)
            set_phase_marker(kb_id, PHASE_RESOLUTION, generation=checkpoint_generation_id)
            progress.emit("resolution_complete", progress=0.93)
        elif with_resolution:
            callback(msg=f"[GraphRAG] dataset:{kb_id} resolution already completed previously, skipping.")

        if community_pending:
            _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before community extraction.", callback)
            progress.emit("community", progress=0.94)

            async def run_community_attempt():
                await extract_community(
                    final_graph.copy(),
                    tenant_id,
                    kb_id,
                    None,
                    chat_model,
                    embedding_model,
                    callback,
                    task_id=task_id,
                    checkpoint_generation_id=checkpoint_generation_id,
                )

            await _run_with_retry(
                "community extraction",
                run_community_attempt,
                attempts=community_retry_attempts,
                timeout_seconds=community_timeout_seconds,
                backoff_seconds=retry_backoff_seconds,
                backoff_max_seconds=retry_backoff_max_seconds,
                callback=callback,
                task_id=task_id,
            )
            _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before recording community completion.", callback)
            set_phase_marker(kb_id, PHASE_COMMUNITY, generation=checkpoint_generation_id)
            progress.emit("community_complete", progress=0.98)
        elif with_community:
            callback(msg=f"[GraphRAG] dataset:{kb_id} community detection already completed previously, skipping.")
    except BaseException as exc:
        post_merge_exc_info = (type(exc), exc, exc.__traceback__)
        raise
    finally:
        try:
            await post_merge_lease.__aexit__(*post_merge_exc_info)
        finally:
            await thread_pool_exec(kb_lock.release)

    now = asyncio.get_running_loop().time()
    progress.emit("complete", progress=0.99)
    callback(msg=f"[GraphRAG] GraphRAG for KB {kb_id} done in {now - start:.2f} seconds. ok={len(ok_docs)} failed={len(failed_docs)} total_docs={len(doc_ids)} total_chunks={total_chunks}")
    return {
        "ok_docs": ok_docs,
        "failed_docs": failed_docs,  # [(doc_id, error), ...]
        "skipped_docs": sorted(progress.skipped_docs),
        "total_docs": len(doc_ids),
        "total_chunks": total_chunks,
        "seconds": now - start,
    }


import re as _re

_GRAPH_FIELD_SEP = "<SEP>"

_NEGATIVE_JUDGMENT_PATTERN = _re.compile(
    "|".join(
        [
            r"no clear relationship",
            r"no direct relationship",
            r"no explicit relation(ship)?",
            r"does not provide (a )?(clear |specific )?relationship",
            r"does not (directly )?(link|mention)",
            r"not (clearly )?(mentioned|specified|provided) (in|within) the text",
            r"unrelated entities",
            r"there is no (direct |clear )?relationship",
            r"no relationship (is )?(mentioned|found|indicated)",
            r"different contexts,? with no",
            r"not directly (linked|related|connected)",
        ]
    ),
    _re.IGNORECASE,
)

_SUBJECT_PATTERN = _re.compile(
    r"^(?:Lord |Lady |Sir |Dr\.? |Mr\.? |Mrs\.? |Ms\.? )?"
    r"([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+)?)"
    r"(?:'s\b|\s+(?:is|was|has|does|are|were|shows|owns|plays|works|practices|idolizes|recognized|listed|another|also|lives|resides))"
)


def _relationship_looks_valid(rel: dict) -> bool:
    """Returns False if this relationship should be dropped: either the
    extraction model explicitly judged there to be no relationship, or the
    description text's subject doesn't plausibly match either endpoint
    (a sign the fact was misattributed to the wrong entity during batch
    extraction/gleaning).

    Conservative by design: only drops when we have positive evidence of a
    problem. When in doubt, keeps the edge.

    Logs a debug-level trace at each drop point (distinguishing the two
    drop reasons) so individual decisions can be diagnosed in production
    without changing the filtering behavior itself.
    """
    desc = rel.get("description", "") or ""
    src_id = rel.get("src_id", "")
    tgt_id = rel.get("tgt_id", "")

    if not desc:
        return True

    if _NEGATIVE_JUDGMENT_PATTERN.search(desc):
        logging.debug(
            "GraphRAG: dropping relation %r -> %r reason=negative_judgment description=%r",
            src_id,
            tgt_id,
            desc[:160],
        )
        return False

    src_id_u = (src_id or "").upper()
    tgt_id_u = (tgt_id or "").upper()

    segments = desc.split(_GRAPH_FIELD_SEP)
    subjects = []
    for seg in segments:
        m = _SUBJECT_PATTERN.match(seg.strip())
        if m:
            subjects.append(m.group(1).strip().upper())

    if not subjects:
        return True

    def matches_endpoint(name: str) -> bool:
        return name in src_id_u or src_id_u in name or name in tgt_id_u or tgt_id_u in name

    mismatches = [s for s in subjects if not matches_endpoint(s)]
    is_valid = len(mismatches) < len(subjects)
    if not is_valid:
        logging.debug(
            "GraphRAG: dropping relation %r -> %r reason=subject_mismatch detected_subjects=%r matched_neither_endpoint description=%r",
            src_id,
            tgt_id,
            subjects,
            desc[:160],
        )
    return is_valid


async def generate_subgraph(
    extractor: Extractor,
    tenant_id: str,
    kb_id: str,
    doc_id: str,
    chunks: list[str],
    language,
    entity_types,
    llm_bdl,
    embed_bdl,
    callback,
    task_id: str = "",
    max_gleanings: int | None = None,
    max_completion_tokens: int = ENTITY_EXTRACTION_MAX_COMPLETION_TOKENS,
    max_prompt_tokens: int = ENTITY_EXTRACTION_MAX_PROMPT_TOKENS,
    max_requests_per_minute: int = 0,
    system_prompt_prefix: str = "",
    request_timeout_seconds: int = ENTITY_EXTRACTION_REQUEST_TIMEOUT_SECONDS,
    stream: bool = False,
    max_concurrent_requests: int = 0,
    request_semaphore: asyncio.Semaphore | None = None,
    request_retry_attempts: int = 2,
    request_retry_backoff_seconds: float = 2.0,
    context_window_tokens: int = 0,
    completion_mode: str = "legacy",
    prompt_mode: str = "legacy",
    fingerprint_max_completion_tokens: int | None = None,
    fingerprint_max_prompt_tokens: int | None = None,
    fingerprint_context_window_tokens: int | None = None,
    prompt_profile: str = DEFAULT_ENTITY_EXTRACT_PROMPT_PROFILE,
    pre_admission_split_mode: str = DEFAULT_ENTITY_EXTRACT_PRE_ADMISSION_SPLIT_MODE,
    dense_source_token_budget: int = DEFAULT_ENTITY_EXTRACT_DENSE_SOURCE_TOKEN_BUDGET,
    description_consolidation_mode: str = DEFAULT_ENTITY_EXTRACT_DESCRIPTION_CONSOLIDATION_MODE,
    extraction_checkpoints: dict[str, object] | None = None,
    save_extraction_checkpoint_callback=None,
    chunk_progress=None,
    checkpoint_generation_id: int = 0,
    write_lock_acquire_timeout_seconds: int = DEFAULT_GRAPHRAG_LOCK_ACQUIRE_TIMEOUT_SECONDS,
):
    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled during subgraph generation for doc {doc_id}.", callback)

    contains = await does_graph_contains(tenant_id, kb_id, doc_id)
    if contains:
        callback(msg=f"Graph already contains {doc_id}")
        return None
    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before extracting entities for doc {doc_id}.", callback)
    start = asyncio.get_running_loop().time()
    # Symbol-map contract for GraphRAG: if this KB has a resolved symbol domain,
    # the extractor prepends a glossary of the concepts PRESENT IN EACH CHUNK
    # (canonical -> aliases) so aliases collapse to one entity — scoped to the
    # chunk so concepts the corpus never mentions cost nothing. Best-effort; a
    # resolution failure must not stop the graph.
    symbol_domains = None
    try:
        from api.db.services.vision_pipeline import detect_symbol_domains

        symbol_domains = detect_symbol_domains([kb_id])
    except Exception:
        logging.exception("GraphRAG: symbol-map domain resolution failed")
    ext_kwargs = dict(language=language, entity_types=entity_types, symbol_domains=symbol_domains)
    # These are per-KB reliability/cost controls for both LLM extractors. They
    # are applied before provider dispatch, so direct OpenAI-compatible, native,
    # and LiteLLM-backed models follow the same GraphRAG contract. NER uses no LLM.
    if extractor is not NerKGExt:
        if max_gleanings is not None:
            ext_kwargs["max_gleanings"] = max_gleanings
        ext_kwargs.update(
            max_completion_tokens=max_completion_tokens,
            max_prompt_tokens=max_prompt_tokens,
            max_requests_per_minute=max_requests_per_minute,
            rate_limit_scope=kb_id,
            system_prompt_prefix=system_prompt_prefix,
            request_timeout_seconds=request_timeout_seconds,
            stream=stream,
            max_concurrent_requests=max_concurrent_requests,
            request_semaphore=request_semaphore,
            request_retry_attempts=request_retry_attempts,
            request_retry_backoff_seconds=request_retry_backoff_seconds,
            context_window_tokens=context_window_tokens,
            prompt_profile=prompt_profile,
            pre_admission_split_mode=pre_admission_split_mode,
            dense_source_token_budget=dense_source_token_budget,
            description_consolidation_mode=description_consolidation_mode,
            extraction_checkpoints=extraction_checkpoints,
            save_extraction_checkpoint=save_extraction_checkpoint_callback,
            extraction_checkpoint_fingerprint=_extraction_checkpoint_fingerprint(
                extractor,
                llm_bdl,
                language,
                entity_types,
                symbol_domains,
                max_gleanings,
                (max_completion_tokens if fingerprint_max_completion_tokens is None else fingerprint_max_completion_tokens),
                max_prompt_tokens if fingerprint_max_prompt_tokens is None else fingerprint_max_prompt_tokens,
                system_prompt_prefix,
                context_window_tokens if fingerprint_context_window_tokens is None else fingerprint_context_window_tokens,
                prompt_profile,
                pre_admission_split_mode,
                dense_source_token_budget,
                completion_mode=completion_mode,
                prompt_mode=prompt_mode,
                resolved_completion_tokens=max_completion_tokens,
                resolved_prompt_tokens=max_prompt_tokens,
            ),
        )
    ext = extractor(llm_bdl, **ext_kwargs)
    ents, rels = await ext(doc_id, chunks, callback, task_id=task_id, chunk_progress=chunk_progress)
    subgraph = nx.Graph()

    for ent in ents:
        _has_cancel_and_exit(task_id, f"Task {task_id} cancelled during entity processing for doc {doc_id}.", callback)

        assert "description" in ent, f"entity {ent} does not have description"
        ent["source_id"] = [doc_id]
        subgraph.add_node(ent["entity_name"], **ent)

    ignored_rels = 0
    ignored_invalid_rels = 0
    for rel in rels:
        _has_cancel_and_exit(task_id, f"Task {task_id} cancelled during relationship processing for doc {doc_id}.", callback)

        assert "description" in rel, f"relation {rel} does not have description"
        if not subgraph.has_node(rel["src_id"]) or not subgraph.has_node(rel["tgt_id"]):
            ignored_rels += 1
            continue
        if not _relationship_looks_valid(rel):
            ignored_invalid_rels += 1
            continue
        rel["source_id"] = [doc_id]
        subgraph.add_edge(
            rel["src_id"],
            rel["tgt_id"],
            **rel,
        )
    if ignored_rels:
        callback(msg=f"ignored {ignored_rels} relations due to missing entities.")
    if ignored_invalid_rels:
        callback(msg=f"ignored {ignored_invalid_rels} relations due to negative-judgment or misattributed description text.")
    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before tidying subgraph for doc {doc_id}.", callback)
    tidy_graph(subgraph, callback, check_attribute=False)

    subgraph.graph["source_id"] = [doc_id]
    chunk = {
        "content_with_weight": json.dumps(nx.node_link_data(subgraph, edges="edges"), ensure_ascii=False),
        "knowledge_graph_kwd": "subgraph",
        "kb_id": kb_id,
        "source_id": [doc_id],
        "available_int": 0,
        "removed_kwd": "N",
    }
    cid = chunk_id(chunk)
    write_lock = _new_graphrag_write_lock(kb_id, f"subgraph:{task_id}:{doc_id}", timeout=1200)
    await _acquire_persistent_write_lock(
        write_lock,
        f"subgraph checkpoint write lock for doc {doc_id}",
        write_lock_acquire_timeout_seconds,
        callback,
    )
    write_lease = await _RenewingLockLease(write_lock, f"GraphRAG subgraph checkpoint lock for doc {doc_id}", callback).__aenter__()
    write_exc_info = (None, None, None)
    try:
        await _assert_captured_generation(
            tenant_id,
            kb_id,
            checkpoint_generation_id,
            f"saving subgraph checkpoint for doc {doc_id}",
            callback,
        )
        await persistent_store_exec(
            settings.docStoreConn.delete,
            {"knowledge_graph_kwd": "subgraph", "source_id": doc_id},
            search.index_name(tenant_id),
            kb_id,
        )
        insert_errors = await persistent_store_exec(
            settings.docStoreConn.insert,
            [{"id": cid, **chunk}],
            search.index_name(tenant_id),
            kb_id,
        )
    except BaseException as exc:
        write_exc_info = (type(exc), exc, exc.__traceback__)
        raise
    finally:
        try:
            await write_lease.__aexit__(*write_exc_info)
        finally:
            await thread_pool_exec(write_lock.release)
    # insert returns a non-empty list of error strings on failure. Silently
    # dropping it makes the doc reprocess every run (no checkpoint) — surface it.
    if insert_errors:
        raise RuntimeError(f"failed to persist subgraph checkpoint for doc {doc_id}: {insert_errors}")
    now = asyncio.get_running_loop().time()
    callback(msg=f"generated subgraph for doc {doc_id} in {now - start:.2f} seconds.")
    return subgraph


@timeout(60 * 3)
async def merge_subgraph(
    tenant_id: str,
    kb_id: str,
    doc_id: str,
    subgraph: nx.Graph,
    embedding_model,
    callback,
):
    start = asyncio.get_running_loop().time()
    change = GraphChange()
    old_graph = await get_graph(tenant_id, kb_id, subgraph.graph["source_id"])
    if old_graph is not None:
        logging.info("Merge with an exiting graph...................")
        tidy_graph(old_graph, callback)
        new_graph = graph_merge(old_graph, subgraph, change)
    else:
        new_graph = subgraph
        change.added_updated_nodes = set(new_graph.nodes())
        change.added_updated_edges = set(new_graph.edges())
    pr = nx.pagerank(new_graph)
    for node_name, pagerank in pr.items():
        new_graph.nodes[node_name]["pagerank"] = pagerank

    await set_graph(tenant_id, kb_id, embedding_model, new_graph, change, callback)
    now = asyncio.get_running_loop().time()
    callback(msg=f"merging subgraph for doc {doc_id} into the global graph done in {now - start:.2f} seconds.")
    return new_graph


@timeout(60 * 30, 1)
async def resolve_entities(
    graph,
    subgraph_nodes: set[str],
    tenant_id: str,
    kb_id: str,
    doc_id: str,
    llm_bdl,
    embed_bdl,
    callback,
    task_id: str = "",
    description_consolidation_mode: str = DEFAULT_ENTITY_EXTRACT_DESCRIPTION_CONSOLIDATION_MODE,
    checkpoint_generation_id: int = 0,
):
    # Check if task has been canceled before resolution
    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled during entity resolution.", callback)

    start = asyncio.get_running_loop().time()
    checkpoints = await load_checkpoints(
        tenant_id,
        kb_id,
        RESOLUTION_CHECKPOINT,
        generation=checkpoint_generation_id,
    )

    async def save_resolution_checkpoint(checkpoint_key: str, payload):
        return await save_checkpoint(
            tenant_id,
            kb_id,
            RESOLUTION_CHECKPOINT,
            checkpoint_key,
            payload,
            generation=checkpoint_generation_id,
        )

    er = EntityResolution(
        llm_bdl,
        description_consolidation_mode=description_consolidation_mode,
    )
    reso = await er(
        graph,
        subgraph_nodes,
        callback=callback,
        task_id=task_id,
        checkpoints=checkpoints,
        save_checkpoint=save_resolution_checkpoint,
    )
    graph = reso.graph
    change = reso.change
    callback(msg=f"Graph resolution removed {len(change.removed_nodes)} nodes and {len(change.removed_edges)} edges.")
    callback(msg="Graph resolution updated pagerank.")

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled after entity resolution.", callback)

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before saving resolved graph.", callback)
    await set_graph(tenant_id, kb_id, embed_bdl, graph, change, callback)
    await cleanup_checkpoints(
        tenant_id,
        kb_id,
        RESOLUTION_CHECKPOINT,
        generation=checkpoint_generation_id,
    )
    now = asyncio.get_running_loop().time()
    callback(msg=f"Graph resolution done in {now - start:.2f}s.")


async def _replace_community_reports(chunks: list[dict], tenant_id: str, kb_id: str, callback) -> None:
    """Atomically shape a Qdrant report replacement without capped enumeration."""
    store_type = settings.docStoreConn.db_type()
    if store_type != "qdrant":
        raise GraphRAGExtractionError(f"community-report replacement requires the Qdrant scroll/filter contract; got {store_type!r}")

    await insert_chunks_bounded(chunks, tenant_id, kb_id, callback=callback, label="Insert community reports")

    condition = {"knowledge_graph_kwd": ["community_report"]}
    new_ids = sorted(str(chunk["id"]) for chunk in chunks)
    if new_ids:
        condition["must_not"] = {"id": new_ids}
    try:
        # QdrantConnection.delete scrolls every matching point using its native
        # cursor.  The must_not clause therefore prunes all stale rows without
        # a result-window cap while preserving the just-upserted replacement.
        await persistent_store_exec(
            settings.docStoreConn.delete,
            condition,
            search.index_name(tenant_id),
            kb_id,
        )
        remaining = await thread_pool_exec(
            settings.docStoreConn.search,
            ["id"],
            [],
            condition,
            [],
            OrderByExpr(),
            0,
            1,
            search.index_name(tenant_id),
            [kb_id],
        )
        if settings.docStoreConn.get_total(remaining):
            raise GraphRAGExtractionError(f"stale community reports remain after replacement for dataset {kb_id}")
    except Exception as exc:
        logging.exception("Failed to prune stale community reports for kb %s", kb_id)
        if isinstance(exc, GraphRAGExtractionError):
            raise
        raise GraphRAGExtractionError(f"could not prune stale community reports for dataset {kb_id}") from exc


@timeout(60 * 30, 1)
async def extract_community(
    graph,
    tenant_id: str,
    kb_id: str,
    doc_id: str,
    llm_bdl,
    embed_bdl,
    callback,
    task_id: str = "",
    checkpoint_generation_id: int = 0,
):
    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled before community extraction.", callback)

    start = asyncio.get_running_loop().time()
    checkpoints = await load_checkpoints(
        tenant_id,
        kb_id,
        COMMUNITY_CHECKPOINT,
        generation=checkpoint_generation_id,
    )

    async def save_community_checkpoint(checkpoint_key: str, payload):
        return await save_checkpoint(
            tenant_id,
            kb_id,
            COMMUNITY_CHECKPOINT,
            checkpoint_key,
            payload,
            generation=checkpoint_generation_id,
        )

    ext = CommunityReportsExtractor(
        llm_bdl,
    )
    cr = await ext(
        graph,
        callback=callback,
        task_id=task_id,
        checkpoints=checkpoints,
        save_checkpoint=save_community_checkpoint,
    )

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled during community extraction.", callback)

    community_structure = cr.structured_output
    community_reports = cr.output
    doc_ids = graph.graph["source_id"]

    now = asyncio.get_running_loop().time()
    callback(msg=f"Graph extracted {len(cr.structured_output)} communities in {now - start:.2f}s.")
    start = now
    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled during community indexing.", callback)

    chunks = []
    for stru, rep in zip(community_structure, community_reports):
        obj = {
            "report": rep,
            "evidences": "\n".join([f.get("explanation", "") for f in stru["findings"]]),
        }
        # Deterministic id derived from (kb_id, community title) so reruns of
        # extract_community produce stable ids.  Combined with insert-then-
        # prune below, this means a crash mid-insert leaves the prior set of
        # community reports intact -- never the partial-delete state the old
        # delete-then-insert order produced.
        chunk_payload_for_id = {
            "content_with_weight": f"community_report::{stru['title']}",
            "kb_id": kb_id,
        }
        chunk = {
            "id": chunk_id(chunk_payload_for_id),
            "docnm_kwd": stru["title"],
            "title_tks": rag_tokenizer.tokenize(stru["title"]),
            "content_with_weight": json.dumps(obj, ensure_ascii=False),
            "content_ltks": rag_tokenizer.tokenize(obj["report"] + " " + obj["evidences"]),
            "knowledge_graph_kwd": "community_report",
            "weight_flt": stru["weight"],
            "entities_kwd": stru["entities"],
            "important_kwd": stru["entities"],
            "kb_id": kb_id,
            "source_id": list(doc_ids),
            "available_int": 0,
        }
        chunk["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(chunk["content_ltks"])
        chunks.append(chunk)

    await _replace_community_reports(chunks, tenant_id, kb_id, callback)

    _has_cancel_and_exit(task_id, f"Task {task_id} cancelled after community indexing.", callback)
    await cleanup_checkpoints(
        tenant_id,
        kb_id,
        COMMUNITY_CHECKPOINT,
        generation=checkpoint_generation_id,
    )

    now = asyncio.get_running_loop().time()
    callback(msg=f"Graph indexed {len(cr.structured_output)} communities in {now - start:.2f}s.")
    return community_structure, community_reports
