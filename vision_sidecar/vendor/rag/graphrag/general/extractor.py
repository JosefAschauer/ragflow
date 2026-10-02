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
import hashlib
import json
import logging
import os
import re
import time
from collections import Counter, defaultdict
from contextvars import ContextVar
from copy import deepcopy
from typing import Callable

import networkx as nx

from common.exceptions import TaskCanceledException
from common.misc_utils import thread_pool_exec
from common.token_utils import num_tokens_from_string, truncate
from rag.graphrag.cancel import has_canceled
from rag.graphrag.general.graph_prompt import SUMMARIZE_DESCRIPTIONS_PROMPT
from rag.graphrag.utils import (
    GraphChange,
    chat_limiter,
    flat_uniq_list,
    get_from_to,
    get_llm_cache,
    handle_single_entity_extraction,
    handle_single_relationship_extraction,
    set_llm_cache,
    split_string_by_multi_markers,
)
from rag.llm.chat_model import LENGTH_NOTIFICATION_CN, LENGTH_NOTIFICATION_EN, LLMErrorCode
from rag.llm.chat_model import Base as CompletionLLM
from rag.prompts.template import load_prompt

GRAPH_FIELD_SEP = "<SEP>"
GLOSSARY_PREFIX_TEMPLATE = load_prompt("entity_extraction_glossary")
DEFAULT_ENTITY_TYPES = ["organization", "person", "geo", "event", "category"]
ENTITY_EXTRACTION_MAX_GLEANINGS = 2
ENTITY_EXTRACTION_MAX_COMPLETION_TOKENS = 4096
ENTITY_EXTRACTION_MAX_PROMPT_TOKENS = 24576
ENTITY_EXTRACTION_REQUEST_TIMEOUT_SECONDS = 300
ENTITY_EXTRACTION_MAX_SPLIT_DEPTH = 8
MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK = int(os.environ.get("MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK", 10))
RPM_REDIS_ADMISSION_ATTEMPTS = 3
RPM_REDIS_ADMISSION_INITIAL_BACKOFF_SECONDS = 0.1

# Context-local so concurrent chunks never attribute one request's metadata to
# another.  It intentionally holds identifiers and counts only, never content.
_EXTRACTION_TELEMETRY: ContextVar[dict[str, object] | None] = ContextVar("graphrag_extraction_telemetry", default=None)


class GraphRAGExtractionError(RuntimeError):
    """An extraction failure that must not be downgraded to a partial graph."""


class GraphRAGProviderUnavailable(GraphRAGExtractionError):
    """A transient provider outage that should pause and probe before retrying."""


class GraphRAGContentSplitRequired(GraphRAGExtractionError):
    """The source content must be split before extraction can safely continue."""


class GraphRAGPromptTooLarge(GraphRAGContentSplitRequired):
    """The complete request does not fit the configured input budget."""


class GraphRAGOutputTruncated(GraphRAGContentSplitRequired):
    """The model stopped before returning a complete extraction."""

    def __init__(self, message: str, *, response_tokens: int = 0, completion_cap: int = 0):
        super().__init__(message)
        self.response_tokens = max(0, int(response_tokens))
        self.completion_cap = max(0, int(completion_cap))


class GraphRAGRequestTimedOut(GraphRAGExtractionError):
    """An admitted provider request exceeded its active response budget.

    A wall-clock timeout is transport/capacity evidence, not evidence that the
    source content is too large. It must therefore never enter the recursive
    content-splitting path.
    """


class GraphRAGRateLimitUnavailable(GraphRAGExtractionError):
    """Distributed RPM admission could not be established safely."""


class GraphRAGNonScalingOutput(GraphRAGExtractionError):
    """Smaller source slices repeatedly produced the same capped output."""


class GraphRAGContentUnsplittable(GraphRAGExtractionError):
    """Splitting was exhausted: a CONTENT failure, and never the provider's.

    Deliberately not a ``GraphRAGContentSplitRequired`` — that class is the
    signal to split, and inheriting it would send ``_extract_with_splitting``
    straight back into recursion.
    """


_ERROR_ENVELOPE_RE = re.compile(r"\*\*ERROR\*\*:\s*([A-Z_]+)")
# The OpenAI SDK's own rendering of an HTTP failure ("Error code: 429 - {...}").
# A number, not a wording — the one part of a stringified provider error that
# survives translation and provider-specific phrasing.
_ERROR_STATUS_RE = re.compile(r"(?i)\berror\s+code:\s*(\d{3})\b")
# The layer below already classifies what it caught and puts the verdict in the
# envelope; these are its retryable codes (`Base._retryable_errors`). Reading
# that verdict beats re-deriving one from the message text.
_TRANSIENT_LLM_ERROR_CODES = frozenset(
    {
        LLMErrorCode.ERROR_RATE_LIMIT,
        LLMErrorCode.ERROR_SERVER,
        LLMErrorCode.ERROR_TIMEOUT,
        LLMErrorCode.ERROR_CONNECTION,
        # The layer overwrites the class with MAX_RETRIES on its final attempt,
        # so a retryable code is never what actually reaches an envelope. It
        # only spends attempts on classes it deemed retryable, which makes
        # MAX_RETRIES itself the retryable signal — and a status, checked
        # first, still vetoes it ("MAX_RETRIES_EXCEEDED - Connection error."
        # is how a real mid-stream drop arrives, with no status at all).
        LLMErrorCode.ERROR_MAX_RETRIES,
    }
)
_TRANSIENT_STATUS_CODES = frozenset({408, 409, 425, 429})
# 402 payment required, 401/403 credentials, 404 no such model. 400 is NOT here:
# a plain bad request and a provider reporting its own degradation share it.
_PERMANENT_STATUS_CODES = frozenset({401, 402, 403, 404})
_PERMANENT_LLM_ERROR_CODES = frozenset({LLMErrorCode.ERROR_AUTHENTICATION, LLMErrorCode.ERROR_QUOTA})


def _provider_status_code(error: object) -> int | None:
    """The HTTP status of a provider failure, from the object or its rendering."""
    for holder in (error, getattr(error, "response", None)):
        code = getattr(holder, "status_code", None)
        if isinstance(code, int):
            return code
    match = _ERROR_STATUS_RE.search(str(error))
    return int(match.group(1)) if match else None


def is_transient_provider_error(error: object) -> bool:
    """Whether a failure is the TRANSPORT's fault, so retrying can help.

    Structural only: the exception type, the HTTP status, or the verdict the
    chat layer already recorded in its ``**ERROR**: <CODE>`` envelope. Matching
    provider prose instead would be a wordlist — untranslatable, silently stale
    the moment a gateway rewords, and prone to reading the model's own output as
    an outage. A provider that reports an outage with a NON-transient status
    (DeepInfra answers "degraded function cannot be invoked" with HTTP 400) is
    deliberately not guessed at here: ``index`` settles that by probing, which
    is an experiment rather than a guess.
    """
    if isinstance(error, (TimeoutError, ConnectionError, asyncio.TimeoutError)):
        return True
    status = _provider_status_code(error)
    if status is not None:
        return status in _TRANSIENT_STATUS_CODES or status >= 500
    envelope = _ERROR_ENVELOPE_RE.search(str(error))
    return bool(envelope and envelope.group(1) in _TRANSIENT_LLM_ERROR_CODES)


def is_permanent_provider_error(error: object) -> bool:
    """Whether waiting can never help: credentials, quota, or a missing model.

    The complement of a transient failure is NOT "permanent" — an unclassifiable
    error may still be an outage, which is why the caller probes. Only these
    resolve to a definite no, and they are identified by status, not by wording.
    """
    status = _provider_status_code(error)
    if status is not None:
        # The status is authoritative and VETOES the envelope, symmetrically
        # with the transient check. The layer below classifies by substring, so
        # a 5xx body containing "key", "auth" or the digits "401" (a request id
        # is enough) is labelled AUTH_ERROR — and letting that label win would
        # end recovery on the first probe of an ordinary gateway outage.
        return status in _PERMANENT_STATUS_CODES
    envelope = _ERROR_ENVELOPE_RE.search(str(error))
    return bool(envelope and envelope.group(1) in _PERMANENT_LLM_ERROR_CODES)


class Extractor:
    _llm: CompletionLLM

    def __init__(
        self,
        llm_invoker: CompletionLLM,
        language: str | None = "English",
        entity_types: list[str] | None = None,
        symbol_domains: set[str] | None = None,
        max_completion_tokens: int = ENTITY_EXTRACTION_MAX_COMPLETION_TOKENS,
        max_prompt_tokens: int = ENTITY_EXTRACTION_MAX_PROMPT_TOKENS,
        max_requests_per_minute: int = 0,
        rate_limit_scope: str = "",
        system_prompt_prefix: str = "",
        request_timeout_seconds: int = ENTITY_EXTRACTION_REQUEST_TIMEOUT_SECONDS,
        stream: bool = False,
        max_concurrent_requests: int = 0,
        request_semaphore: asyncio.Semaphore | None = None,
        request_retry_attempts: int = 2,
        request_retry_backoff_seconds: float = 2.0,
        context_window_tokens: int = 0,
        extraction_checkpoints: dict[str, object] | None = None,
        save_extraction_checkpoint: Callable | None = None,
        extraction_checkpoint_fingerprint: str = "",
        prompt_profile: str = "legacy",
        pre_admission_split_mode: str = "off",
        dense_source_token_budget: int = 2048,
        description_consolidation_mode: str = "llm",
    ):
        self._llm = llm_invoker
        self._language = language
        self._entity_types = entity_types or DEFAULT_ENTITY_TYPES
        # Symbol-map domain(s) for this KB. Per chunk, the concepts actually
        # present in the chunk get a canonical->aliases glossary prepended to the
        # extraction prompt so aliases collapse to one entity. None = disabled.
        self._symbol_domains = symbol_domains
        self._max_completion_tokens = max(1, int(max_completion_tokens))
        self._max_prompt_tokens = max(1, int(max_prompt_tokens))
        self._max_requests_per_minute = max(0, int(max_requests_per_minute))
        self._rate_limit_scope = str(rate_limit_scope or "")
        self._system_prompt_prefix = str(system_prompt_prefix or "").strip()
        self._request_timeout_seconds = max(1, int(request_timeout_seconds))
        self._stream = bool(stream)
        self._max_concurrent_requests = max(0, int(max_concurrent_requests))
        self._request_semaphore = request_semaphore
        self._request_retry_attempts = max(1, int(request_retry_attempts))
        self._request_retry_backoff_seconds = max(0.0, float(request_retry_backoff_seconds))
        self._context_window_tokens = max(0, int(context_window_tokens))
        self._extraction_checkpoints = extraction_checkpoints if extraction_checkpoints is not None else {}
        self._save_extraction_checkpoint = save_extraction_checkpoint
        self._extraction_checkpoint_fingerprint = str(extraction_checkpoint_fingerprint or "")
        self._prompt_profile = prompt_profile if prompt_profile in {"legacy", "compact"} else "legacy"
        self._pre_admission_split_mode = pre_admission_split_mode if pre_admission_split_mode in {"off", "dense"} else "off"
        self._dense_source_token_budget = max(128, int(dense_source_token_budget))
        self._description_consolidation_mode = (
            description_consolidation_mode if description_consolidation_mode in {"llm", "deterministic"} else "llm"
        )
        self.callback = None

    @staticmethod
    def _stop_at(completion_delimiter: str) -> dict:
        """Gen-conf that halts generation at the prompt's own end marker.

        The extraction prompts already tell the model to close with a
        completion delimiter, but nothing enforced it: a model that keeps
        writing past it runs to the completion cap, which the truncation check
        reads as an incomplete extraction and answers with a recursive split.
        The records before the marker were fine — only the rambling after it
        was the problem. Passing the marker as a stop sequence makes the
        provider end the turn there, so "model does not stop" stops being a
        failed extraction. A model that never emits the marker still truncates
        and still splits, which is the correct reading of that case.
        """
        marker = (completion_delimiter or "").strip()
        return {"stop": [marker]} if marker else {}

    def _chunk_glossary_prefix(self, content: str) -> str:
        """Glossary for the concepts present in THIS chunk, as a prompt prefix
        (empty when none — most chunks pay nothing)."""
        if not self._symbol_domains:
            return ""
        try:
            from rag.utils.symbol_lexicon import get_symbol_lexicon

            glossary = get_symbol_lexicon().glossary_for_text(content, self._symbol_domains)
        except Exception:
            logging.exception("symbol-map glossary build failed; extracting without glossary")
            return ""
        if not glossary:
            return ""
        return GLOSSARY_PREFIX_TEMPLATE.format(glossary=glossary) + "\n\n"

    def _canonical_graph_name(self, name: str) -> str:
        """Collapse a symbol/name/alias to one deterministic GraphRAG node id."""
        if not self._symbol_domains:
            return name
        try:
            from rag.utils.symbol_lexicon import get_symbol_lexicon

            canonical = get_symbol_lexicon().canonical_display_name(
                name,
                self._symbol_domains,
            )
        except Exception:
            logging.exception("symbol-map GraphRAG canonicalization failed")
            return name
        return canonical.upper() if canonical else name

    @staticmethod
    def _normalize_response_text(response):
        if isinstance(response, (list, tuple)):
            response = response[0] if response else ""
        if response is None:
            return ""
        return response if isinstance(response, str) else str(response)

    @staticmethod
    def _is_truncated_cache(response):
        return len((response or "").strip()) <= 1

    @staticmethod
    def _request_token_count(system: str, history: list[dict]) -> int:
        messages = ([{"role": "system", "content": system}] if system else []) + list(history)
        # Include a small per-message allowance for role/format tokens. The
        # provider tokenizer can differ, so this is deliberately conservative.
        return 2 + sum(num_tokens_from_string(str(message.get("content", ""))) + 4 for message in messages)

    @staticmethod
    def _contains_length_notification(response: str) -> bool:
        return LENGTH_NOTIFICATION_EN in response or LENGTH_NOTIFICATION_CN in response

    @staticmethod
    def _strip_length_notification(response: str) -> str:
        return response.replace(LENGTH_NOTIFICATION_EN, "").replace(LENGTH_NOTIFICATION_CN, "").strip()

    def _response_was_truncated(self, response: str, completion_cap: int) -> bool:
        if self._contains_length_notification(response):
            return True
        # Some custom adapters do not expose finish_reason. A response far over
        # the requested cap proves that adapter/provider ignored the ceiling.
        return num_tokens_from_string(response) > int(completion_cap * 1.2)

    @staticmethod
    def _is_context_limit_error(error: object) -> bool:
        text = str(error).lower()
        return any(
            marker in text
            for marker in (
                "context length",
                "context window",
                "maximum context",
                "too many tokens",
                "prompt is too long",
                "input is too long",
                "input length exceeds",
            )
        )

    def _rate_limit_key(self) -> str:
        identity = "|".join(
            [
                str(getattr(self._llm, "tenant_id", "global")),
                str(getattr(self._llm, "llm_name", getattr(self._llm, "model_name", "unknown"))),
                self._rate_limit_scope,
            ]
        )
        return f"graphrag:llm:rate:{hashlib.sha256(identity.encode()).hexdigest()[:24]}"

    async def _acquire_request_slot(self, task_id: str) -> None:
        if self._max_requests_per_minute <= 0:
            return

        key = self._rate_limit_key()
        rate = self._max_requests_per_minute / 60.0
        poll_seconds = max(0.05, min(1.0, 1.0 / rate))

        while True:
            if task_id and await thread_pool_exec(has_canceled, task_id):
                raise TaskCanceledException(f"Task {task_id} was cancelled while waiting for the GraphRAG LLM rate limit")
            for attempt in range(1, RPM_REDIS_ADMISSION_ATTEMPTS + 1):
                try:
                    from rag.utils.redis_conn import REDIS_CONN

                    result = await thread_pool_exec(
                        REDIS_CONN.lua_token_bucket,
                        keys=[key],
                        args=[1, rate, time.time(), 1],
                        client=REDIS_CONN.REDIS,
                    )
                    if int(result[0]) == 1:
                        return
                    break
                except Exception as exc:
                    if attempt == RPM_REDIS_ADMISSION_ATTEMPTS:
                        raise GraphRAGRateLimitUnavailable("could not establish distributed GraphRAG RPM admission") from exc
                    await asyncio.sleep(RPM_REDIS_ADMISSION_INITIAL_BACKOFF_SECONDS * (2 ** (attempt - 1)))
            await asyncio.sleep(poll_seconds)

    @staticmethod
    def _split_content(content: str) -> tuple[str, str] | None:
        if len(content) < 2:
            return None
        midpoint = len(content) // 2
        lower = max(1, len(content) // 4)
        upper = min(len(content) - 1, len(content) * 3 // 4)
        candidates = []
        for marker in ("\n", "。", ". ", " "):
            left = content.rfind(marker, lower, midpoint + 1)
            right = content.find(marker, midpoint, upper)
            if left >= lower:
                candidates.append(left + len(marker))
            if right >= 0:
                candidates.append(right + len(marker))
        split_at = min(candidates, key=lambda pos: abs(pos - midpoint)) if candidates else midpoint
        left, right = content[:split_at], content[split_at:]
        if not left or not right:
            return None
        return left, right

    def _extraction_checkpoint_key(self, chunk_key: str, checkpoint_scope: str, path: str, content: str) -> str:
        payload = json.dumps(
            [
                "graphrag-extraction-v1",
                self._extraction_checkpoint_fingerprint,
                chunk_key,
                checkpoint_scope,
                path,
                hashlib.sha256(content.encode("utf-8")).hexdigest(),
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _load_checkpoint_result(self, chunk_key: str, checkpoint_scope: str, path: str, content: str):
        checkpoint_key = self._extraction_checkpoint_key(chunk_key, checkpoint_scope, path, content)
        cached = self._extraction_checkpoints.get(checkpoint_key)
        if cached is None:
            return None
        try:
            result = self._checkpoint_result(cached)
        except ValueError:
            logging.warning("Ignoring invalid GraphRAG extraction checkpoint %s", checkpoint_key, exc_info=True)
            return None
        if self.callback:
            self.callback(msg=f"[GraphRAG] extraction checkpoint hit scope={checkpoint_scope} path={path or 'root'}")
        return result

    @staticmethod
    def _checkpoint_payload(result) -> dict:
        nodes, edges, token_count = result
        return {
            "nodes": nodes,
            "edges": [
                {"endpoints": list(endpoints), "values": values}
                for endpoints, values in edges.items()
            ],
            "token_count": token_count,
        }

    @staticmethod
    def _checkpoint_result(payload: object):
        if not isinstance(payload, dict):
            raise ValueError("checkpoint payload is not an object")
        nodes = payload.get("nodes")
        edges = payload.get("edges")
        token_count = payload.get("token_count")
        if not isinstance(nodes, dict) or not isinstance(edges, list) or not isinstance(token_count, int):
            raise ValueError("checkpoint payload has an invalid extraction shape")
        restored_edges = {}
        for edge in edges:
            if not isinstance(edge, dict) or not isinstance(edge.get("endpoints"), list) or len(edge["endpoints"]) != 2:
                raise ValueError("checkpoint edge has an invalid shape")
            restored_edges[tuple(edge["endpoints"])] = edge.get("values", [])
        return nodes, restored_edges, token_count

    async def _load_or_extract_once(
        self,
        chunk_key: str,
        content: str,
        extract_once,
        task_id: str,
        checkpoint_scope: str,
        path: str,
    ):
        checkpoint_key = self._extraction_checkpoint_key(chunk_key, checkpoint_scope, path, content)
        cached = self._load_checkpoint_result(chunk_key, checkpoint_scope, path, content)
        if cached is not None:
            return cached

        last_timeout = None
        for attempt in range(1, self._request_retry_attempts + 1):
            try:
                telemetry = _EXTRACTION_TELEMETRY.set(
                    {
                        "source": chunk_key,
                        "leaf": path or "root",
                        "source_tokens": num_tokens_from_string(content),
                        "profile": self._prompt_profile,
                    }
                )
                try:
                    result = await extract_once(chunk_key, content, task_id)
                finally:
                    _EXTRACTION_TELEMETRY.reset(telemetry)
                break
            except GraphRAGRequestTimedOut as error:
                last_timeout = error
                if attempt >= self._request_retry_attempts:
                    raise
                wait = self._request_retry_backoff_seconds * (2 ** (attempt - 1))
                if self.callback:
                    self.callback(
                        msg=(
                            f"[GraphRAG] active request timed out for scope={checkpoint_scope} "
                            f"path={path or 'root'} attempt={attempt}/{self._request_retry_attempts}; "
                            f"retrying the same source in {wait:.1f}s"
                        )
                    )
                if wait:
                    await asyncio.sleep(wait)
        else:  # pragma: no cover - the bounded loop either returns or raises
            raise last_timeout or GraphRAGRequestTimedOut("GraphRAG request timed out")

        if self._save_extraction_checkpoint is not None:
            payload = self._checkpoint_payload(result)
            saved = await self._save_extraction_checkpoint(checkpoint_key, payload)
            if not saved:
                raise GraphRAGExtractionError(
                    f"failed to persist GraphRAG extraction checkpoint scope={checkpoint_scope} path={path or 'root'}"
                )
            self._extraction_checkpoints[checkpoint_key] = payload
        return result

    @staticmethod
    def _non_scaling_truncation(chain: tuple[tuple[int, int], ...], source_tokens: int, response_tokens: int) -> bool:
        """Require two consecutive source halvings with effectively flat output."""
        if response_tokens <= 0 or len(chain) < 2:
            return False
        previous_source, previous_response = chain[-1]
        before_source, before_response = chain[-2]
        return (
            source_tokens <= previous_source * 0.75
            and previous_source <= before_source * 0.75
            and response_tokens >= previous_response * 0.85
            and previous_response >= before_response * 0.85
        )

    def _dense_pre_admission_reason(self, content: str) -> str | None:
        """Return a deterministic structural reason to split dense sources.

        This is deliberately lexical rather than model/provider-specific.  It
        only admits a split once the configured source-token budget is exceeded;
        ordinary prose therefore follows the existing reactive path unchanged.
        """
        if self._pre_admission_split_mode != "dense" or num_tokens_from_string(content) <= self._dense_source_token_budget:
            return None
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if len(lines) < 5:
            return None
        table_rows = sum("|" in line or "\t" in line for line in lines)
        list_rows = sum(bool(re.match(r"(?:[-*+]\s+|\d+[.)]\s+)", line)) for line in lines)
        if table_rows >= max(3, len(lines) // 3):
            return "tabular_rows"
        if list_rows >= max(4, len(lines) // 3):
            return "list_records"
        return None

    @staticmethod
    def _merge_split_results(left, right):
        merged_nodes = defaultdict(list)
        merged_edges = defaultdict(list)
        for nodes, edges, _ in (left, right):
            for name, values in nodes.items():
                merged_nodes[name].extend(values)
            for endpoints, values in edges.items():
                merged_edges[endpoints].extend(values)
        return dict(merged_nodes), dict(merged_edges), left[2] + right[2]

    async def _save_merged_checkpoint(self, chunk_key: str, checkpoint_scope: str, path: str, content: str, merged) -> None:
        if self._save_extraction_checkpoint is None:
            return
        checkpoint_key = self._extraction_checkpoint_key(chunk_key, checkpoint_scope or chunk_key, path, content)
        payload = self._checkpoint_payload(merged)
        saved = await self._save_extraction_checkpoint(checkpoint_key, payload)
        if not saved:
            raise GraphRAGExtractionError(
                f"failed to persist merged GraphRAG extraction checkpoint scope={checkpoint_scope or chunk_key} "
                f"path={path or 'root'}"
            )
        self._extraction_checkpoints[checkpoint_key] = payload

    async def _extract_with_splitting(
        self,
        chunk_key: str,
        content: str,
        extract_once,
        task_id: str = "",
        depth: int = 0,
        *,
        checkpoint_scope: str = "",
        path: str = "",
        truncation_chain: tuple[tuple[int, int], ...] = (),
    ):
        scope = checkpoint_scope or chunk_key
        cached = self._load_checkpoint_result(chunk_key, scope, path, content)
        if cached is not None:
            return cached
        if task_id and await thread_pool_exec(has_canceled, task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled during GraphRAG extraction")
        pre_split_reason = self._dense_pre_admission_reason(content)
        pre_parts = self._split_content(content) if pre_split_reason and depth < ENTITY_EXTRACTION_MAX_SPLIT_DEPTH else None
        if pre_parts is not None:
            source_tokens = num_tokens_from_string(content)
            logging.info(
                "GraphRAG pre-admission split profile=%s source=%s root=%s leaf=%s reason=%s depth=%s source_tokens=%s budget=%s",
                self._prompt_profile,
                chunk_key,
                checkpoint_scope or chunk_key,
                path or "root",
                pre_split_reason,
                depth + 1,
                source_tokens,
                self._dense_source_token_budget,
            )
            if self.callback:
                self.callback(
                    msg=(
                        f"[GraphRAG] pre-admission split source={chunk_key} leaf={path or 'root'} "
                        f"reason={pre_split_reason} depth={depth + 1}"
                    )
                )
            left = await self._extract_with_splitting(
                chunk_key,
                pre_parts[0],
                extract_once,
                task_id,
                depth + 1,
                checkpoint_scope=checkpoint_scope,
                path=f"{path}L",
                truncation_chain=truncation_chain,
            )
            right = await self._extract_with_splitting(
                chunk_key,
                pre_parts[1],
                extract_once,
                task_id,
                depth + 1,
                checkpoint_scope=checkpoint_scope,
                path=f"{path}R",
                truncation_chain=truncation_chain,
            )
            merged = self._merge_split_results(left, right)
            await self._save_merged_checkpoint(chunk_key, checkpoint_scope, path, content, merged)
            return merged
        try:
            return await self._load_or_extract_once(
                chunk_key,
                content,
                extract_once,
                task_id,
                checkpoint_scope or chunk_key,
                path,
            )
        except GraphRAGContentSplitRequired as error:
            next_chain = truncation_chain
            if isinstance(error, GraphRAGOutputTruncated):
                source_tokens = num_tokens_from_string(content)
                response_tokens = error.response_tokens or error.completion_cap
                if self._non_scaling_truncation(truncation_chain, source_tokens, response_tokens):
                    raise GraphRAGNonScalingOutput(
                        f"GraphRAG output did not shrink after repeated source splits for {chunk_key}; "
                        f"source={source_tokens} response={response_tokens} depth={depth}. "
                        "The selected model is not following the bounded extraction contract."
                    ) from error
                next_chain = (*truncation_chain, (source_tokens, response_tokens))
            parts = self._split_content(content)
            if parts is None or depth >= ENTITY_EXTRACTION_MAX_SPLIT_DEPTH:
                raise GraphRAGContentUnsplittable(
                    f"GraphRAG could not safely split chunk {chunk_key} after {depth} levels: {error}"
                ) from error
            logging.warning(
                "GraphRAG splitting chunk %s at depth %s after bounded extraction failure: %s",
                chunk_key,
                depth + 1,
                error,
            )
            if self.callback:
                self.callback(msg=f"[GraphRAG] splitting chunk {chunk_key} at depth {depth + 1}: {error}")
            left = await self._extract_with_splitting(
                chunk_key,
                parts[0],
                extract_once,
                task_id,
                depth + 1,
                checkpoint_scope=checkpoint_scope,
                path=f"{path}L",
                truncation_chain=next_chain,
            )
            right = await self._extract_with_splitting(
                chunk_key,
                parts[1],
                extract_once,
                task_id,
                depth + 1,
                checkpoint_scope=checkpoint_scope,
                path=f"{path}R",
                truncation_chain=next_chain,
            )
            merged = self._merge_split_results(left, right)
            await self._save_merged_checkpoint(chunk_key, checkpoint_scope, path, content, merged)
            return merged

    async def _async_chat(self, system, history, gen_conf=None, task_id="", *, allow_truncated=False):
        system = str(system or "")
        if self._system_prompt_prefix:
            system = f"{self._system_prompt_prefix}\n{system}"
        hist = deepcopy(history)
        conf = deepcopy(gen_conf or {})
        # GraphRAG entity/relation extraction must be deterministic: pin
        # temperature to 0 unless a caller explicitly set one. Without this the
        # empty gen_conf lets the provider default (~1.0) leak in, adding noise
        # to the extracted graph.
        conf.setdefault("temperature", 0)
        requested_cap = conf.get("max_completion_tokens", conf.get("max_tokens", self._max_completion_tokens))
        try:
            completion_cap = min(self._max_completion_tokens, max(1, int(requested_cap)))
        except (TypeError, ValueError):
            completion_cap = self._max_completion_tokens
        # Send both spellings. Each adapter's normalizer keeps the form its
        # backend supports (OpenAI/LiteLLM keep max_completion_tokens; legacy
        # adapters such as native Mistral keep max_tokens).
        conf["max_completion_tokens"] = completion_cap
        conf["max_tokens"] = completion_cap

        try:
            model_context = max(1, int(getattr(self._llm, "max_length", self._max_prompt_tokens + completion_cap)))
        except (TypeError, ValueError):
            model_context = self._max_prompt_tokens + completion_cap
        if self._context_window_tokens > 0:
            model_context = min(model_context, self._context_window_tokens)
        input_budget = min(self._max_prompt_tokens, max(1, int(model_context * 0.92) - completion_cap))
        request_tokens = self._request_token_count(system, hist)
        if request_tokens > input_budget:
            raise GraphRAGPromptTooLarge(
                f"complete request is {request_tokens} tokens; input budget is {input_budget} "
                f"(context={model_context}, completion_cap={completion_cap})"
            )

        response = await thread_pool_exec(get_llm_cache, self._llm.llm_name, system, hist, conf)
        response = self._normalize_response_text(response)
        if self._is_truncated_cache(response) or (response and self._response_was_truncated(response, completion_cap) and not allow_truncated):
            response = ""
        if response:
            return self._strip_length_notification(response) if allow_truncated else response

        if task_id and await thread_pool_exec(has_canceled, task_id):
            logging.info("Task %s cancelled before GraphRAG LLM request", task_id)
            raise TaskCanceledException(f"Task {task_id} was cancelled")

        async def invoke_model():
            stream_chat = getattr(self._llm, "async_chat_streamly", None)
            if self._stream and callable(stream_chat):
                final_response = ""
                async for streamed_response in stream_chat(system, hist, conf):
                    # LLMBundle's streaming contract yields the accumulated
                    # response on every iteration; keep only the latest value.
                    final_response = self._normalize_response_text(streamed_response)
                return final_response
            if self._stream:
                logging.warning("GraphRAG streaming requested but model %s has no streaming method; using non-streaming", self._llm.llm_name)
            return await self._llm.async_chat(system, hist, conf)

        telemetry = _EXTRACTION_TELEMETRY.get() or {}
        request_started = time.perf_counter()
        logging.info(
            "GraphRAG LLM request profile=%s source=%s leaf=%s source_tokens=%s model=%s prompt_tokens=%s "
            "input_budget=%s context=%s completion_cap=%s timeout_seconds=%s stream=%s max_concurrent=%s",
            telemetry.get("profile", self._prompt_profile),
            telemetry.get("source", "unknown"),
            telemetry.get("leaf", "root"),
            telemetry.get("source_tokens", 0),
            self._llm.llm_name,
            request_tokens,
            input_budget,
            model_context,
            completion_cap,
            self._request_timeout_seconds,
            self._stream,
            "global" if self._request_semaphore is None else self._max_concurrent_requests,
        )
        try:
            # Rate and concurrency admission are deliberately outside the
            # active provider timer. Waiting locally is not a slow model
            # response, and must never be turned into a timeout or content
            # split. RPM admission also precedes all request/concurrency
            # permits, so a Redis retry never occupies a dataset or shared
            # per-executor-process chat slot.
            await self._acquire_request_slot(task_id)

            async def admitted_request():
                async with chat_limiter:
                    return await asyncio.wait_for(
                        invoke_model(),
                        timeout=self._request_timeout_seconds,
                    )

            if self._request_semaphore is not None:
                async with self._request_semaphore:
                    response = await admitted_request()
            else:
                response = await admitted_request()
        except GraphRAGRateLimitUnavailable:
            raise
        except asyncio.TimeoutError:
            logging.warning("GraphRAG LLM request timed out after %s seconds", self._request_timeout_seconds)
            raise GraphRAGRequestTimedOut(
                f"model request exceeded the {self._request_timeout_seconds}-second GraphRAG timeout"
            )
        except Exception as error:
            if self._is_context_limit_error(error):
                raise GraphRAGPromptTooLarge(f"provider rejected the complete request: {error}") from error
            if is_transient_provider_error(error):
                raise GraphRAGProviderUnavailable(f"provider is temporarily unavailable: {error}") from error
            raise

        response = self._normalize_response_text(response)
        if response.find("**ERROR**") >= 0:
            if self._is_context_limit_error(response):
                raise GraphRAGPromptTooLarge(f"provider rejected the complete request: {response}")
            # Classify the ERROR ENVELOPE only. The model's own generated text
            # precedes it on the streaming paths (`ans + "\n**ERROR**: " + e`),
            # and a document that discusses provider failures would otherwise
            # turn a hard error into a six-hour outage pause.
            if is_transient_provider_error(response[response.rfind("**ERROR**") :]):
                raise GraphRAGProviderUnavailable(f"provider is temporarily unavailable: {response}")
            raise GraphRAGExtractionError(response)
        if self._response_was_truncated(response, completion_cap):
            if allow_truncated:
                return self._strip_length_notification(response)
            response_tokens = num_tokens_from_string(self._strip_length_notification(response))
            raise GraphRAGOutputTruncated(
                f"model output was truncated or ignored the {completion_cap}-token completion cap",
                response_tokens=response_tokens,
                completion_cap=completion_cap,
            )
        response = re.sub(r"^.*</think>", "", response, flags=re.DOTALL)
        logging.info(
            "GraphRAG LLM result profile=%s source=%s leaf=%s status=success duration_seconds=%.3f completion_tokens=%s",
            telemetry.get("profile", self._prompt_profile),
            telemetry.get("source", "unknown"),
            telemetry.get("leaf", "root"),
            time.perf_counter() - request_started,
            num_tokens_from_string(response),
        )
        if not self._is_truncated_cache(response):
            await thread_pool_exec(set_llm_cache, self._llm.llm_name, system, response, hist, conf)
        return response

    def _entities_and_relations(self, chunk_key: str, records: list, tuple_delimiter: str):
        maybe_nodes = defaultdict(list)
        maybe_edges = defaultdict(list)
        ent_types = [t.lower() for t in self._entity_types]
        for record in records:
            record_attributes = split_string_by_multi_markers(record, [tuple_delimiter])

            if_entities = handle_single_entity_extraction(record_attributes, chunk_key)
            if if_entities is not None and if_entities.get("entity_type", "unknown").lower() in ent_types:
                if_entities["entity_name"] = self._canonical_graph_name(if_entities["entity_name"])
                maybe_nodes[if_entities["entity_name"]].append(if_entities)
                continue

            if_relation = handle_single_relationship_extraction(record_attributes, chunk_key)
            if if_relation is not None:
                source = self._canonical_graph_name(if_relation["src_id"])
                target = self._canonical_graph_name(if_relation["tgt_id"])
                if source == target:
                    continue
                source, target = sorted((source, target))
                if_relation["src_id"] = source
                if_relation["tgt_id"] = target
                maybe_edges[(source, target)].append(if_relation)
        return dict(maybe_nodes), dict(maybe_edges)

    async def __call__(
        self,
        doc_id: str,
        chunks: list[str],
        callback: Callable | None = None,
        task_id: str = "",
        chunk_progress: Callable | None = None,
    ):
        self.callback = callback
        start_ts = asyncio.get_running_loop().time()

        async def extract_all(doc_id, chunks, max_concurrency=MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK, task_id=""):
            out_results = []
            error_count = 0
            max_errors = int(os.environ.get("GRAPHRAG_MAX_ERRORS", 3))

            limiter = asyncio.Semaphore(max_concurrency)

            async def worker(chunk_key_dp: tuple[str, str], idx: int, total: int, task_id=""):
                nonlocal error_count
                async with limiter:
                    if task_id and has_canceled(task_id):
                        raise TaskCanceledException(f"Task {task_id} was cancelled during entity extraction")

                    try:
                        worker_results = []
                        await self._process_single_content(chunk_key_dp, idx, total, worker_results, task_id)
                        if len(worker_results) != 1:
                            raise GraphRAGExtractionError(
                                f"GraphRAG chunk {idx + 1}/{total} produced {len(worker_results)} result records"
                            )
                        out_results.append(worker_results[0])
                        if chunk_progress is not None:
                            progress_result = chunk_progress(doc_id, idx, total)
                            if asyncio.iscoroutine(progress_result):
                                await progress_result
                    except GraphRAGExtractionError:
                        raise
                    except Exception as e:
                        error_count += 1
                        error_msg = f"Error processing chunk {idx + 1}/{total}: {str(e)}"
                        logging.warning(error_msg)
                        if self.callback:
                            self.callback(msg=error_msg)

                        if error_count > max_errors:
                            raise Exception(f"Maximum error count ({max_errors}) reached. Last errors: {str(e)}")

            tasks = [asyncio.create_task(worker((doc_id, ck), i, len(chunks), task_id)) for i, ck in enumerate(chunks)]

            try:
                await asyncio.gather(*tasks, return_exceptions=False)
            except Exception as e:
                logging.error(f"Error in worker: {str(e)}")
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise

            if error_count > 0:
                warning_msg = f"Completed with {error_count} errors (out of {len(chunks)} chunks processed)"
                logging.warning(warning_msg)
                if self.callback:
                    self.callback(msg=warning_msg)

            return out_results

        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled before entity extraction")

        out_results = await extract_all(doc_id, chunks, max_concurrency=MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK, task_id=task_id)

        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled after entity extraction")

        maybe_nodes = defaultdict(list)
        maybe_edges = defaultdict(list)
        sum_token_count = 0
        for m_nodes, m_edges, token_count in out_results:
            for k, v in m_nodes.items():
                maybe_nodes[k].extend(v)
            for k, v in m_edges.items():
                maybe_edges[tuple(sorted(k))].extend(v)
            sum_token_count += token_count
        now = asyncio.get_running_loop().time()
        if self.callback:
            self.callback(msg=f"Entities and relationships extraction done, {len(maybe_nodes)} nodes, {len(maybe_edges)} edges, {sum_token_count} tokens, {now - start_ts:.2f}s.")
        start_ts = now
        logging.info("Entities merging...")
        all_entities_data = []

        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled before nodes merging")

        tasks = [asyncio.create_task(self._merge_nodes(en_nm, ents, all_entities_data, task_id)) for en_nm, ents in maybe_nodes.items()]
        try:
            await asyncio.gather(*tasks, return_exceptions=False)
        except Exception as e:
            logging.error(f"Error merging nodes: {e}")
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled after nodes merging")

        now = asyncio.get_running_loop().time()
        if self.callback:
            self.callback(msg=f"Entities merging done, {now - start_ts:.2f}s.")

        start_ts = now
        logging.info("Relationships merging...")
        all_relationships_data = []

        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled before relationships merging")

        tasks = []
        for (src, tgt), rels in maybe_edges.items():
            tasks.append(asyncio.create_task(self._merge_edges(src, tgt, rels, all_relationships_data, task_id)))
        try:
            await asyncio.gather(*tasks, return_exceptions=False)
        except Exception as e:
            logging.error(f"Error during relationships merging: {e}")
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled after relationships merging")

        now = asyncio.get_running_loop().time()
        if self.callback:
            self.callback(msg=f"Relationships merging done, {now - start_ts:.2f}s.")

        if not len(all_entities_data) and not len(all_relationships_data):
            logging.warning("Didn't extract any entities and relationships, maybe your LLM is not working")

        if not len(all_entities_data):
            logging.warning("Didn't extract any entities")
        if not len(all_relationships_data):
            logging.warning("Didn't extract any relationships")

        return all_entities_data, all_relationships_data

    async def _merge_nodes(self, entity_name: str, entities: list[dict], all_relationships_data, task_id=""):
        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled during merge nodes")

        if not entities:
            return
        entity_type = sorted(
            Counter([dp["entity_type"] for dp in entities]).items(),
            key=lambda x: x[1],
            reverse=True,
        )[0][0]
        description = GRAPH_FIELD_SEP.join(sorted(set([dp["description"] for dp in entities])))
        already_source_ids = flat_uniq_list(entities, "source_id")
        description = await self._handle_entity_relation_summary(entity_name, description, task_id=task_id)
        node_data = dict(
            entity_type=entity_type,
            description=description,
            source_id=already_source_ids,
        )
        node_data["entity_name"] = entity_name
        all_relationships_data.append(node_data)

    async def _merge_edges(self, src_id: str, tgt_id: str, edges_data: list[dict], all_relationships_data=None, task_id=""):
        if not edges_data:
            return
        weight = sum([edge["weight"] for edge in edges_data])
        description = GRAPH_FIELD_SEP.join(sorted(set([edge["description"] for edge in edges_data])))
        description = await self._handle_entity_relation_summary(f"{src_id} -> {tgt_id}", description, task_id=task_id)
        keywords = flat_uniq_list(edges_data, "keywords")
        source_id = flat_uniq_list(edges_data, "source_id")
        edge_data = dict(src_id=src_id, tgt_id=tgt_id, description=description, keywords=keywords, weight=weight, source_id=source_id)
        all_relationships_data.append(edge_data)

    async def _merge_graph_nodes(self, graph: nx.Graph, nodes: list[str], change: GraphChange, task_id=""):
        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled during merge graph nodes")

        if len(nodes) <= 1:
            return
        change.added_updated_nodes.add(nodes[0])
        change.removed_nodes.update(nodes[1:])
        nodes_set = set(nodes)
        node0_attrs = graph.nodes[nodes[0]]
        node0_neighbors = set(graph.neighbors(nodes[0]))
        for node1 in nodes[1:]:
            if task_id and has_canceled(task_id):
                raise TaskCanceledException(f"Task {task_id} was cancelled during merge_graph nodes")

            # Merge two nodes, keep "entity_name", "entity_type", "page_rank" unchanged.
            node1_attrs = graph.nodes[node1]
            node0_attrs["description"] += f"{GRAPH_FIELD_SEP}{node1_attrs['description']}"
            node0_attrs["source_id"] = sorted(set(node0_attrs["source_id"] + node1_attrs["source_id"]))
            # Snapshot neighbors before mutation; otherwise networkx raises
            # "dictionary keys changed during iteration" when concurrent merges
            # or graph.add_edge/remove_node below touch the same adjacency dict.
            for neighbor in list(graph.neighbors(node1)):
                change.removed_edges.add(get_from_to(node1, neighbor))
                if neighbor not in nodes_set:
                    edge1_attrs = graph.get_edge_data(node1, neighbor)
                    if neighbor in node0_neighbors:
                        # Merge two edges
                        change.added_updated_edges.add(get_from_to(nodes[0], neighbor))
                        edge0_attrs = graph.get_edge_data(nodes[0], neighbor)
                        edge0_attrs["weight"] += edge1_attrs["weight"]
                        edge0_attrs["description"] += f"{GRAPH_FIELD_SEP}{edge1_attrs['description']}"
                        for attr in ["keywords", "source_id"]:
                            edge0_attrs[attr] = sorted(set(edge0_attrs[attr] + edge1_attrs[attr]))
                        edge0_attrs["description"] = await self._handle_entity_relation_summary(f"({nodes[0]}, {neighbor})", edge0_attrs["description"], task_id=task_id)
                        graph.add_edge(nodes[0], neighbor, **edge0_attrs)
                    else:
                        graph.add_edge(nodes[0], neighbor, **edge1_attrs)
                        # Track the redirected neighbour so a later node1 in this
                        # merge that also points to it takes the merge branch
                        # above instead of overwriting the edge we just added.
                        node0_neighbors.add(neighbor)
            graph.remove_node(node1)
        node0_attrs["description"] = await self._handle_entity_relation_summary(nodes[0], node0_attrs["description"], task_id=task_id)
        graph.nodes[nodes[0]].update(node0_attrs)

    async def _handle_entity_relation_summary(self, entity_or_relation_name: str, description: str, task_id="") -> str:
        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled during summary handling")

        if self._description_consolidation_mode == "deterministic":
            unique_descriptions = []
            seen = set()
            for value in description.split(GRAPH_FIELD_SEP):
                if value not in seen:
                    seen.add(value)
                    unique_descriptions.append(value)
            return GRAPH_FIELD_SEP.join(unique_descriptions)

        summary_max_tokens = 512
        use_description = truncate(description, summary_max_tokens)
        description_list = use_description.split(GRAPH_FIELD_SEP)
        if len(description_list) <= 12:
            return use_description
        prompt_template = SUMMARIZE_DESCRIPTIONS_PROMPT
        context_base = dict(
            entity_name=entity_or_relation_name,
            description_list=description_list,
            language=self._language,
        )
        use_prompt = prompt_template.format(**context_base)
        logging.info(f"Trigger summary: {entity_or_relation_name}")

        if task_id and has_canceled(task_id):
            raise TaskCanceledException(f"Task {task_id} was cancelled during summary handling")

        summary = await self._async_chat(
            "",
            [{"role": "user", "content": use_prompt}],
            {"max_completion_tokens": summary_max_tokens},
            task_id,
            allow_truncated=True,
        )
        summary = truncate(summary, summary_max_tokens).strip()
        if summary:
            return summary
        logging.warning("GraphRAG summary for %s was empty; using the bounded source description", entity_or_relation_name)
        return use_description
